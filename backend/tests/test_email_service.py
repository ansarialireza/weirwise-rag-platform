import pytest
from backend.app.adapters.token_router_client import token_router_client
from backend.app.services.email import EmailService


@pytest.mark.asyncio
async def test_email_service_routes_via_token_router(monkeypatch):
    captured: list[dict] = []

    async def fake_route_email(**kwargs):
        captured.append(kwargs)
        return {"id": "email-123", "status": "sent"}

    monkeypatch.setattr(token_router_client, "route_email", fake_route_email)
    monkeypatch.setattr(type(token_router_client), "is_configured", property(lambda self: True))
    monkeypatch.setattr("backend.app.services.email.settings.ENVIRONMENT", "production")
    monkeypatch.setattr("backend.app.services.email.settings.DEBUG", False)

    service = EmailService()
    await service.send_email(
        to_email="user@example.com",
        subject="Verify your email",
        text_content="Hello",
        html_content="<p>Hello</p>",
    )

    assert len(captured) == 1
    assert captured[0]["to_email"] == "user@example.com"
    assert captured[0]["subject"] == "Verify your email"
    assert captured[0]["text_content"] == "Hello"
    assert captured[0]["html_content"] == "<p>Hello</p>"


@pytest.mark.asyncio
async def test_email_service_development_mode_prints_without_token_router(monkeypatch, capsys):
    called = False

    async def fake_route_email(**kwargs):
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr(token_router_client, "route_email", fake_route_email)
    monkeypatch.setattr(type(token_router_client), "is_configured", property(lambda self: False))
    monkeypatch.setattr("backend.app.services.email.settings.ENVIRONMENT", "development")

    service = EmailService()
    await service.send_email(
        to_email="dev@example.com",
        subject="Dev Email",
        text_content="Body",
        html_content="<p>Body</p>",
    )

    assert called is False
    out = capsys.readouterr().out
    assert "dev@example.com" in out
