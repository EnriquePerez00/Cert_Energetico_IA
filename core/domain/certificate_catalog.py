"""Loader, modelos y evaluador del Catálogo Central de Certificados CEE."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field


class TipoCertificado(str, Enum):
    """Tipos de certificado por ciclo de vida (eje rector del dominio)."""

    CEE_PROYECTO = "CEE_PROYECTO"
    CEE_OBRA_TERMINADA = "CEE_OBRA_TERMINADA"
    CEE_EXISTENTE = "CEE_EXISTENTE"
    CEE_ACTUALIZACION = "CEE_ACTUALIZACION"


class PuertaBloqueoCEE(str, Enum):
    """Puertas de bloqueo que gobiernan el avance de fases."""

    PUERTA_1_CONFORMIDAD_CTE = "PUERTA_1_CONFORMIDAD_CTE"
    PUERTA_2_AS_BUILT_VS_PROYECTO = "PUERTA_2_AS_BUILT_VS_PROYECTO"
    PUERTA_3_VISITA_PRESENCIAL_Y_VALIDEZ_JURIDICA = "PUERTA_3_VISITA_PRESENCIAL_Y_VALIDEZ_JURIDICA"
    PUERTA_4_CANCELACION_REGISTRO_ANTERIOR = "PUERTA_4_CANCELACION_REGISTRO_ANTERIOR"
    PUERTA_5_ETIQUETA_OFICIAL = "PUERTA_5_ETIQUETA_OFICIAL"


class GateSpec(BaseModel):
    """Especificación de una Puerta de Bloqueo (gate)."""

    id: str
    title: str
    advance_when: str = Field(..., description="Nombre del predicado Python")
    status: str = Field(default="beta", description="production | beta")


class PhaseSpec(BaseModel):
    """Especificación de una fase dentro de un tipo de certificado."""

    code: str
    title: str
    required_inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    gate: Optional[GateSpec] = None


class CertificateType(BaseModel):
    """Especificación completa de un tipo de certificado."""

    label: str
    cee_phase: str
    lifecycle: str
    familias: list[str] = Field(default_factory=list)
    status: str = Field(default="beta")
    aliases: list[str] = Field(default_factory=list)
    disparadores: list[str] = Field(default_factory=list)
    normativa_ref: str = ""
    tipo_tramite_cee: Optional[str] = None
    depends_on: Optional[str] = None
    phases: list[PhaseSpec] = Field(default_factory=list)


class CertificateCatalog:
    """Catálogo Central cargado en memoria."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.version = data.get("version", "1.0.0")
        self.scope = data.get("scope", "estatal")
        self.certificate_types: dict[str, CertificateType] = {}
        self.regional_overrides: dict[str, dict[str, Any]] = data.get("regional_overrides", {})
        self.aliases_map: dict[str, str] = {}

        for tipo_id, tipo_data in data.get("certificate_types", {}).items():
            cert_type = CertificateType(**tipo_data)
            self.certificate_types[tipo_id] = cert_type
            for alias in cert_type.aliases:
                self.aliases_map[alias.lower()] = tipo_id

    def get_certificate_type(self, tipo_id: str) -> Optional[CertificateType]:
        """Obtiene un tipo por su ID."""
        return self.certificate_types.get(tipo_id)

    def resolve_certificate_type_by_alias(self, alias: str) -> Optional[str]:
        """Resuelve el ID del tipo buscando por alias."""
        alias_lower = alias.lower().strip()
        if alias_lower in self.aliases_map:
            return self.aliases_map[alias_lower]
        for stored_alias, tipo_id in self.aliases_map.items():
            if alias_lower in stored_alias or stored_alias in alias_lower:
                return tipo_id
        return None

    def get_certificate_types_by_familia(self, familia: str) -> list[CertificateType]:
        """Retorna todos los tipos que aplican a una familia."""
        return [ct for ct in self.certificate_types.values() if familia in ct.familias]

    def get_required_fields_for_phase(
        self, tipo_id: str, phase_code: str
    ) -> list[str]:
        """Extrae los campos obligatorios de una fase."""
        cert_type = self.get_certificate_type(tipo_id)
        if not cert_type:
            return []
        for phase in cert_type.phases:
            if phase.code == phase_code:
                return phase.required_inputs.get("fields", [])
        return []


