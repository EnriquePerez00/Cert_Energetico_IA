"""Conector API Datos Abiertos ICAEN (Socrata j6ii-t3w2 — SIN PAGO)."""

from __future__ import annotations

import os
from typing import Optional

import httpx

from connectors.admins.base import AdminApiResult, perform_get_json

ICAEN_OPENDATA_URL = "https://analisi.transparenciacatalunya.cat/resource/j6ii-t3w2.json"


class IcaenOpenDataClient:
    """Consulta pública de CEE registrados en el ICAEN para detectar certificados vigentes."""

    admin_code = "ICAEN_OPENDATA"

    def __init__(
        self,
        transport: Optional[httpx.BaseTransport] = None,
        timeout_s: float = 6.0,
    ) -> None:
        self.transport = transport
        self.timeout_s = timeout_s
        self.app_token = os.getenv("SOCRATA_APP_TOKEN")

    def lookup_by_referencia_catastral(self, ref_cat: str) -> AdminApiResult:
        rc = (ref_cat or "").strip().upper()
        if not rc:
            return AdminApiResult(
                admin_code=self.admin_code,
                endpoint=ICAEN_OPENDATA_URL,
                ok=False,
                error_category="business_error",
                error_message="Referencia catastral vacía.",
                fallback_used=True,
            )
        headers = {"X-App-Token": self.app_token} if self.app_token else None
        params = {"$where": f"referencia_cadastral='{rc}'", "$limit": 5}
        res = perform_get_json(
            admin_code=self.admin_code,
            url=ICAEN_OPENDATA_URL,
            params=params,
            headers=headers,
            timeout_s=self.timeout_s,
            transport=self.transport,
        )
        if not res.ok:
            return res

        items = res.data.get("items") if isinstance(res.data.get("items"), list) else []
        existing = items[0] if items else None
        res.data = {
            "found": existing is not None,
            "count": len(items),
            "latest_certificate": existing,
            "rating": (existing or {}).get("qualificacio_energetica"),
            "num_cas": (existing or {}).get("num_cas"),
        }
        return res
