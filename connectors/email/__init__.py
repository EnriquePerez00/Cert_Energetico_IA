"""Conectores de envío de correo electrónico (Resend API + SMTP + modo mock local)."""

from __future__ import annotations

from connectors.email.resend_sender import EmailSendResult, send_client_signature_email

__all__ = ["EmailSendResult", "send_client_signature_email"]