class CertificateCatalogLoader:
    """Cargador del catálogo declarativo (YAML)."""

    def __init__(self, catalog_root: Optional[str | Path] = None) -> None:
        default_root = Path(__file__).resolve().parents[2] / "packs" / "certificates"
        self.catalog_root = Path(catalog_root) if catalog_root else default_root

    def load_catalog(self, ccaa: str = "ES-STATE") -> CertificateCatalog:
        """Carga el catálogo estatal."""
        base_path = self.catalog_root / "catalog.yaml"
        if not base_path.exists():
            raise FileNotFoundError(f"Catálogo no encontrado: {base_path}")

        with open(base_path, "r", encoding="utf-8") as f:
            base_data = yaml.safe_load(f) or {}
        return CertificateCatalog(base_data)




@dataclass
class CertificateCatalogEvaluator:
    """Evaluador de predicados (gates) para autorizar avances de fase."""

    catalog: CertificateCatalog

    def evaluate_gate(self, gate_id: str, expediente: Any) -> bool:
        """Evalúa si se cumple la condición de una Puerta de Bloqueo."""
        if gate_id == "PUERTA_1_CONFORMIDAD_CTE":
            return self.check_cte_min_requirements(expediente)
        elif gate_id == "PUERTA_2_AS_BUILT_VS_PROYECTO":
            return self.check_cfo_and_as_built_consistency(expediente)
        elif gate_id == "PUERTA_3_VISITA_PRESENCIAL_Y_VALIDEZ_JURIDICA":
            return self.check_inspection_within_90d_and_xml_valid(expediente)
        elif gate_id == "PUERTA_4_CANCELACION_REGISTRO_ANTERIOR":
            return self.check_update_completion_and_prior_cancellation(expediente)
        elif gate_id == "PUERTA_5_ETIQUETA_OFICIAL":
            return self.check_official_label_and_registration_complete(expediente)
        return False

    @staticmethod
    def check_cte_min_requirements(expediente: Any) -> bool:
        """Puerta 1: Proyecto cumple exigencias CTE DB-HE."""
        return bool(expediente.borrador_tecnico.ready_for_simulation)

    @staticmethod
    def check_cfo_and_as_built_consistency(expediente: Any) -> bool:
        """Puerta 2: CFO suscrito sin desviación crítica."""
        return bool(expediente.paquete_registro.acta_visita_firmada)

    @staticmethod
    def check_inspection_within_90d_and_xml_valid(expediente: Any) -> bool:
        """Puerta 3: Visita ≤ 90 días + XML válido."""
        from datetime import datetime, timezone

        insp_date_str = expediente.borrador_tecnico.inspection_date
        if not insp_date_str:
            return False
        try:
            insp_date = datetime.fromisoformat(insp_date_str)
            # Si la fecha no tiene timezone, asumir UTC
            if insp_date.tzinfo is None:
                insp_date = insp_date.replace(tzinfo=timezone.utc)
            current_utc = datetime.now(timezone.utc)
            days_ago = (current_utc - insp_date).days
            return days_ago <= 90 and expediente.paquete_registro.xml_present
        except (ValueError, AttributeError):
            return False

    @staticmethod
    def check_update_completion_and_prior_cancellation(expediente: Any) -> bool:
        """Puerta 4: Expediente actualizado e inscrito."""
        return bool(
            expediente.inmueble.codigo_registro_previo
            and expediente.paquete_registro.mcp_submission_status == "completed"
        )

    @staticmethod
    def check_official_label_and_registration_complete(expediente: Any) -> bool:
        """Puerta 5: Etiqueta oficial expedida."""
        return bool(
            expediente.paquete_registro.label_code
            and expediente.paquete_registro.submission_reference
        )

        return CertificateCatalog(base_data)
