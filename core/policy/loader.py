"""Cargador jerárquico de Policy Packs normativos (Estatal -> CC.AA. -> Municipio)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
import unicodedata

import yaml

from core.models.expediente import ChecklistItem, FamiliaEdificacion, ReglaTerritorial


def _slugify(value: str) -> str:
    norm = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return norm.strip().lower().replace(" ", "-")


@dataclass
class ResolvedPolicyBundle:
    ccaa: str
    municipio: str
    connector_id: str
    portal_name: str
    climate_zone: str
    plazo_referencia: str
    software_recommended: str
    fee_amount_eur: float
    fee_description: str
    portal_url: Optional[str] = None
    regimen_tasa: str = "tasa_autonomica"
    required_formats: list[str] = field(default_factory=list)
    mandatory_fields: list[str] = field(default_factory=list)
    rules: list[ReglaTerritorial] = field(default_factory=list)
    checklist: list[ChecklistItem] = field(default_factory=list)
    municipal_alerts: list[str] = field(default_factory=list)


CAPITAL_CLIMATE_ZONES: dict[str, str] = {
    "barcelona": "C2",
    "girona": "D2",
    "tarragona": "B3",
    "lleida": "D3",
    "madrid": "D3",
    "valencia": "B3",
    "alicante": "B4",
    "castellon": "B3",
    "sevilla": "B4",
    "malaga": "A3",
    "granada": "C3",
    "cordoba": "B4",
    "cadiz": "A3",
    "zaragoza": "D3",
    "huesca": "D2",
    "teruel": "D2",
    "oviedo": "C1",
    "gijon": "C1",
    "palma": "B3",
    "las-palmas": "A3",
    "santa-cruz-de-tenerife": "A3",
    "santander": "C1",
    "valladolid": "D2",
    "burgos": "E1",
    "salamanca": "D2",
    "leon": "E1",
    "toledo": "C4",
    "albacete": "D3",
    "merida": "C4",
    "badajoz": "C4",
    "caceres": "C4",
    "a-coruna": "C1",
    "vigo": "C1",
    "santiago-de-compostela": "C1",
    "murcia": "B3",
    "cartagena": "B3",
    "pamplona": "D1",
    "bilbao": "C1",
    "san-sebastian": "C1",
    "donostia": "C1",
    "vitoria": "D1",
    "logrono": "D2",
    "ceuta": "A3",
    "melilla": "A3",
}

CCAA_DEFAULT_CLIMATE_ZONES: dict[str, str] = {
    "ES-AN": "B4",
    "ES-AR": "D3",
    "ES-AS": "C1",
    "ES-IB": "B3",
    "ES-CN": "A3",
    "ES-CB": "C1",
    "ES-CL": "D2",
    "ES-CM": "C4",
    "ES-CT": "C2",
    "ES-VC": "B3",
    "ES-EX": "C4",
    "ES-GA": "C1",
    "ES-MD": "D3",
    "ES-MC": "B3",
    "ES-NC": "D1",
    "ES-PV": "C1",
    "ES-RI": "D2",
    "ES-CE": "A3",
    "ES-ML": "A3",
}


class PolicyPackLoader:
    """Lee archivos YAML declarativos desde packs/regulatory/ y el directorio de 19 CC.AA."""

    def __init__(self, packs_root: Optional[str | Path] = None) -> None:
        default_root = Path(__file__).resolve().parents[2] / "packs" / "regulatory"
        self.packs_root = Path(packs_root) if packs_root else default_root
        self._feeds_cache: Optional[dict[str, Any]] = None

    def _load_yaml(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def load_regulatory_feeds(self) -> dict[str, Any]:
        if self._feeds_cache is None:
            self._feeds_cache = self._load_yaml(self.packs_root / "regulatory_feeds.yaml")
        return self._feeds_cache

    def list_regional_registries(self) -> list[dict[str, Any]]:
        return list(self.load_regulatory_feeds().get("regional_cee_registries") or [])

    def get_regional_registry(self, ccaa_code: str) -> Optional[dict[str, Any]]:
        target = (ccaa_code or "").strip().upper()
        for entry in self.list_regional_registries():
            if str(entry.get("ccaa_code", "")).upper() == target:
                return entry
        return None

    def resolve(
        self,
        ccaa: str,
        municipio: str,
        familia: FamiliaEdificacion,
        anio_construccion: Optional[int] = None,
        catalogacion_patrimonial: bool = False,
        vinculado_licencia_obras: bool = False,
        sujeto_ite: bool = False,
    ) -> ResolvedPolicyBundle:
        fam_key = familia.value if familia != FamiliaEdificacion.NO_CLASIFICADA else "A"

        state_data = self._load_yaml(self.packs_root / "es-state" / "rules.yaml")

        ccaa_slug = _slugify(ccaa)
        ccaa_dir = self.packs_root / ccaa_slug
        if not (ccaa_dir / "rules.yaml").exists():
            ccaa_dir = self.packs_root / "_template"
        ccaa_data = self._load_yaml(ccaa_dir / "rules.yaml")

        mun_slug = _slugify(municipio)
        mun_path = ccaa_dir / f"{mun_slug}.yaml"
        if not mun_path.exists():
            mun_path = self.packs_root / "_template" / "municipio.yaml"
        mun_data = self._load_yaml(mun_path)

        fam_cfg = (state_data.get("families") or {}).get(fam_key, {})
        mandatory_fields = list(fam_cfg.get("mandatory_fields", []))
        software_recommended = fam_cfg.get("software_recommended", "CE3X")

        fee_cfg = (ccaa_data.get("fees_eur") or {}).get(fam_key, {})
        fee_amount = float(fee_cfg.get("amount", 0.0))
        fee_desc = str(fee_cfg.get("description", ""))

        rules: list[ReglaTerritorial] = []
        municipal_alerts: list[str] = []

        for source_data in (state_data, ccaa_data, mun_data):
            scope = source_data.get("scope", "estatal")
            j_code = source_data.get("jurisdiction_code", "ES")
            for raw in source_data.get("rules", []):
                applies = raw.get("applies_to_families", [])
                if applies and fam_key not in applies:
                    continue
                max_year = raw.get("condition_max_year")
                if max_year is not None:
                    if anio_construccion is None or anio_construccion > int(max_year):
                        continue

                status = "pendiente"
                if raw.get("category") in ("complementaria", "patrimonio", "municipal"):
                    status = "alerta"

                regla = ReglaTerritorial(
                    id=raw["id"],
                    scope=scope,
                    jurisdiction_code=j_code,
                    title=raw["title"],
                    description=raw["description"],
                    mandatory=bool(raw.get("mandatory", True)),
                    category=raw.get("category", "normativa"),
                    status=status,
                )
                rules.append(regla)

                if scope == "municipal" or raw.get("category") in ("complementaria", "patrimonio"):
                    municipal_alerts.append(f"[{regla.id}] {regla.title}")

        # Alertas contextuales adicionales de Barcelona / Cataluña
        if anio_construccion is not None and anio_construccion < 2002:
            if not any("AMIANTO" in a for a in municipal_alerts):
                municipal_alerts.append(
                    "[AMIANTO-2002] Inmueble anterior a 2002: verificar ausencia/gestión de amianto."
                )
        if catalogacion_patrimonial:
            municipal_alerts.append(
                "[BCN-PATRIMONIO-ACTIVO] Inmueble catalogado: revisar restricciones en envolvente/fachada antes de proponer SATE o cambio de carpinterías."
            )
        if vinculado_licencia_obras:
            municipal_alerts.append(
                "[BCN-LICENCIA-ACTIVA] Vinculado a licencia/comunicado de obras: coordinar CEE de proyecto y de edificio terminado."
            )
        if sujeto_ite or (anio_construccion is not None and (2026 - anio_construccion) >= 45):
            if fam_key == "F" or sujeto_ite:
                municipal_alerts.append(
                    "[BCN-ITE-ACTIVA] Edificio >45 años / sujeto a ITE: alinear el CEE del edificio completo con la inspección técnica."
                )

        checklist = [
            ChecklistItem(
                id=item["id"],
                category=item.get("category", "documentacion"),
                label=item["label"],
                required=bool(item.get("required", True)),
            )
            for item in fam_cfg.get("required_docs", [])
        ]

        reg_info = self.get_regional_registry(ccaa)
        resolved_ccaa = ccaa_data.get("jurisdiction_code", ccaa)
        if resolved_ccaa in ("ES-TEMPLATE", "", None) and reg_info:
            resolved_ccaa = str(reg_info["ccaa_code"])

        portal_name = ccaa_data.get("portal_name", "Registro Autonómico CEE")
        portal_url = None
        regimen_tasa = "tasa_autonomica"
        required_formats: list[str] = ["xml", "pdf_firmado", "representacion_pdf"]
        if reg_info:
            portal_url = reg_info.get("url_tramitacion")
            regimen_tasa = str(reg_info.get("regimen_tasa", "tasa_autonomica"))
            required_formats = list(reg_info.get("formatos_requeridos") or required_formats)
            if ccaa_dir.name == "_template":
                portal_name = str(reg_info.get("portal_nombre") or portal_name)
                if regimen_tasa == "gratuita":
                    fee_amount = 0.0
                    fee_desc = f"Registro gratuito en {reg_info.get('nombre', resolved_ccaa)} (sin tasa autonómica)."
                else:
                    fee_desc = f"Tasa autonómica aplicable en {reg_info.get('nombre', resolved_ccaa)} ({reg_info.get('organismo', '')})."

        # Zona climática CTE (municipio YAML > tabla capitales/ciudades > default CC.AA. > C2)
        if mun_path.name != "municipio.yaml" and mun_data.get("climate_zone"):
            climate_zone = str(mun_data["climate_zone"])
        else:
            climate_zone = (
                CAPITAL_CLIMATE_ZONES.get(mun_slug)
                or CCAA_DEFAULT_CLIMATE_ZONES.get(str(resolved_ccaa).upper())
                or str(mun_data.get("climate_zone", "C2"))
            )

        return ResolvedPolicyBundle(
            ccaa=str(resolved_ccaa),
            municipio=mun_data.get("municipio", municipio) if mun_path.name != "municipio.yaml" else municipio,
            connector_id=ccaa_data.get("connector_id", "stub-generic"),
            portal_name=portal_name,
            portal_url=portal_url,
            regimen_tasa=regimen_tasa,
            required_formats=required_formats,
            climate_zone=climate_zone,
            plazo_referencia=ccaa_data.get("plazo_referencia", ""),
            software_recommended=software_recommended,
            fee_amount_eur=fee_amount,
            fee_description=fee_desc,
            mandatory_fields=mandatory_fields,
            rules=rules,
            checklist=checklist,
            municipal_alerts=municipal_alerts,
        )
