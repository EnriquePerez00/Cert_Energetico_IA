"""Base común para conectores API de administraciones SIN pago (gestionados por el agente)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx


class AdminApiError(Exception):
    """Error normalizado de una API pública administrativa."""

    def __init__(
        self,
        admin_code: str,
        category: str,  # "network" | "http_5xx" | "rate_limit" | "business_error" | "parse_error"
        message: str,
        status_code: Optional[int] = None,
        recoverable: bool = True,
    ) -> None:
        super().__init__(message)
        self.admin_code = admin_code
        self.category = category
        self.status_code = status_code
        self.recoverable = recoverable


@dataclass
class AdminApiResult:
    """Resultado estructurado de una llamada API administrativa sin pago."""

    admin_code: str
    endpoint: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    status_code: Optional[int] = None
    error_category: Optional[str] = None
    error_message: Optional[str] = None
    attempts: int = 1
    fallback_used: bool = False


def perform_get_json(
    admin_code: str,
    url: str,
    params: Optional[dict[str, Any]] = None,
    headers: Optional[dict[str, str]] = None,
    timeout_s: float = 8.0,
    max_retries: int = 2,
    transport: Optional[httpx.BaseTransport] = None,
    verify_ssl: bool = True,
) -> AdminApiResult:
    """Ejecuta un HTTP GET JSON con reintentos exponenciales y clasificación de errores."""
    last_err: Optional[AdminApiError] = None
    attempts = 0
    backoff = 0.25 if transport is None else 0.0

    with httpx.Client(timeout=timeout_s, transport=transport, verify=verify_ssl) as client:
        for attempt in range(1, max_retries + 2):
            attempts = attempt
            try:
                resp = client.get(url, params=params, headers=headers)
            except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as exc:
                last_err = AdminApiError(
                    admin_code=admin_code,
                    category="network",
                    message=f"Timeout o error de red consultando {admin_code}: {exc}",
                    recoverable=True,
                )
                if attempt <= max_retries and backoff > 0:
                    time.sleep(backoff * attempt)
                continue

            if resp.status_code == 429:
                return AdminApiResult(
                    admin_code=admin_code,
                    endpoint=url,
                    ok=False,
                    status_code=429,
                    error_category="rate_limit",
                    error_message=f"Límite de peticiones (HTTP 429) en {admin_code}.",
                    attempts=attempts,
                    fallback_used=True,
                )

            if resp.status_code >= 500:
                last_err = AdminApiError(
                    admin_code=admin_code,
                    category="http_5xx",
                    message=f"Error servidor {resp.status_code} en {admin_code}.",
                    status_code=resp.status_code,
                    recoverable=True,
                )
                if attempt <= max_retries and backoff > 0:
                    time.sleep(backoff * attempt)
                continue

            if resp.status_code >= 400:
                return AdminApiResult(
                    admin_code=admin_code,
                    endpoint=url,
                    ok=False,
                    status_code=resp.status_code,
                    error_category="business_error",
                    error_message=f"Solicitud rechazada (HTTP {resp.status_code}) por {admin_code}.",
                    attempts=attempts,
                    fallback_used=True,
                )

            try:
                payload = resp.json()
            except ValueError as exc:
                return AdminApiResult(
                    admin_code=admin_code,
                    endpoint=url,
                    ok=False,
                    status_code=resp.status_code,
                    error_category="parse_error",
                    error_message=f"Respuesta no JSON desde {admin_code}: {exc}",
                    attempts=attempts,
                    fallback_used=True,
                )

            return AdminApiResult(
                admin_code=admin_code,
                endpoint=url,
                ok=True,
                data=payload if isinstance(payload, dict) else {"items": payload},
                status_code=resp.status_code,
                attempts=attempts,
            )

    return AdminApiResult(
        admin_code=admin_code,
        endpoint=url,
        ok=False,
        status_code=last_err.status_code if last_err else None,
        error_category=last_err.category if last_err else "network",
        error_message=str(last_err) if last_err else f"Error desconocido en {admin_code}",
        attempts=attempts,
        fallback_used=True,
    )
