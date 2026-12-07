"""Conectores API de administraciones públicas SIN pago (gestionados por el agente)."""

from __future__ import annotations

from connectors.admins.base import AdminApiError, AdminApiResult, perform_get_json
from connectors.admins.bcn_patrimoni_client import BcnPatrimoniClient
from connectors.admins.catastro_client import CatastroApiClient
from connectors.admins.icaen_opendata_client import IcaenOpenDataClient

__all__ = [
    "AdminApiError",
    "AdminApiResult",
    "perform_get_json",
    "CatastroApiClient",
    "IcaenOpenDataClient",
    "BcnPatrimoniClient",
]
