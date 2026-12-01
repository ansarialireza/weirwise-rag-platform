"""Tests for TokenRouterClient adapter in Weirwise Platform."""

from unittest.mock import patch

import httpx
import pytest
from backend.app.adapters.token_router_client import TokenRouterClient, TokenRouterError


@pytest.mark.asyncio
async def test_token_router_client_route_chat_success():
    client = TokenRouterClient(base_url="http://mock-router:8080", consumer_api_key="wtr_live_testkey")

    mock_response = httpx.Response(
        200,
        json={
            "provider": "openai",
            "model": "gpt-4o-mini",
            "status": "success",
            "status_code": 200,
            "latency_ms": 120.5,
            "usage": {"total_tokens": 42},
            "data": {"choices": [{"message": {"role": "assistant", "content": "Routed successfully!"}}]},
        },
    )

    with patch("httpx.AsyncClient.post", return_value=mock_response):
        result = await client.route_chat(
            messages=[{"role": "user", "content": "test question"}],
            provider="openai",
            model="gpt-4o-mini",
        )
        assert result["status"] == "success"
        assert result["data"]["choices"][0]["message"]["content"] == "Routed successfully!"
        assert result["usage"]["total_tokens"] == 42


@pytest.mark.asyncio
async def test_token_router_client_error_handling():
    client = TokenRouterClient(base_url="http://mock-router:8080", consumer_api_key="wtr_live_testkey")

    mock_error_response = httpx.Response(503, json={"error": "All routing candidates exhausted"})

    with patch("httpx.AsyncClient.post", return_value=mock_error_response):
        with pytest.raises(TokenRouterError) as exc_info:
            await client.route_chat(messages=[{"role": "user", "content": "test"}])
        assert exc_info.value.status_code == 503
