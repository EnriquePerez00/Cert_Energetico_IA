"""Conector opcional a Google Maps Geocoding API para normalizar direcciones españolas antes de Catastro.

Se activa únicamente cuando existe `GOOGLE_MAPS_API_KEY` en el entorno (deshabilitado en pytest salvo
`ALLOW_GMAPS_IN_TESTS=1`). Cuando no está configurado, `normalize_address()` devuelve `None` sin errores
y el flujo continúa con Catastro `ConsultaVia` + `Consulta_DNPLOC`.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Optional

import httpx
from dotenv import load_dotenv


GOOGLE_GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"

_ROUTE_PREFIX_TO_SIGLA: dict[str, str] = {
    "carrer": "CL",
    "calle": "CL",
    "c/": "CL",
    "avinguda": "AV",
    "avenida": "AV",
    "av.": "AV",
    "av": "AV",
    "passeig": "PG",
    "paseo": "PG",
    "plaça": "PZ",
    "placa": "PZ",
    "plaza": "PZ",
    "rambla": "RB",
    "travessera": "TR",
    "travesia": "TR",
    "travesía": "TR",
    "ronda": "RD",
    "gran via": "GV",
    "gran vía": "GV",
    "via": "VI",
    "vía": "VI",
    "camí": "CM",
    "cami": "CM",
    "camino": "CM",
    "passatge": "PS",
    "pasaje": "PS",
}


@dataclass(frozen=True)
class NormalizedAddress:
    formatted_address: str
    sigla: str
    calle: str
    numero: Optional[str] = None
    municipio: Optional[str] = None
    provincia: Optional[str] = None
    codigo_postal: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    location_type: Optional[str] = None


def _split_route_sigla(route: str) -> tuple[str, str]:
    raw = (route or "").strip()
    low = raw.lower()
    for prefix, sigla in sorted(_ROUTE_PREFIX_TO_SIGLA.items(), key=lambda kv: -len(kv[0])):
        if low.startswith(prefix + " "):
            rest = raw[len(prefix) :].strip()
            rest = re.sub(
                r"^(?:de\s+les\s+|de\s+los\s+|de\s+la\s+|del\s+|de\s+|d['’])",
                "",
                rest,
                flags=re.IGNORECASE,
            ).strip()
            return sigla, rest or raw
    return "CL", raw


class GoogleMapsGeocodingClient:
    """Normalizador ligero de direcciones vía Google Maps Geocoding API."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        timeout_s: float = 4.0,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        load_dotenv()
        in_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
        allow_in_tests = os.getenv("ALLOW_GMAPS_IN_TESTS", "0").strip().lower() in ("1", "true", "yes")
        if in_pytest and api_key is None and transport is None and not allow_in_tests:
            self.api_key = ""
        else:
            self.api_key = (api_key if api_key is not None else os.getenv("GOOGLE_MAPS_API_KEY", "")).strip()
        self.timeout_s = timeout_s
        self.transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def normalize_address(
        self,
        direccion: str,
        *,
        municipio: Optional[str] = None,
        codigo_postal: Optional[str] = None,
        country: str = "ES",
    ) -> Optional[NormalizedAddress]:
        if not self.enabled or not (direccion or "").strip():
            return None

        parts = [direccion.strip()]
        if codigo_postal:
            parts.append(codigo_postal.strip())
        if municipio and municipio.lower() not in direccion.lower():
            parts.append(municipio.strip())
        parts.append("Spain")
        query = ", ".join(parts)

        params = {
            "address": query,
            "components": f"country:{country}",
            "language": "es",
            "key": self.api_key,
        }
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self.transport) as client:
                resp = client.get(GOOGLE_GEOCODE_URL, params=params)
                resp.raise_for_status()
                payload: dict[str, Any] = resp.json()
        except Exception:
            return None

        if payload.get("status") != "OK":
            return None
        results = payload.get("results") or []
        if not results:
            return None

        top = results[0]
        comps = top.get("address_components") or []
        by_type: dict[str, str] = {}
        for comp in comps:
            for t in comp.get("types") or []:
                if t not in by_type:
                    by_type[t] = str(comp.get("long_name") or "").strip()

        route = by_type.get("route", "")
        if not route:
            return None
        sigla, calle = _split_route_sigla(route)
        geom = top.get("geometry") or {}
        loc = geom.get("location") or {}
        return NormalizedAddress(
            formatted_address=str(top.get("formatted_address") or ""),
            sigla=sigla,
            calle=calle,
            numero=by_type.get("street_number") or None,
            municipio=by_type.get("locality") or municipio,
            provincia=by_type.get("administrative_area_level_2") or None,
            codigo_postal=by_type.get("postal_code") or codigo_postal,
            lat=float(loc["lat"]) if loc.get("lat") is not None else None,
            lon=float(loc["lng"]) if loc.get("lng") is not None else None,
            location_type=str(geom.get("location_type") or "") or None,
        )
