"""Servicio de envío de correos vía Resend (API REST / SMTP) con fallback local seguro."""

from __future__ import annotations

import logging
import os
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Optional

import httpx

logger = logging.getLogger("cert_energetico_ia.email")


@dataclass
class EmailSendResult:
    ok: bool
    provider: str  # "resend" | "smtp" | "mock"
    recipient: str
    message_id: Optional[str] = None
    error: Optional[str] = None


def _send_via_resend_api(
    *,
    api_key: str,
    sender: str,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> EmailSendResult:
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": sender,
                    "to": [to_email],
                    "subject": subject,
                    "html": html_body,
                    "text": text_body,
                },
            )
        if 200 <= resp.status_code < 300:
            data = resp.json()
            return EmailSendResult(
                ok=True,
                provider="resend",
                recipient=to_email,
                message_id=data.get("id"),
            )
        return EmailSendResult(
            ok=False,
            provider="resend",
            recipient=to_email,
            error=f"Resend HTTP {resp.status_code}: {resp.text[:240]}",
        )
    except Exception as exc:
        return EmailSendResult(ok=False, provider="resend", recipient=to_email, error=str(exc))


def _send_via_smtp(
    *,
    host: str,
    port: int,
    user: Optional[str],
    password: Optional[str],
    sender: str,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> EmailSendResult:
    try:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                if user and password:
                    server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                try:
                    server.starttls()
                except smtplib.SMTPException:
                    pass
                if user and password:
                    server.login(user, password)
                server.send_message(msg)
        return EmailSendResult(
            ok=True,
            provider="smtp",
            recipient=to_email,
            message_id=f"smtp:{host}:{to_email}",
        )
    except Exception as exc:
        return EmailSendResult(ok=False, provider="smtp", recipient=to_email, error=str(exc))


def send_client_signature_email(
    *,
    to_email: str,
    client_name: str,
    technician_name: str,
    expediente_id: str,
    property_address: str,
    caso_label: str,
    document_sha256: str,
    sign_url: str,
) -> EmailSendResult:
    """Envía el correo de solicitud de firma digital al cliente usando Resend, SMTP o modo mock."""
    provider = os.getenv("EMAIL_PROVIDER", "resend").strip().lower()
    resend_key = os.getenv("RESEND_API_KEY", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "").strip() or None
    smtp_pass = os.getenv("SMTP_PASS", "").strip() or None
    sender = os.getenv("EMAIL_FROM", "Cert_Energetico_IA <onboarding@resend.dev>").strip()

    safe_client = client_name or "Propietario/a"
    safe_addr = property_address or expediente_id
    subject = f"Firma requerida: Informe Técnico CEE ({expediente_id}) — {safe_addr}"

    text_body = (
        f"Hola {safe_client},\n\n"
        f"El técnico certificador {technician_name} ha firmado el Informe Técnico de Eficiencia Energética "
        f"({caso_label}) correspondiente al inmueble en {safe_addr} (Expediente {expediente_id}).\n\n"
        f"Para revisar el informe y registrar tu firma digital de conformidad, accede al siguiente enlace seguro:\n"
        f"{sign_url}\n\n"
        f"Huella criptográfica del documento (SHA-256): {document_sha256}\n\n"
        f"Este enlace está firmado criptográficamente y caduca automáticamente por seguridad.\n"
    )

    html_body = f"""<!DOCTYPE html>
<html lang="es">
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #1e293b; line-height: 1.5; background: #f8fafc; padding: 24px;">
  <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; overflow: hidden;">
    <div style="background: #1A4D2E; color: #ffffff; padding: 20px 24px;">
      <h1 style="margin: 0; font-size: 18px;">Informe Técnico de Eficiencia Energética</h1>
      <p style="margin: 4px 0 0; font-size: 13px; color: #d1fae5;">Expediente {expediente_id} · {caso_label}</p>
    </div>
    <div style="padding: 24px;">
      <p>Hola <strong>{safe_client}</strong>,</p>
      <p>El técnico certificador <strong>{technician_name}</strong> ha validado y firmado el informe técnico correspondiente al inmueble situado en <strong>{safe_addr}</strong>.</p>
      <p>Haz clic en el botón inferior para revisar el documento y registrar tu firma digital de conformidad:</p>
      <div style="text-align: center; margin: 28px 0;">
        <a href="{sign_url}" style="display: inline-block; background: #059669; color: #ffffff; text-decoration: none; font-weight: 600; padding: 12px 24px; border-radius: 8px; font-size: 14px;">
          Revisar y Firmar Informe Digitalmente
        </a>
      </div>
      <p style="font-size: 12px; color: #64748b;">Si el botón no funciona, copia y pega este enlace en tu navegador:<br/>
        <a href="{sign_url}" style="color: #047857; word-break: break-all;">{sign_url}</a>
      </p>
      <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 20px 0;"/>
      <p style="font-size: 11px; color: #64748b; margin: 0;">
        Huella SHA-256 del documento congelado: <code>{document_sha256[:24]}…</code><br/>
        Enlace seguro firmado criptográficamente (RD 390/2021).
      </p>
    </div>
  </div>
</body>
</html>"""

    if provider == "resend" and resend_key and not resend_key.startswith("re_your_"):
        return _send_via_resend_api(
            api_key=resend_key,
            sender=sender,
            to_email=to_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
        )

    if smtp_host:
        return _send_via_smtp(
            host=smtp_host,
            port=smtp_port,
            user=smtp_user,
            password=smtp_pass,
            sender=sender,
            to_email=to_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
        )

    logger.info(
        "[EMAIL MOCK] Solicitud de firma para %s (%s) -> %s",
        to_email,
        expediente_id,
        sign_url,
    )
    return EmailSendResult(
        ok=True,
        provider="mock",
        recipient=to_email,
        message_id=f"mock-{expediente_id}",
    )
