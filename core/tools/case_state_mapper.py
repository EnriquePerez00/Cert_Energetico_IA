"""Tool/Skill: CaseStateMapperTool — Etapa D: Mapeo al objeto canónico del expediente (4 bloques)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from core.models.expediente import EquipoTermico, Expediente


INMUEBLE_MAPPABLE_FIELDS: set[str] = {
    # Bloque 1: Administrativo e identificación
    "direccion",
    "escalera_piso_puerta",
    "municipio",
    "codigo_postal",
    "referencia_catastral",
    "titular_nombre",
    "titular_nif",
    "motivo_solicitud",
    # Bloque 2: Geometría y características generales
    "superficie_util_m2",
    "superficie_construida_m2",
    "altura_libre_m",
    "anio_construccion",
    "orientacion",
    "posicion_en_bloque",
    "plantas_sobre_rasante",
    "coordenadas_geo",
    "croquis_catastral_url",
    "uso_principal",
    # Bloque 3: Envolvente térmica
    "sistema_constructivo",
    "tipo_ventanas",
    "tipo_vidrio",
    "protecciones_solares",
    # Bloque 4: Instalaciones térmicas
    "sistema_acs",
    "sistema_calefaccion",
    "sistema_refrigeracion",
    "sistema_climatizacion",
}


@dataclass
class CaseMappingResult:
    applied_fields: list[str] = field(default_factory=list)
    equipos_added: int = 0
    conflicts: list[dict[str, Any]] = field(default_factory=list)


class CaseStateMapperTool:
    """Incorpora datos extraídos y equipos térmicos al Case State canónico con trazabilidad."""

    name = "case_state_mapper"
    description = (
        "Mapea campos extraídos de documentos, fotos o chat a los 4 bloques canónicos del expediente "
        "(Administrativo, Geometría, Envolvente, Instalaciones), preserva provenance y detecta conflictos."
    )

    def apply(
        self,
        expediente: Expediente,
        extracted_fields: dict[str, Any],
        source_label: str,
        *,
        confidence: float = 0.85,
        equipos: Optional[list[EquipoTermico]] = None,
        source_doc_id: Optional[str] = None,
    ) -> CaseMappingResult:
        result = CaseMappingResult()
        inm = expediente.inmueble

        for key, val in extracted_fields.items():
            if key in INMUEBLE_MAPPABLE_FIELDS and val is not None:
                conflict = inm.set_field_with_provenance(
                    field_name=key,
                    value=val,
                    source=source_label,
                    confidence=confidence,
                )
                result.applied_fields.append(key)
                if conflict:
                    result.conflicts.append(conflict)

        for eq in equipos or []:
            if source_doc_id:
                eq.source_doc_id = source_doc_id
            inm.add_or_update_equipo(eq)
            result.equipos_added += 1

        return result
