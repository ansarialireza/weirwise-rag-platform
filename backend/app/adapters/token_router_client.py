"""Typed HTTP Client for Weirwise Token Router microservice."""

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
    """Isolated client adapter ensuring Weirwise Platform consumes LLM and provider capabilities

    strictly through the independent Token Router API.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        consumer_api_key: Optional[str] = None,
        timeout: Optional[float] = None,
    ):
        self.base_url = (base_url or getattr(settings, "TOKEN_ROUTER_BASE_URL", "http://localhost:8080")).rstrip("/")
        self.consumer_api_key = consumer_api_key or getattr(settings, "TOKEN_ROUTER_CONSUMER_API_KEY", "")
        self.timeout = timeout or getattr(settings, "TOKEN_ROUTER_TIMEOUT_SECONDS", 30.0)

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.consumer_api_key:
            headers["X-Consumer-Key"] = self.consumer_api_key
        return headers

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
        payload = {
            "provider": provider,
            "capability": "chat",
            "model": model,
            "strategy": strategy,
            "max_failover_attempts": max_failover_attempts,
            "request": {"messages": messages, **extra_params},
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                resp = await client.post(
                    f"{self.base_url}/api/v1/route",
                    headers=self._headers(),
                    json=payload,
                )
                if resp.status_code not in (200, 201):
                    raise TokenRouterError(
                        f"Token Router returned status {resp.status_code}: {resp.text}",
                        status_code=resp.status_code,
                        details=resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text,
                    )
                return resp.json()
            except httpx.RequestError as exc:
                logger.error(f"Failed to communicate with Token Router: {exc}")
                raise TokenRouterError(f"Token Router unreachable: {str(exc)}", status_code=503)

    async def check_health(self) -> Dict[str, Any]:
        """Probes Token Router readiness."""
        async with httpx.AsyncClient(timeout=5.0) as client:
            try:
                resp = await client.get(f"{self.base_url}/health/ready")
                return resp.json() if resp.status_code == 200 else {"status": "degraded"}
            except Exception:
                return {"status": "unreachable"}


token_router_client = TokenRouterClient()
