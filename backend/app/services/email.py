"""Email delivery service routing transactional emails exclusively through Token Router."""

import logging
from typing import Any

from backend.app.adapters.token_router_client import TokenRouterError, token_router_client
from backend.app.core.config import settings

logger = logging.getLogger("weirwise.email")


class EmailService:
    async def send_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str | None = None,
    ) -> dict[str, Any] | None:
        """Send transactional email via Token Router (or console log in local dev/test)."""
        if settings.DEBUG or settings.ENVIRONMENT in ("development", "dev", "test"):
            print("\n" + "=" * 70)
            print(f"[DEV EMAIL SERVICE] TO: {to_email}")
            print(f"[DEV EMAIL SERVICE] SUBJECT: {subject}")
            print("-" * 70)
            print(text_content.strip())
            print("=" * 70 + "\n", flush=True)

        if not token_router_client.is_configured:
            logger.warning("Token Router consumer key not configured. Email dispatch skipped.")
            return None

        try:
            response = await token_router_client.route_email(
                to_email=to_email,
                subject=subject,
                text_content=text_content,
                html_content=html_content,
            )
            data = response.get("data") if isinstance(response, dict) else None
            email_id = data.get("id") if isinstance(data, dict) else None
            logger.info(
                "Token Router email dispatched: to=%s, subject=%s, id=%s",
                to_email,
                subject,
                email_id,
            )
            return data if isinstance(data, dict) else response
        except TokenRouterError as exc:
            logger.error("Token Router email dispatch failed for %s: %s", to_email, exc)
            if settings.ENVIRONMENT not in ("development", "dev", "test"):
                raise
            return None

    async def send_verification_otp(self, to_email: str, otp_code: str) -> dict[str, Any] | None:
        subject = "Verify your Weirwise Platform account"
        text = (
            f"Welcome to Weirwise Platform!\n\n"
            f"Your verification code is: {otp_code}\n\n"
            f"This code will expire in {settings.EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES} minutes.\n"
            f"If you did not request this account, you can safely ignore this email.\n"
        )
        html = f"""
        <div
            style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
                max-width: 560px; margin: 0 auto; padding: 24px; background: #FFFFFF;
                border: 1px solid #E2E5E8; border-top: 3px solid #3FD0DA; border-radius: 8px;"
        >
            <h2 style="color: #101114; margin-bottom: 16px;">Verify your Weirwise account</h2>
            <p style="color: #34363A; font-size: 14px; line-height: 20px;">
                Use the verification code below to complete your registration and activate your account:
            </p>
            <div
                style="margin: 24px 0; padding: 16px; background-color: #F4F5F6;
                    border-radius: 8px; text-align: center;"
            >
                <span
                    style="font-size: 32px; font-weight: bold; letter-spacing: 6px;
                        color: #101114; font-family: monospace;"
                >{otp_code}</span>
            </div>
            <p style="color: #5B6168; font-size: 12px;">
                This code expires in {settings.EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES} minutes. If you did not sign
                up for Weirwise, please disregard this message.
            </p>
        </div>
        """
        return await self.send_email(to_email, subject, text, html)

    async def send_password_reset_email(self, to_email: str, reset_token: str) -> dict[str, Any] | None:
        subject = "Reset your Weirwise Platform password"
        text = (
            f"You requested a password reset for your Weirwise Platform account.\n\n"
            f"Your password reset token / code is: {reset_token}\n\n"
            f"This token will expire in {settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES} minutes.\n"
            f"If you did not request a password reset, please ignore this email or contact support.\n"
        )
        html = f"""
        <div
            style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
                max-width: 560px; margin: 0 auto; padding: 24px; background: #FFFFFF;
                border: 1px solid #E2E5E8; border-top: 3px solid #3FD0DA; border-radius: 8px;"
        >
            <h2 style="color: #101114; margin-bottom: 16px;">Password Reset Request</h2>
            <p style="color: #34363A; font-size: 14px; line-height: 20px;">
                You recently requested to reset your password. Use the token or code below to set your new password:
            </p>
            <div
                style="margin: 24px 0; padding: 16px; background-color: #F4F5F6;
                    border-radius: 8px; text-align: center;"
            >
                <span
                    style="font-size: 24px; font-weight: bold; letter-spacing: 4px;
                        color: #101114; font-family: monospace;"
                >{reset_token}</span>
            </div>
            <p style="color: #5B6168; font-size: 12px;">
                This reset code expires in {settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES} minutes. If you did not make
                this request, your account is secure and you may ignore this email.
            </p>
        </div>
        """
        return await self.send_email(to_email, subject, text, html)


email_service = EmailService()
