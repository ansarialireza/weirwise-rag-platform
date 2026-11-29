"""Grounded LLM answer generation routed exclusively through Weirwise Token Router."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any

from backend.app.adapters.token_router_client import TokenRouterError, token_router_client
from backend.app.models.admin import TokenCostLedger
from backend.app.models.assistant import Assistant
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("weirwise.llm")

_PROVIDER_MODELS: dict[str, dict[str, str]] = {
    "openai": {"fast": "gpt-4o-mini", "deep": "gpt-4o"},
    "openrouter": {"fast": "openai/gpt-4o-mini", "deep": "openai/gpt-4o"},
    "anthropic": {"fast": "claude-3-5-haiku-latest", "deep": "claude-3-5-sonnet-latest"},
    "gemini": {"fast": "gemini-2.0-flash", "deep": "gemini-1.5-pro"},
}

_GROUNDING_RULES = (
    "Answer the customer's question using only the numbered context passages provided. "
    "If the passages do not contain enough information, say so briefly instead of guessing. "
    "Cite passages inline as [1], [2] when you use them. "
    "Never mention embeddings, vector search, chunking, similarity scores, retrieval, or internal system details. "
    "Write a concise, helpful answer in the requested language and tone."
)


async def close_provider_clients() -> None:
    """Close shared Token Router HTTP client pools on app shutdown."""
    await token_router_client.close()


@dataclass
class GroundedAnswer:
    content: str
    used_llm: bool = False
    provider_name: str | None = None
    model_name: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0


def _tier(requested_model: str) -> str:
    normalized = (requested_model or "Auto").strip().lower()
    if normalized in {
        "deep thinking",
        "deep",
        "reasoning",
        "gpt-4o",
        "claude-3-5-sonnet-latest",
        "gemini-1.5-pro",
        "gemini-3.5-pro",
    }:
        return "deep"
    return "fast"


def _model_for(provider_name: str, requested_model: str) -> str:
    tier = _tier(requested_model)
    aliases = {"auto", "fast", "deep thinking", "deep", "reasoning"}
    if requested_model and requested_model.strip().lower() not in aliases:
        req = requested_model.strip()
        if provider_name in ("openai", "gemini"):
            return req
        if provider_name == "openrouter":
            if "/" in req:
                return req
            if req.startswith("gpt-") or req.startswith("text-"):
                return f"openai/{req}"
            if req.startswith("claude-"):
                return f"anthropic/{req}"
            return req
    return _PROVIDER_MODELS.get(provider_name, {}).get(tier, "gpt-4o-mini")


def _build_messages(
    assistant: Assistant,
    query: str,
    passages: list[str],
    history: list[dict[str, str]] | None = None,
) -> tuple[str, str]:
    tone = assistant.tone or "professional"
    language = assistant.language or "en"
    system_parts = [
        (assistant.system_instructions or "").strip(),
        f"You are {assistant.name}.",
        f"Respond in a {tone} tone and in language code '{language}'.",
        _GROUNDING_RULES,
    ]
    system = "\n".join(part for part in system_parts if part)

    numbered = "\n\n".join(f"[{idx + 1}] {text}" for idx, text in enumerate(passages))
    recent_turns = ""
    if history:
        lines = [f"{item.get('role', 'user')}: {item.get('content', '')}" for item in history[-6:]]
        recent_turns = "Recent conversation:\n" + "\n".join(lines) + "\n\n"
    user = f"{recent_turns}Context passages:\n{numbered}\n\nCustomer question: {query}"
    return system, user


def _resolve_provider_and_model(requested_model: str) -> tuple[str | None, str]:
    req = (requested_model or "Auto").strip()
    lower = req.lower()
    if lower in {"auto", "fast"}:
        return None, "auto"
    if lower in {"deep thinking", "deep", "reasoning"}:
        return None, "auto"
    if lower.startswith("gpt"):
        return "openai", req
    if lower.startswith("claude"):
        return "anthropic", req
    if lower.startswith("gemini"):
        return "gemini", req
    if "/" in req:
        return "openrouter", req
    return None, req


def _extract_answer_text(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") or {}
        if isinstance(msg, dict) and msg.get("content"):
            return str(msg["content"]).strip()
    content_blocks = data.get("content")
    if isinstance(content_blocks, list):
        parts = [str(b.get("text", "")) for b in content_blocks if isinstance(b, dict) and b.get("type") == "text"]
        text = "\n".join(p for p in parts if p).strip()
        if text:
            return text
    candidates = data.get("candidates")
    if isinstance(candidates, list) and candidates:
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict) and p.get("text")).strip()
        if text:
            return text
    return ""


def extractive_answer(passages: list[str], fallback_message: str) -> str:
    """Deterministic answer used when Token Router is unconfigured or unavailable."""
    if not passages:
        return fallback_message
    cleaned = [" ".join(text.split()) for text in passages if text and text.strip()]
    if not cleaned:
        return fallback_message
    excerpt = cleaned[0]
    if len(excerpt) > 900:
        excerpt = excerpt[:900].rsplit(" ", 1)[0].rstrip() + "..."
    return excerpt


class LLMService:
    @classmethod
    async def generate_grounded_answer(
        cls,
        db: AsyncSession,
        assistant: Assistant,
        query: str,
        passages: list[str],
        user_id: uuid.UUID | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> GroundedAnswer:
        if user_id is None:
            user_id = getattr(assistant, "user_id", None)
        started = time.perf_counter()
        if not passages:
            return GroundedAnswer(content=assistant.fallback_message, latency_ms=0)

        if not token_router_client.is_configured:
            return GroundedAnswer(
                content=extractive_answer(passages, assistant.fallback_message),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

        system, user = _build_messages(assistant, query, passages, history)
        requested = (assistant.model or "Auto").strip()
        provider_hint, model_hint = _resolve_provider_and_model(requested)
        strategy = "free_tier_first" if model_hint == "auto" else None

        try:
            res = await token_router_client.route_chat(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                provider=provider_hint,
                model=model_hint,
                strategy=strategy,
                temperature=float(assistant.temperature or 0.2),
                max_tokens=int(assistant.max_tokens or 1024),
            )
            content = _extract_answer_text(res.get("data"))
            if not content:
                raise TokenRouterError("Empty completion returned by Token Router")

            usage = res.get("usage") or {}
            in_tok = int(usage.get("input_tokens") or 0)
            out_tok = int(usage.get("output_tokens") or 0)
            total_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
            cost_usd = float(res.get("estimated_cost_usd") or 0.0)
            provider_name = str(res.get("provider") or provider_hint or "token_router")
            model_name = str(res.get("model") or model_hint)
            latency_ms = int(res.get("latency_ms") or ((time.perf_counter() - started) * 1000))

            if user_id:
                try:
                    db.add(
                        TokenCostLedger(
                            user_id=user_id,
                            provider_name=provider_name,
                            model_name=model_name,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            total_tokens=total_tok,
                            cost_usd=cost_usd,
                            latency_ms=latency_ms,
                            cost_source="token_router",
                        )
                    )
                    await db.commit()
                except Exception as ledger_err:
                    logger.warning("Failed to record TokenCostLedger entry: %s", ledger_err)
                    await db.rollback()

            return GroundedAnswer(
                content=content,
                used_llm=True,
                provider_name=provider_name,
                model_name=model_name,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
            )
        except TokenRouterError as exc:
            logger.warning("Token Router chat failed for assistant %s: %s", assistant.id, exc)
            return GroundedAnswer(
                content=extractive_answer(passages, assistant.fallback_message),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

    @classmethod
    async def stream_grounded_answer(
        cls,
        db: AsyncSession,
        assistant: Assistant,
        query: str,
        passages: list[str],
        user_id: uuid.UUID,
        history: list[dict[str, str]] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Generates a grounded answer via Token Router and emits standard SSE events."""
        answer = await cls.generate_grounded_answer(
            db=db,
            assistant=assistant,
            query=query,
            passages=passages,
            user_id=user_id,
            history=history,
        )
        if answer.used_llm:
            yield {
                "type": "meta",
                "provider_name": answer.provider_name,
                "model_name": answer.model_name,
                "routing_id": "token_router",
                "credential_label": "Token Router",
                "decision_reason": "routed_via_token_router",
                "attempt_number": 1,
            }
            yield {"type": "delta", "delta": answer.content}

        yield {
            "type": "done",
            "content": answer.content,
            "used_llm": answer.used_llm,
            "input_tokens": answer.input_tokens,
            "output_tokens": answer.output_tokens,
            "cost_usd": answer.cost_usd,
            "latency_ms": answer.latency_ms,
            "provider_name": answer.provider_name,
            "model_name": answer.model_name,
        }


llm_service = LLMService()
