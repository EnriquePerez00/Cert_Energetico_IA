"""Generación y verificación de tokens firmados (itsdangerous) para firma digital del cliente."""

from __future__ import annotations

import hashlib
import os
from typing import Any, Optional

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

_TOKEN_SALT = "cert-energetico-ia-client-signature-v1"


def _get_serializer() -> URLSafeTimedSerializer:
    secret = os.getenv("SIGNING_TOKEN_SECRET", "dev-cert-energetico-ia-signing-secret")
    return URLSafeTimedSerializer(secret_key=secret, salt=_TOKEN_SALT)


def get_token_max_age() -> int:
    try:
        return int(os.getenv("SIGNING_TOKEN_MAX_AGE_SECONDS", "604800"))
    except ValueError:
        return 604800


def create_client_signature_token(
    *,
    expediente_id: str,
    client_email: str,
    document_sha256: str,
) -> str:
    """Emite un token firmado con caducidad que vincula expediente, email del cliente y SHA-256."""
    serializer = _get_serializer()
    payload = {
        "expediente_id": expediente_id,
        "client_email": client_email.strip().lower(),
        "document_sha256": document_sha256,
    }
    return serializer.dumps(payload)


def verify_client_signature_token(token: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Valida el token firmado. Devuelve (payload, error_message)."""
    serializer = _get_serializer()
    try:
        payload = serializer.loads(token, max_age=get_token_max_age())
        if not isinstance(payload, dict) or not payload.get("expediente_id"):
            return None, "Token de firma inválido o malformado."
        return payload, None
    except SignatureExpired:
        return None, "El enlace de firma ha caducado. Solicita al técnico un nuevo envío."
    except BadSignature:
        return None, "El enlace de firma no es válido o ha sido alterado."


def compute_signature_verification_hash(
    *,
    expediente_id: str,
    role: str,
    signer_name: str,
    signer_id_doc: str,
    signed_at: str,
    document_sha256: str,
) -> str:
    """Calcula una huella determinista SHA-256 de evidencia de firma."""
    raw = f"{expediente_id}|{role}|{signer_name.strip()}|{signer_id_doc.strip()}|{signed_at}|{document_sha256}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
