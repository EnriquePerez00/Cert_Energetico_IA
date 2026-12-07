"""Conector API Open Data BCN — Catálogo de Patrimonio Arquitectónico (SIN PAGO)."""

from __future__ import annotations

from typing import Optional

import httpx

from connectors.admins.base import AdminApiResult, perform_get_json
from core.models.expediente import Expediente

BCN_CKAN_PACKAGE_URL = "https://opendata-ajuntament.barcelona.cat/data/api/action/package_show"


class BcnPatrimoniClient:
    """Consulta de metadatos/estado de catalogación patrimonial en Barcelona (sin pago)."""

    admin_code = "BCN_OPEN_DATA_PATRIMONI"

    def __init__(
        self,
        transport: Optional[httpx.BaseTransport] = None,
        timeout_s: float = 6.0,
    ) -> None:
        self.transport = transport
        self.timeout_s = timeout_s

    def check_patrimoni(self, expediente: Expediente) -> AdminApiResult:
        res = perform_get_json(
            admin_code=self.admin_code,
            url=BCN_CKAN_PACKAGE_URL,
            params={"id": "patrimoni-arquitectonic-protegit"},
            timeout_s=self.timeout_s,
            transport=self.transport,
        )
        if not res.ok:
            return res

        result_obj = res.data.get("result") or {}
        protection_level = result_obj.get("protection_level")  # opcional en respuestas enriquecidas/WMS
        cataloged = bool(protection_level in ("A", "B", "C", "D") or result_obj.get("catalogado"))
        if cataloged:
            expediente.inmueble.catalogacion_patrimonial = True
        res.data = {
            "dataset_id": result_obj.get("name", "patrimoni-arquitectonic-protegit"),
            "catalogado": cataloged,
            "protection_level": protection_level,
            "resources_count": len(result_obj.get("resources") or []),
        }
        return res
