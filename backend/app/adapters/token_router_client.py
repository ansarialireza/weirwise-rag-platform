"""Typed HTTP Client for Weirwise Token Router microservice."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

import httpx
from backend.app.core.config import settings
from backend.app.core.logging import logger


class TokenRouterError(Exception):
    def __init__(self, message: str, status_code: int = 502, details: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.details = details


class TokenRouterClient:
    """Isolated client adapter ensuring Weirwise Platform consumes LLM, Email, and external capabilities
    strictly through the independent Token Router API.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        consumer_api_key: Optional[str] = None,
        timeout: Optional[float] = None,
    ):
        resolved_url = base_url or getattr(settings, "TOKEN_ROUTER_BASE_URL", None) or "http://localhost:8080"
        self.base_url = str(resolved_url).rstrip("/")
        self.consumer_api_key = (
            consumer_api_key if consumer_api_key is not None else getattr(settings, "TOKEN_ROUTER_CONSUMER_API_KEY", "")
        )
        self.timeout = timeout or getattr(settings, "TOKEN_ROUTER_TIMEOUT_SECONDS", 30.0)
        self._clients: dict[int, httpx.AsyncClient] = {}

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and (self.consumer_api_key or "").strip())

    def _get_client(self) -> httpx.AsyncClient:
        try:
            loop_id = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = 0
        client = self._clients.get(loop_id)
        if client is None or client.is_closed:
            client = httpx.AsyncClient(
                timeout=self.timeout,
                limits=httpx.Limits(max_connections=100, max_keepalive_connections=25, keepalive_expiry=60.0),
            )
            self._clients[loop_id] = client
        return client

    async def close(self) -> None:
        for client in list(self._clients.values()):
            if not client.is_closed:
                await client.aclose()
        self._clients.clear()

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.consumer_api_key:
            headers["X-Consumer-Key"] = self.consumer_api_key
        return headers

    async def route_operation(
        self,
        capability: str,
        request: Dict[str, Any],
        provider: Optional[str] = None,
        model: str = "auto",
        strategy: Optional[str] = None,
        max_failover_attempts: int = 3,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Routes a universal operation request to Token Router."""
        payload: Dict[str, Any] = {
            "provider": provider,
            "capability": capability,
            "model": model,
            "strategy": strategy,
            "max_failover_attempts": max_failover_attempts,
            "request": request,
        }
        if idempotency_key:
            payload["idempotency_key"] = idempotency_key

        client = self._get_client()
        try:
            resp = await client.post(
                f"{self.base_url}/api/v1/route",
                headers=self._headers(),
                json=payload,
            )
            if resp.status_code not in (200, 201):
                is_json = resp.headers.get("content-type", "").startswith("application/json")
                raise TokenRouterError(
                    f"Token Router returned status {resp.status_code}: {resp.text}",
                    status_code=resp.status_code,
                    details=resp.json() if is_json else resp.text,
                )
            return resp.json()
        except httpx.RequestError as exc:
            logger.error(f"Failed to communicate with Token Router: {exc}")
            raise TokenRouterError(f"Token Router unreachable: {str(exc)}", status_code=503)

    async def route_chat(
        self,
        messages: List[Dict[str, str]],
        provider: Optional[str] = None,
        model: str = "auto",
        strategy: Optional[str] = None,
        max_failover_attempts: int = 3,
        **extra_params,
    ) -> Dict[str, Any]:
        """Routes a chat query to Token Router."""
        return await self.route_operation(
            capability="chat",
            request={"messages": messages, **extra_params},
            provider=provider,
            model=model,
            strategy=strategy,
            max_failover_attempts=max_failover_attempts,
        )

    async def route_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: Optional[str] = None,
        from_email: str = "onboarding@resend.dev",
    ) -> Dict[str, Any]:
        """Routes a transactional email via Token Router (Resend)."""
        req: Dict[str, Any] = {
            "from": from_email,
            "to": to_email,
            "subject": subject,
            "text": text_content,
        }
        if html_content:
            req["html"] = html_content
        return await self.route_operation(
            capability="send_email",
            provider="resend",
            model="default",
            request=req,
        )

    async def check_health(self) -> Dict[str, Any]:
        """Probes Token Router readiness."""
        client = self._get_client()
        try:
            resp = await client.get(f"{self.base_url}/health/ready", timeout=5.0)
            return resp.json() if resp.status_code == 200 else {"status": "degraded"}
        except Exception:
            return {"status": "unreachable"}

    async def get_status(self) -> Dict[str, Any]:
        """Returns consolidated Token Router connectivity and diagnostics."""
        health = await self.check_health()
        diagnostics: Dict[str, Any] = {}
        client = self._get_client()
        try:
            diag_resp = await client.get(f"{self.base_url}/api/v1/diagnostics", timeout=5.0)
            if diag_resp.status_code == 200:
                diagnostics = diag_resp.json()
        except Exception:
            diagnostics = {}
        status_str = health.get("status", "unreachable")
        return {
            "configured": self.is_configured,
            "healthy": status_str in ("ready", "ok", "healthy"),
            "base_url": self.base_url,
            "status": status_str,
            "health": health,
            "diagnostics": diagnostics,
        }


token_router_client = TokenRouterClient()
