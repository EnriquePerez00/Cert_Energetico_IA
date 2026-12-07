"""Punto de entrada ASGI para Vercel: proxy autenticado hacia Cloud Run."""

from __future__ import annotations

import json
import os

CLOUD_RUN_URL = os.getenv("CLOUD_RUN_URL", "").rstrip("/")

if not CLOUD_RUN_URL:
    # Fallback local si no se ha configurado CLOUD_RUN_URL
    from web.app import app
else:
    import httpx
    from fastapi import FastAPI, Request, Response
    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2 import service_account

    app = FastAPI(title="Cert_Energetico_IA — Vercel Proxy")

    _HOP_BY_HOP = {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }

    def _get_id_token() -> str:
        sa_json = os.getenv("GCP_SA_KEY_JSON", "")
        if not sa_json:
            raise RuntimeError("Falta GCP_SA_KEY_JSON en las variables de entorno de Vercel.")
        info = json.loads(sa_json)
        creds = service_account.IDTokenCredentials.from_service_account_info(
            info,
            target_audience=CLOUD_RUN_URL,
        )
        creds.refresh(GoogleAuthRequest())
        return creds.token

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
    async def proxy_to_cloud_run(request: Request, path: str) -> Response:
        target_url = f"{CLOUD_RUN_URL}/{path}"
        if request.url.query:
            target_url = f"{target_url}?{request.url.query}"

        headers = {
            k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP
        }
        headers["Authorization"] = f"Bearer {_get_id_token()}"

        body = await request.body()
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
            upstream = await client.request(
                method=request.method,
                url=target_url,
                headers=headers,
                content=body,
            )

        resp_headers = {
            k: v for k, v in upstream.headers.items() if k.lower() not in _HOP_BY_HOP
        }
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=resp_headers,
        )

__all__ = ["app"]
