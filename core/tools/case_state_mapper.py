"""Tool/Skill: CaseStateMapperTool — Etapa D: Mapeo al objeto canónico del expediente (4 bloques)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from core.models.expediente import CerramientoEnvolvente, EquipoTermico, Expediente, ZonaTermica


_CP_RE = re.compile(r"^\d{5}$")
_CP_PREFIX_TO_TERRITORY: dict[str, tuple[str, str]] = {
    "08": ("ES-CT", "Barcelona"),
    "17": ("ES-CT", "Girona"),
    "25": ("ES-CT", "Lleida"),
    "43": ("ES-CT", "Tarragona"),
    "28": ("ES-MD", "Madrid"),
    "46": ("ES-VC", "Valencia"),
    "41": ("ES-AN", "Sevilla"),
}

# Patrones de producto: impide confundir "3-4 zonas" con "3º planta 4ª puerta"
_PRODUCT_PATTERN_RE = re.compile(
    r"(\b\d+[-–]\d+\s+(?:zonas?|kg|g|l|cm|mm|w|kw|kva|hp|rpm|db|db\(a\)|bar|v|a|°c|°f)\b)|"
    r"(\bmodelo\s+\d+[-–]\d+\b)|"
    r"(\bserie\s+\d+[-–]\d+\b)",
    re.IGNORECASE
)


def _is_official_document_type(source_label: str) -> bool:
    """Devuelve True si la fuente es un documento de tipo oficial/catastral (no genérico)."""
    src = (source_label or "").lower()
    return any(
        src.startswith(p)
        for p in ("doc:catastro", "doc:recibo_ibi", "doc:escritura_nota_simple", 
                  "doc:xml_cee", "doc:nota_simple", "doc:plano", "api:catastro")
    )


def _is_product_derived_value(value_str: str) -> bool:
    """Devuelve True si el valor parece venir de una descripción de producto (ej. '3-4 zonas')."""
    if not isinstance(value_str, str):
        return False
    return bool(_PRODUCT_PATTERN_RE.search(value_str))



def _validate_field_value(field_name: str, value: Any) -> tuple[bool, Optional[str]]:
    """Validación sintáctica y de rangos plausibles determinista ($0) antes de persistir."""
    if field_name in ("superficie_util_m2", "superficie_construida_m2"):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return False, f"{field_name} no numérico"
        if not (10.0 <= v <= 50000.0):
            return False, f"{field_name}={v} fuera de rango plausible (10–50.000 m²)"
    elif field_name == "altura_libre_m":
        try:
            v = float(value)
        except (TypeError, ValueError):
            return False, "altura_libre_m no numérico"
        if not (1.8 <= v <= 12.0):
            return False, f"altura_libre_m={v} fuera de rango plausible (1,8–12,0 m)"
    elif field_name == "anio_construccion":
        try:
            v = int(value)
        except (TypeError, ValueError):
            return False, "anio_construccion no entero"
        if not (1800 <= v <= 2030):
            return False, f"anio_construccion={v} fuera de rango plausible (1800–2030)"
    elif field_name == "codigo_postal":
        s = str(value).strip()
        if not _CP_RE.fullmatch(s):
            return False, f"codigo_postal='{s}' inválido (se esperan 5 dígitos)"
    return True, None


INMUEBLE_MAPPABLE_FIELDS: set[str] = {
    # Bloque 1: Administrativo e identificación
    "direccion",
    "escalera_piso_puerta",
    "direccion_componentes",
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
    "numero_viviendas",
    "objeto_registral",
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
    rejected_fields: list[dict[str, Any]] = field(default_factory=list)
    equipos_added: int = 0
    conflicts: list[dict[str, Any]] = field(default_factory=list)


class CaseStateMapperTool:
    """Incorpora datos extraídos y equipos térmicos al Case State canónico con trazabilidad."""

    name = "case_state_mapper"
    description = (
        "Mapea campos extraídos de documentos, fotos o chat a los 4 bloques canónicos del expediente "
        "(Administrativo, Geometría, Envolvente, Instalaciones), preserva provenance, valida rangos y detecta conflictos."
    )

    def apply(
        self,
        expediente: Expediente,
        extracted_fields: dict[str, Any],
        source_label: str,
        *,
        confidence: float = 0.85,
        equipos: Optional[list[EquipoTermico]] = None,
        zonas_termicas: Optional[list[ZonaTermica]] = None,
        cerramientos: Optional[list[CerramientoEnvolvente]] = None,
        source_doc_id: Optional[str] = None,
        replace_address: bool = False,
        force_override: bool = False,
    ) -> CaseMappingResult:
        result = CaseMappingResult()
        inm = expediente.inmueble

        for key, val in extracted_fields.items():
            if key in INMUEBLE_MAPPABLE_FIELDS and val is not None:
                is_valid, err_reason = _validate_field_value(key, val)
                if not is_valid:
                    result.rejected_fields.append({"field": key, "value": val, "reason": err_reason})
                    continue

                effective_val = val
                # No sobrescribir una dirección con calle+número por un topónimo genérico sin número (ej. "Eixample")
                if (
                    key == "direccion"
                    and not replace_address
                    and not force_override
                    and inm.direccion
                    and re.search(r"\d+", str(inm.direccion))
                    and not re.search(r"\d+", str(effective_val or ""))
                ):
                    result.rejected_fields.append({
                        "field": key,
                        "value": val,
                        "reason": "Topónimo sin número rechazado — se mantiene dirección con número ya registrada"
                    })
                    continue

                # No mapear escalera_piso_puerta desde documentos genéricos (doc:otro, doc:factura, etc.)
                # Solo de documentos oficiales catastral/ibi/escritura o si ya hay dato del usuario
                if (
                    key == "escalera_piso_puerta"
                    and not replace_address
                    and not force_override
                    and inm.escalera_piso_puerta
                    and not _is_official_document_type(source_label)
                ):
                    result.rejected_fields.append({
                        "field": key,
                        "value": val,
                        "reason": "Campo escalera/planta/puerta de documento no-oficial rechazado — se mantiene dato del usuario"
                    })
                    continue

                # Descartar escalera_piso_puerta si parece derivado de producto (ej. "3-4" de "3-4 zonas")
                if key == "escalera_piso_puerta" and _is_product_derived_value(str(val)):
                    result.rejected_fields.append({
                        "field": key,
                        "value": val,
                        "reason": "Valor parece provenir de descripción de producto (ej. '3-4 zonas'), no de dirección"
                    })
                    continue


                # Merge parcial para direccion_componentes: corregir solo el portal ("es el 97")
                # NO debe borrar escalera, planta ni puerta ya aportadas por el usuario.
                if (
                    key == "direccion_componentes"
                    and isinstance(val, dict)
                    and isinstance(inm.direccion_componentes, dict)
                    and not replace_address
                ):
                    merged = dict(inm.direccion_componentes)
                    for sub_k, sub_v in val.items():
                        if sub_v not in (None, ""):
                            merged[sub_k] = sub_v
                    effective_val = merged

                conflict = inm.set_field_with_provenance(
                    field_name=key,
                    value=effective_val,
                    source=source_label,
                    confidence=confidence,
                    force_override=force_override,
                )
                result.applied_fields.append(key)
                if conflict:
                    result.conflicts.append(conflict)

                # Inferencia determinista ($0) de CCAA/municipio a partir de código postal válido
                if key == "codigo_postal":
                    prefix = str(effective_val).strip()[:2]
                    if terr := _CP_PREFIX_TO_TERRITORY.get(prefix):
                        ccaa_inf, mun_inf = terr
                        if not inm.ccaa:
                            inm.ccaa = ccaa_inf
                        if not inm.municipio:
                            inm.set_field_with_provenance(
                                "municipio", mun_inf, source="inferred:codigo_postal", confidence=0.90
                            )

        for eq in equipos or []:
            if source_doc_id:
                eq.source_doc_id = source_doc_id
            inm.add_or_update_equipo(eq)
            result.equipos_added += 1

        for z in zonas_termicas or []:
            z.source = source_label
            if source_doc_id:
                z.source_doc_id = source_doc_id
            if not any(ez.nombre == z.nombre and ez.superficie_util_m2 == z.superficie_util_m2 for ez in inm.zonas_termicas):
                inm.zonas_termicas.append(z)

        for c in cerramientos or []:
            c.source = source_label
            if source_doc_id:
                c.source_doc_id = source_doc_id
            if not any(
                ec.tipo == c.tipo and ec.nombre == c.nombre and ec.transmitancia_u_w_m2k == c.transmitancia_u_w_m2k
                for ec in inm.cerramientos
            ):
                inm.cerramientos.append(c)

        return result
