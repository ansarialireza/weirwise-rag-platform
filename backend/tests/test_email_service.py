"""Comprehensive unit & mocked integration tests for EmailService & Resend delivery."""

import pytest
from unittest.mock import MagicMock, patch
from backend.app.services.email import EmailService


@pytest.mark.asyncio
async def test_email_service_send_verification_otp_mocked():
    service = EmailService()

    with patch.object(service, "_send_sync_resend", return_value={"id": "email_mock_123"}) as mock_send:
        # Pass a mock key via resolver
        with patch.object(service, "_resolve_resend_api_keys", return_value=[("re_test_mock_key_123", None)]):
            result = await service.send_verification_otp("user@example.com", "1234")
            assert result is not None
            assert result["id"] == "email_mock_123"
            assert mock_send.called
            call_args = mock_send.call_args[0][0]
            assert call_args["to"] == "user@example.com"
            assert "1234" in call_args["html"]


@pytest.mark.asyncio
async def test_email_service_handles_missing_key_gracefully():
    service = EmailService()

    with patch.object(service, "_resolve_resend_api_keys", return_value=[]):
        with patch("backend.app.core.config.settings.RESEND_API_KEY", ""):
            # Without configured key, service skips dispatch and returns None
            result = await service.send_verification_otp("user@example.com", "1234")
            assert result is None
