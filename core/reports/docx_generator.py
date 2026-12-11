"""Generador incremental de Informes Técnicos CEE en formato Word (.docx) — Casos A, B y C.

Mantiene las 3 plantillas originales (.docx) intactas en `core/reports/templates/docx/`,
rellena automáticamente los campos disponibles desde el Expediente + PerfilUsuario,
deja los campos vacíos con sus marcadores originales (`________` / `[ ]`) y guarda
el documento codificado por expediente en DocumentVaultTool con trazabilidad SHA-256.
"""

from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path
from typing import Any, Optional

from docx import Document
from docx.shared import Inches

from core.models.expediente import (
    Documento,
    EstadoValidacionDoc,
    Expediente,
    FamiliaEdificacion,
    TipoDocumento,
    TipologiaEdificatoria,
    utc_now_iso,
)
from core.models.user_profile import PerfilUsuario
from core.tools.document_vault import DocumentVaultTool

DOCX_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates" / "docx"

CASO_METADATA: dict[str, dict[str, str]] = {
    "A": {
        "code": "A",
        "title": "Caso A · Vivienda Individual en Bloque Plurifamiliar (Piso / Apartamento)",
        "short_title": "Caso A (Piso / Apartamento)",
        "template_file": "informe_tecnico_caso_a.docx",
    },
    "B": {
        "code": "B",
        "title": "Caso B · Edificio Completo Residencial Plurifamiliar (Bloque de Viviendas)",
        "short_title": "Caso B (Edificio Completo)",
        "template_file": "informe_tecnico_caso_b.docx",
    },
    "C": {
        "code": "C",
        "title": "Caso C · Vivienda Unifamiliar Aislada / Pareada / Adosada",
        "short_title": "Caso C (Unifamiliar)",
        "template_file": "informe_tecnico_caso_c.docx",
    },
}


def resolve_informe_caso(expediente: Expediente) -> str:
    """Determina automáticamente la plantilla (A, B o C) según la tipología del expediente."""
    it = expediente.informe_tecnico
    if it.caso_manual_override and it.caso in CASO_METADATA:
        return it.caso

    inm = expediente.inmueble
    if (
        expediente.tipologia_edificatoria == TipologiaEdificatoria.BLOQUE_VIVIENDAS_PLURIFAMILIAR
        or (inm.objeto_registral or "").lower() == "edificio"
        or expediente.familia == FamiliaEdificacion.F_EDIFICIO_ITE
    ):
        return "B"

    if (
        expediente.tipologia_edificatoria == TipologiaEdificatoria.VIVIENDA_UNIFAMILIAR_NUEVA
        or (inm.posicion_en_bloque or "").lower() == "unifamiliar"
        or inm.edificio_aislado
    ):
        return "C"

    if it.caso in CASO_METADATA:
        return it.caso
    return "A"


def _fmt_num(val: Optional[float | int], suffix: str = "", decimals: int = 1) -> str:
    if val is None:
        return ""
    if isinstance(val, int) or (isinstance(val, float) and val.is_integer()):
        return f"{int(val)}{suffix}"
    return f"{val:.{decimals}f}{suffix}"


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return s


def _checkbox_line(options: list[tuple[str, list[str]]], selected_value: str) -> str:
    """Marca [X] en la opción coincidente y [ ] en el resto."""
    sel = (selected_value or "").strip().lower()
    parts: list[str] = []
    for label, keywords in options:
        checked = bool(sel and any(k in sel for k in keywords))
        parts.append(f"[{'X' if checked else ' '}] {label}")
    return "  ".join(parts)


def _yes_no_box(value: Optional[bool | str]) -> str:
    if value is True or str(value).strip().lower() in ("si", "sí", "yes", "true", "1"):
        return "[X] Sí  [ ] No"
    if value is False or str(value).strip().lower() in ("no", "false", "0"):
        return "[ ] Sí  [X] No"
    return "[ ] Sí  [ ] No"


def _set_cell_text(cell: Any, text: str) -> None:
    """Reemplaza el texto de una celda preservando tipografía, tamaño y color originales."""
    if not text:
        return
    p0 = cell.paragraphs[0]
    font_name = "Arial"
    font_size = None
    font_color = None
    font_bold = None
    if p0.runs:
        r0 = p0.runs[0]
        if r0.font.name:
            font_name = r0.font.name
        font_size = r0.font.size
        font_color = r0.font.color.rgb if r0.font.color else None
        font_bold = r0.font.bold

    # Limpiar párrafos adicionales
    for p in cell.paragraphs[1:]:
        p._element.getparent().remove(p._element)

    p0.text = ""
    lines = text.split("\n")
    for idx, line in enumerate(lines):
        if idx > 0:
            p0.add_run().add_break()
        run = p0.add_run(line)
        run.font.name = font_name
        if font_size is not None:
            run.font.size = font_size
        if font_color is not None:
            run.font.color.rgb = font_color
        if font_bold is not None:
            run.font.bold = font_bold


def _append_signature_image(cell: Any, b64_data: Optional[str]) -> None:
    """Incrusta la imagen PNG de firma manuscrita (base64) en la celda de firma si existe."""
    if not b64_data:
        return
    try:
        raw_b64 = b64_data.split(",", 1)[1] if "," in b64_data else b64_data
        img_bytes = base64.b64decode(raw_b64)
        p = cell.add_paragraph()
        run = p.add_run()
        run.add_picture(io.BytesIO(img_bytes), width=Inches(1.8))
    except Exception:
        pass


def build_informe_view_model(
    expediente: Expediente,
    user_profile: Optional[PerfilUsuario] = None,
) -> dict[str, Any]:
    """Construye el modelo de datos consolidado para el editor web y el generador .docx."""
    caso = resolve_informe_caso(expediente)
    inm = expediente.inmueble
    draft = expediente.borrador_tecnico
    ov = expediente.informe_tecnico.overrides or {}

    def _get(ov_key: str, fallback: Any = "") -> str:
        if ov_key in ov and _clean_str(ov[ov_key]):
            return _clean_str(ov[ov_key])
        return _clean_str(fallback)

    def _source(field_name: str, ov_key: Optional[str] = None, has_val: bool = False) -> str:
        if ov_key and ov_key in ov and _clean_str(ov[ov_key]):
            return "formulario_web"
        prov = inm.campos_provenance.get(field_name)
        if prov and _clean_str(prov.value):
            return prov.source
        return "expediente" if has_val else "pendiente"

    # Datos técnico (borrador_tecnico -> PerfilUsuario -> overrides)
    prof_title = ""
    prof_name = ""
    if user_profile:
        prof_name = f"{user_profile.nombre} {user_profile.apellidos}".strip()
        prof_title = user_profile.titulo_habilitante or ""
    tech_name = _get("tecnico_nombre", draft.technician_name or prof_name)
    tech_qual = _get("tecnico_titulacion", draft.technician_qualification or prof_title or "")
    tech_col_parts = [p for p in [draft.technician_college, draft.technician_collegiate_no or (user_profile.numero_colegiado if user_profile else "")] if p]
    tech_college = _get("tecnico_colegio_num", " · ".join(tech_col_parts))
    prof_contact_parts = []
    if user_profile:
        if user_profile.telefono:
            prof_contact_parts.append(user_profile.telefono)
        if user_profile.email_facturacion:
            prof_contact_parts.append(user_profile.email_facturacion)
    tech_contact = _get("tecnico_contacto", " / ".join(prof_contact_parts))

    # Municipio / CP / CCAA
    loc_parts = [p for p in [inm.municipio, inm.codigo_postal, inm.ccaa] if p]
    municipio_cp_ccaa = _get("municipio_cp_ccaa", " / ".join(loc_parts))

    # Detección automática de evidencias en expediente.documentos (Sección 9)
    doc_types_present = {d.doc_type for d in expediente.documentos}
    has_catastro = TipoDocumento.CATASTRO in doc_types_present or bool(inm.referencia_catastral)
    has_placa_eq = bool(
        doc_types_present
        & {
            TipoDocumento.FOTO_PLACA_CALDERA_ACS,
            TipoDocumento.FOTO_PLACA_CLIMA,
            TipoDocumento.FICHA_EQUIPO_FOTO,
        }
    )
    has_ventanas_foto = TipoDocumento.FOTO_VENTANA_ENVOLVENTE in doc_types_present
    has_fachada_foto = TipoDocumento.FOTO_FACHADA_SALON in doc_types_present
    has_calc_file = bool(
        doc_types_present & {TipoDocumento.XML_CEE, TipoDocumento.ARCHIVO_FUENTE_MOTOR}
    ) or bool(draft.ce3x_xml_doc_id)

    # Valores canónicos consolidados
    fields: dict[str, dict[str, Any]] = {
        # Sección 1: Inmueble y visita
        "direccion": {
            "label": "Dirección completa",
            "value": _get("direccion", inm.direccion or ""),
            "source": _source("direccion", "direccion", bool(inm.direccion)),
        },
        "referencia_catastral": {
            "label": "Referencia Catastral (20 d)",
            "value": _get("referencia_catastral", inm.referencia_catastral or ""),
            "source": _source("referencia_catastral", "referencia_catastral", bool(inm.referencia_catastral)),
        },
        "escalera_piso_puerta": {
            "label": "Escalera / Planta / Puerta",
            "value": _get("escalera_piso_puerta", inm.escalera_piso_puerta or ""),
            "source": _source("escalera_piso_puerta", "escalera_piso_puerta", bool(inm.escalera_piso_puerta)),
        },
        "municipio_cp_ccaa": {
            "label": "Municipio / C.P. / CCAA",
            "value": municipio_cp_ccaa,
            "source": _source("municipio", "municipio_cp_ccaa", bool(municipio_cp_ccaa)),
        },
        "anio_construccion": {
            "label": "Año de construcción",
            "value": _get("anio_construccion", _fmt_num(inm.anio_construccion)),
            "source": _source("anio_construccion", "anio_construccion", inm.anio_construccion is not None),
        },
        "superficie_util_m2": {
            "label": "Superficie útil habitable (m²)",
            "value": _get("superficie_util_m2", _fmt_num(inm.superficie_util_m2)),
            "source": _source("superficie_util_m2", "superficie_util_m2", inm.superficie_util_m2 is not None),
        },
        "superficie_construida_m2": {
            "label": "Superficie construida (m²)",
            "value": _get("superficie_construida_m2", _fmt_num(inm.superficie_construida_m2)),
            "source": _source("superficie_construida_m2", "superficie_construida_m2", inm.superficie_construida_m2 is not None),
        },
        "altura_libre_m": {
            "label": "Altura libre media (m)",
            "value": _get("altura_libre_m", _fmt_num(inm.altura_libre_m, decimals=2)),
            "source": _source("altura_libre_m", "altura_libre_m", inm.altura_libre_m is not None),
        },
        "zona_climatica": {
            "label": "Zona climática CTE",
            "value": _get("zona_climatica", draft.climate_zone or ""),
            "source": "formulario_web" if ov.get("zona_climatica") else "borrador_tecnico",
        },
        "motivo_solicitud": {
            "label": "Uso / Destino actual (Venta / Alquiler / Reforma)",
            "value": _get("motivo_solicitud", inm.motivo_solicitud or expediente.disparador or ""),
            "source": _source("motivo_solicitud", "motivo_solicitud", bool(inm.motivo_solicitud)),
        },
        "fecha_visita": {
            "label": "Fecha de visita presencial",
            "value": _get("fecha_visita", draft.inspection_date or ""),
            "source": "formulario_web" if ov.get("fecha_visita") else ("hitl" if draft.inspection_date else "pendiente"),
        },
        "tecnico_visita": {
            "label": "Técnico actuante en visita",
            "value": _get("tecnico_visita", tech_name),
            "source": "formulario_web" if ov.get("tecnico_visita") else ("perfil" if tech_name else "pendiente"),
        },
        # Campos específicos Caso B (Edificio completo)
        "denominacion_edificio": {
            "label": "Nombre / Denominación comunidad",
            "value": _get("denominacion_edificio", f"Comunidad de Propietarios {inm.direccion}" if inm.direccion else ""),
            "source": "formulario_web" if ov.get("denominacion_edificio") else ("inmueble" if inm.direccion else "pendiente"),
        },
        "numero_viviendas": {
            "label": "N.º total de viviendas",
            "value": _get("numero_viviendas", _fmt_num(inm.numero_viviendas)),
            "source": _source("numero_viviendas", "numero_viviendas", inm.numero_viviendas is not None),
        },
        "numero_locales": {
            "label": "N.º locales comerciales",
            "value": _get("numero_locales", ""),
            "source": "formulario_web" if ov.get("numero_locales") else "pendiente",
        },
        "numero_portales": {
            "label": "N.º de portales / escaleras",
            "value": _get("numero_portales", ""),
            "source": "formulario_web" if ov.get("numero_portales") else "pendiente",
        },
        "plantas_sobre_rasante": {
            "label": "N.º plantas sobre rasante",
            "value": _get("plantas_sobre_rasante", _fmt_num(inm.plantas_sobre_rasante)),
            "source": _source("plantas_sobre_rasante", "plantas_sobre_rasante", inm.plantas_sobre_rasante is not None),
        },
        "plantas_bajo_rasante": {
            "label": "N.º plantas bajo rasante",
            "value": _get("plantas_bajo_rasante", ""),
            "source": "formulario_web" if ov.get("plantas_bajo_rasante") else "pendiente",
        },
        # Campos específicos Caso C (Unifamiliar)
        "tipologia_unifamiliar": {
            "label": "Tipología unifamiliar (Aislada / Pareada / Adosada)",
            "value": _get("tipologia_unifamiliar", "Aislada" if inm.edificio_aislado else ""),
            "source": "formulario_web" if ov.get("tipologia_unifamiliar") else ("inmueble" if inm.edificio_aislado else "pendiente"),
        },
        "volumen_bruto_m3": {
            "label": "Volumen bruto calefactado (m³)",
            "value": _get(
                "volumen_bruto_m3",
                _fmt_num(inm.superficie_util_m2 * (inm.altura_libre_m or 2.6))
                if inm.superficie_util_m2
                else "",
            ),
            "source": "formulario_web" if ov.get("volumen_bruto_m3") else ("calculado" if inm.superficie_util_m2 else "pendiente"),
        },
        "compacidad": {
            "label": "Compacidad V/A (m³/m²)",
            "value": _get("compacidad", ""),
            "source": "formulario_web" if ov.get("compacidad") else "pendiente",
        },
        # Sección 2: Técnico y Propietario / Solicitante
        "tecnico_nombre": {
            "label": "Técnico · Nombre y Apellidos",
            "value": tech_name,
            "source": "formulario_web" if ov.get("tecnico_nombre") else ("perfil" if tech_name else "pendiente"),
        },
        "tecnico_titulacion": {
            "label": "Técnico · Titulación habilitante",
            "value": tech_qual,
            "source": "formulario_web" if ov.get("tecnico_titulacion") else ("borrador_tecnico" if tech_qual else "pendiente"),
        },
        "tecnico_colegio_num": {
            "label": "Técnico · Colegio y N.º Colegiado",
            "value": tech_college,
            "source": "formulario_web" if ov.get("tecnico_colegio_num") else ("perfil" if tech_college else "pendiente"),
        },
        "tecnico_contacto": {
            "label": "Técnico · Teléfono / Email",
            "value": tech_contact,
            "source": "formulario_web" if ov.get("tecnico_contacto") else ("perfil" if tech_contact else "pendiente"),
        },
        "titular_nombre": {
            "label": "Propietario / Solicitante · Nombre o Razón Social",
            "value": _get("titular_nombre", inm.titular_nombre or ""),
            "source": _source("titular_nombre", "titular_nombre", bool(inm.titular_nombre)),
        },
        "titular_nif": {
            "label": "Propietario / Solicitante · NIF / NIE / CIF",
            "value": _get("titular_nif", inm.titular_nif or ""),
            "source": _source("titular_nif", "titular_nif", bool(inm.titular_nif)),
        },
        "titular_telefono": {
            "label": "Propietario / Solicitante · Teléfono",
            "value": _get("titular_telefono", inm.titular_telefono or ""),
            "source": _source("titular_telefono", "titular_telefono", bool(inm.titular_telefono)),
        },
        "titular_email": {
            "label": "Propietario / Solicitante · Correo electrónico",
            "value": _get("titular_email", inm.titular_email or ""),
            "source": _source("titular_email", "titular_email", bool(inm.titular_email)),
        },
        "representante_admin": {
            "label": "Representante / Administrador de Fincas",
            "value": _get("representante_admin", inm.representante_autorizado or ""),
            "source": _source("representante_autorizado", "representante_admin", bool(inm.representante_autorizado)),
        },
        # Sección 3 y 4: Envolvente y Huecos (resumen principal desde expediente + overrides)
        "envolvente_fachada_orientacion": {
            "label": "Orientación fachada principal",
            "value": _get("envolvente_fachada_orientacion", inm.orientacion or ""),
            "source": _source("orientacion", "envolvente_fachada_orientacion", bool(inm.orientacion)),
        },
        "envolvente_composicion": {
            "label": "Composición fachada / sistema constructivo",
            "value": _get("envolvente_composicion", inm.sistema_constructivo or draft.envelope_summary or ""),
            "source": _source("sistema_constructivo", "envolvente_composicion", bool(inm.sistema_constructivo)),
        },
        "envolvente_u_fachada": {
            "label": "Transmitancia U fachada (W/m²K)",
            "value": _get("envolvente_u_fachada", ""),
            "source": "formulario_web" if ov.get("envolvente_u_fachada") else "pendiente",
        },
        "huecos_marco": {
            "label": "Tipo de marco predominante",
            "value": _get("huecos_marco", inm.tipo_ventanas or ""),
            "source": _source("tipo_ventanas", "huecos_marco", bool(inm.tipo_ventanas)),
        },
        "huecos_vidrio": {
            "label": "Tipo de vidrio predominante",
            "value": _get("huecos_vidrio", inm.tipo_vidrio or ""),
            "source": _source("tipo_vidrio", "huecos_vidrio", bool(inm.tipo_vidrio)),
        },
        "huecos_proteccion_solar": {
            "label": "Protección solar / sombras",
            "value": _get("huecos_proteccion_solar", inm.protecciones_solares or ""),
            "source": _source("protecciones_solares", "huecos_proteccion_solar", bool(inm.protecciones_solares)),
        },
        "huecos_u": {
            "label": "Transmitancia U hueco (W/m²K)",
            "value": _get("huecos_u", ""),
            "source": "formulario_web" if ov.get("huecos_u") else "pendiente",
        },
        # Sección 5: Instalaciones térmicas
        "sistema_calefaccion": {
            "label": "Sistema de Calefacción",
            "value": _get("sistema_calefaccion", inm.sistema_calefaccion or inm.sistema_climatizacion or ""),
            "source": _source("sistema_calefaccion", "sistema_calefaccion", bool(inm.sistema_calefaccion)),
        },
        "sistema_refrigeracion": {
            "label": "Sistema de Refrigeración",
            "value": _get("sistema_refrigeracion", inm.sistema_refrigeracion or ""),
            "source": _source("sistema_refrigeracion", "sistema_refrigeracion", bool(inm.sistema_refrigeracion)),
        },
        "sistema_acs": {
            "label": "Agua Caliente Sanitaria (ACS)",
            "value": _get("sistema_acs", inm.sistema_acs or ""),
            "source": _source("sistema_acs", "sistema_acs", bool(inm.sistema_acs)),
        },
        "energias_renovables": {
            "label": "Energías Renovables (Solar térmica / FV)",
            "value": _get("energias_renovables", ""),
            "source": "formulario_web" if ov.get("energias_renovables") else "pendiente",
        },
        "ventilacion": {
            "label": "Ventilación y Calidad del Aire",
            "value": _get("ventilacion", _fmt_num(inm.caudal_ventilacion_m3_h, " m³/h") if inm.caudal_ventilacion_m3_h else ""),
            "source": "formulario_web" if ov.get("ventilacion") else ("inmueble" if inm.caudal_ventilacion_m3_h else "pendiente"),
        },
        # Sección 6: Resultados del cálculo oficial
        "energia_primaria": {
            "label": "Consumo Energía Primaria No Renovable (kWh/m²·año)",
            "value": _get("energia_primaria", _fmt_num(draft.primary_energy_kwh_m2)),
            "source": "formulario_web" if ov.get("energia_primaria") else ("borrador_tecnico" if draft.primary_energy_kwh_m2 is not None else "pendiente"),
        },
        "letra_ep": {
            "label": "Letra Calificación E.P.",
            "value": _get("letra_ep", draft.estimated_rating or ""),
            "source": "formulario_web" if ov.get("letra_ep") else ("borrador_tecnico" if draft.estimated_rating else "pendiente"),
        },
        "emisiones_co2": {
            "label": "Emisiones CO₂ (kg CO₂/m²·año)",
            "value": _get("emisiones_co2", _fmt_num(draft.co2_kg_m2)),
            "source": "formulario_web" if ov.get("emisiones_co2") else ("borrador_tecnico" if draft.co2_kg_m2 is not None else "pendiente"),
        },
        "letra_co2": {
            "label": "Letra Calificación CO₂",
            "value": _get("letra_co2", draft.estimated_rating or ""),
            "source": "formulario_web" if ov.get("letra_co2") else ("borrador_tecnico" if draft.estimated_rating else "pendiente"),
        },
        "demanda_calefaccion": {
            "label": "Demanda Calefacción (kWh/m²·año)",
            "value": _get("demanda_calefaccion", _fmt_num(draft.heating_demand_kwh_m2)),
            "source": "formulario_web" if ov.get("demanda_calefaccion") else ("borrador_tecnico" if draft.heating_demand_kwh_m2 is not None else "pendiente"),
        },
        "demanda_refrigeracion": {
            "label": "Demanda Refrigeración (kWh/m²·año)",
            "value": _get("demanda_refrigeracion", _fmt_num(draft.cooling_demand_kwh_m2)),
            "source": "formulario_web" if ov.get("demanda_refrigeracion") else ("borrador_tecnico" if draft.cooling_demand_kwh_m2 is not None else "pendiente"),
        },
        # Sección 9: Evidencias (Sí/No)
        "ev_catastro": {
            "label": "Consulta descriptiva y gráfica de Catastro",
            "value": _get("ev_catastro", "si" if has_catastro else ""),
            "source": "formulario_web" if ov.get("ev_catastro") else ("documentos" if has_catastro else "pendiente"),
        },
        "ev_placa_equipos": {
            "label": "Placa de características caldera / termo / split / aerotermia",
            "value": _get("ev_placa_equipos", "si" if has_placa_eq else ""),
            "source": "formulario_web" if ov.get("ev_placa_equipos") else ("documentos" if has_placa_eq else "pendiente"),
        },
        "ev_carpinterias": {
            "label": "Medición de carpinterías y acristalamiento",
            "value": _get("ev_carpinterias", "si" if has_ventanas_foto else ""),
            "source": "formulario_web" if ov.get("ev_carpinterias") else ("documentos" if has_ventanas_foto else "pendiente"),
        },
        "ev_fachadas": {
            "label": "Fotografías de fachadas / sombras / patio",
            "value": _get("ev_fachadas", "si" if has_fachada_foto else ""),
            "source": "formulario_web" if ov.get("ev_fachadas") else ("documentos" if has_fachada_foto else "pendiente"),
        },
        "ev_fichero_calculo": {
            "label": "Fichero oficial de cálculo (.ced / .cte / .xml)",
            "value": _get("ev_fichero_calculo", "si" if has_calc_file else ""),
            "source": "formulario_web" if ov.get("ev_fichero_calculo") else ("documentos" if has_calc_file else "pendiente"),
        },
    }

    # Calcular completitud sobre campos clave aplicables al caso
    core_keys = [
        "direccion",
        "referencia_catastral",
        "municipio_cp_ccaa",
        "anio_construccion",
        "superficie_util_m2",
        "zona_climatica",
        "fecha_visita",
        "tecnico_nombre",
        "tecnico_colegio_num",
        "titular_nombre",
        "titular_nif",
        "titular_email",
        "envolvente_composicion",
        "huecos_marco",
        "huecos_vidrio",
        "sistema_calefaccion",
        "sistema_acs",
        "energia_primaria",
        "letra_ep",
        "emisiones_co2",
    ]
    filled = sum(1 for k in core_keys if bool(fields[k]["value"]))
    total = len(core_keys)

    return {
        "caso": caso,
        "caso_meta": CASO_METADATA[caso],
        "fields": fields,
        "measures": draft.recommended_measures,
        "equipos": inm.equipos_termicos,
        "firma": expediente.informe_tecnico.firma,
        "completeness": {
            "filled": filled,
            "total": total,
            "pct": int((filled / total) * 100) if total else 0,
        },
    }


def _apply_measures_table(table: Any, expediente: Expediente, caso: str) -> None:
    """Rellena la tabla de medidas de mejora (Sección 7 u 8) con recommended_measures."""
    measures = expediente.borrador_tecnico.recommended_measures
    if not measures:
        return
    max_rows = min(len(measures), len(table.rows) - 1)
    for idx in range(max_rows):
        m = measures[idx]
        row = table.rows[idx + 1]
        if len(row.cells) >= 6:
            if m.title and m.justification:
                _set_cell_text(row.cells[1], f"{m.title}: {m.justification}")
            if m.estimated_cost_eur:
                _set_cell_text(row.cells[2], f"{m.estimated_cost_eur:,.0f} €".replace(",", "."))
            if m.estimated_saving_pct:
                _set_cell_text(row.cells[3], f"{m.estimated_saving_pct:.0f} %")
            if caso == "B":
                # En Caso B col 4 es Reducción Emisiones
                if m.estimated_saving_pct:
                    _set_cell_text(row.cells[4], f"{m.estimated_saving_pct:.0f} %")
            else:
                if m.payback_years:
                    _set_cell_text(row.cells[4], f"{m.payback_years:.1f} años")
            if m.target_rating:
                ep_txt = f" ({m.new_primary_energy_kwh_m2:.1f} kWh/m²a)" if m.new_primary_energy_kwh_m2 else ""
                _set_cell_text(row.cells[5], f"Letra: {m.target_rating}{ep_txt}")


def _apply_signatures_table(table: Any, expediente: Expediente) -> None:
    """Estampa el estado de firma digital del técnico y del cliente en la Sección 10."""
    firma = expediente.informe_tecnico.firma
    if len(table.rows) < 2 or len(table.rows[1].cells) < 2:
        return

    tech_cell = table.rows[1].cells[0]
    client_cell = table.rows[1].cells[1]

    if firma.technician_signature:
        ts = firma.technician_signature
        date_str = (ts.signed_at or "")[:10]
        text = (
            f"FIRMADO DIGITALMENTE POR TÉCNICO COMPETENTE\n"
            f"Nombre: {ts.signer_name}\n"
            f"Identificación / Colegiado: {ts.signer_id_doc or '—'}\n"
            f"Fecha y hora (UTC): {ts.signed_at}\n"
            f"Método: {ts.signature_method}\n"
            f"Huella verificación: {(ts.verification_hash or '')[:16]}…\n"
            f"Fecha de emisión: {date_str}"
        )
        _set_cell_text(tech_cell, text)
        _append_signature_image(tech_cell, ts.signature_image_b64)

    if firma.client_signature:
        cs = firma.client_signature
        date_str = (cs.signed_at or "")[:10]
        text = (
            f"FIRMADO DIGITALMENTE POR PROPIEDAD / SOLICITANTE\n"
            f"Nombre: {cs.signer_name}\n"
            f"NIF / NIE / CIF: {cs.signer_id_doc or '—'}\n"
            f"Email verificado: {cs.signer_email or '—'}\n"
            f"Fecha y hora (UTC): {cs.signed_at}\n"
            f"Huella verificación: {(cs.verification_hash or '')[:16]}…\n"
            f"Fecha de recepción / conformidad: {date_str}"
        )
        _set_cell_text(client_cell, text)
        _append_signature_image(client_cell, cs.signature_image_b64)


def render_informe_tecnico_docx(
    expediente: Expediente,
    user_profile: Optional[PerfilUsuario] = None,
) -> tuple[bytes, str, str]:
    """Genera el archivo .docx rellenado para el expediente a partir de la plantilla del caso A, B o C.

    Returns:
        (docx_bytes, filename, caso)
    """
    vm = build_informe_view_model(expediente, user_profile=user_profile)
    caso = vm["caso"]
    f = {k: v["value"] for k, v in vm["fields"].items()}
    tpl_path = DOCX_TEMPLATES_DIR / CASO_METADATA[caso]["template_file"]
    doc = Document(str(tpl_path))
    tables = doc.tables

    if caso == "A":
        # T0: Datos identificativos (7x4)
        t0 = tables[0]
        if f["direccion"]:
            _set_cell_text(t0.rows[1].cells[1], f["direccion"])
        if f["referencia_catastral"]:
            _set_cell_text(t0.rows[1].cells[3], f["referencia_catastral"])
        if f["escalera_piso_puerta"]:
            _set_cell_text(t0.rows[2].cells[1], f["escalera_piso_puerta"])
        if f["municipio_cp_ccaa"]:
            _set_cell_text(t0.rows[2].cells[3], f["municipio_cp_ccaa"])
        if f["anio_construccion"]:
            _set_cell_text(t0.rows[3].cells[1], f"{f['anio_construccion']} (según Catastro / Escrituras)")
        if f["superficie_util_m2"]:
            _set_cell_text(t0.rows[3].cells[3], f"{f['superficie_util_m2']} m²")
        if f["superficie_construida_m2"]:
            _set_cell_text(t0.rows[4].cells[1], f"{f['superficie_construida_m2']} m²")
        if f["altura_libre_m"]:
            _set_cell_text(t0.rows[4].cells[3], f"{f['altura_libre_m']} m")
        if f["zona_climatica"]:
            _set_cell_text(t0.rows[5].cells[1], f["zona_climatica"])
        if f["motivo_solicitud"]:
            _set_cell_text(
                t0.rows[5].cells[3],
                _checkbox_line(
                    [("Venta", ["venta", "compra"]), ("Alquiler", ["alquil", "arrend"]), ("Reforma", ["reform", "obra"])],
                    f["motivo_solicitud"],
                ),
            )
        if f["fecha_visita"]:
            _set_cell_text(t0.rows[6].cells[1], f["fecha_visita"])
        if f["tecnico_visita"]:
            _set_cell_text(t0.rows[6].cells[3], f["tecnico_visita"])

        # T1: Técnico y Cliente (5x4)
        t1 = tables[1]
        if f["tecnico_nombre"]:
            _set_cell_text(t1.rows[1].cells[1], f["tecnico_nombre"])
        if f["titular_nombre"]:
            _set_cell_text(t1.rows[1].cells[3], f["titular_nombre"])
        if f["tecnico_titulacion"]:
            _set_cell_text(t1.rows[2].cells[1], f["tecnico_titulacion"])
        if f["titular_nif"]:
            _set_cell_text(t1.rows[2].cells[3], f["titular_nif"])
        if f["tecnico_colegio_num"]:
            _set_cell_text(t1.rows[3].cells[1], f["tecnico_colegio_num"])
        if f["titular_telefono"]:
            _set_cell_text(t1.rows[3].cells[3], f["titular_telefono"])
        if f["tecnico_contacto"]:
            _set_cell_text(t1.rows[4].cells[1], f["tecnico_contacto"])
        if f["titular_email"]:
            _set_cell_text(t1.rows[4].cells[3], f["titular_email"])

        # T2: Envolvente (8x5)
        t2 = tables[2]
        if f["envolvente_fachada_orientacion"]:
            _set_cell_text(t2.rows[1].cells[1], f["envolvente_fachada_orientacion"])
        if f["envolvente_composicion"]:
            _set_cell_text(t2.rows[1].cells[3], f["envolvente_composicion"])
        if f["envolvente_u_fachada"]:
            _set_cell_text(t2.rows[1].cells[4], f["envolvente_u_fachada"])

        # T3: Huecos (6x6)
        t3 = tables[3]
        for r_idx in (1, 2, 3):
            if f["envolvente_fachada_orientacion"]:
                _set_cell_text(t3.rows[r_idx].cells[1], f["envolvente_fachada_orientacion"])
            if f["huecos_marco"]:
                _set_cell_text(t3.rows[r_idx].cells[2], f["huecos_marco"])
            if f["huecos_vidrio"]:
                _set_cell_text(t3.rows[r_idx].cells[3], f["huecos_vidrio"])
            if f["huecos_proteccion_solar"]:
                _set_cell_text(t3.rows[r_idx].cells[4], f["huecos_proteccion_solar"])
            if f["huecos_u"]:
                _set_cell_text(t3.rows[r_idx].cells[5], f["huecos_u"])

        # T4: Instalaciones (6x5)
        t4 = tables[4]
        if f["sistema_calefaccion"]:
            _set_cell_text(t4.rows[1].cells[2], f["sistema_calefaccion"])
        if f["sistema_refrigeracion"]:
            _set_cell_text(t4.rows[2].cells[2], f["sistema_refrigeracion"])
        if f["sistema_acs"]:
            _set_cell_text(t4.rows[3].cells[2], f["sistema_acs"])
        if f["energias_renovables"]:
            _set_cell_text(t4.rows[4].cells[2], f["energias_renovables"])
        if f["ventilacion"]:
            _set_cell_text(t4.rows[5].cells[2], f["ventilacion"])

        # T5: Resultados cálculo (5x4)
        t5 = tables[5]
        if f["energia_primaria"]:
            _set_cell_text(t5.rows[1].cells[1], f"{f['energia_primaria']} kWh/m²·año")
        if f["letra_ep"]:
            _set_cell_text(t5.rows[1].cells[2], f"Letra: [ {f['letra_ep']} ]")
        if f["emisiones_co2"]:
            _set_cell_text(t5.rows[2].cells[1], f"{f['emisiones_co2']} kg CO₂/m²·año")
        if f["letra_co2"]:
            _set_cell_text(t5.rows[2].cells[2], f"Letra: [ {f['letra_co2']} ]")
        if f["demanda_calefaccion"]:
            _set_cell_text(t5.rows[3].cells[1], f"{f['demanda_calefaccion']} kWh/m²·año")
        if f["demanda_refrigeracion"]:
            _set_cell_text(t5.rows[4].cells[1], f"{f['demanda_refrigeracion']} kWh/m²·año")

        # T6: Medidas de mejora
        _apply_measures_table(tables[6], expediente, caso)

        # T7: Trazabilidad documental (6x4)
        t7 = tables[7]
        ev_map = [
            (1, f["ev_catastro"]),
            (2, f["ev_placa_equipos"]),
            (3, f["ev_carpinterias"]),
            (4, f["ev_fachadas"]),
            (5, f["ev_fichero_calculo"]),
        ]
        for row_idx, val in ev_map:
            if val:
                _set_cell_text(t7.rows[row_idx].cells[1], _yes_no_box(val))

        # T8: Firmas
        _apply_signatures_table(tables[8], expediente)

    elif caso == "B":
        # T0: Datos identificativos edificio (8x4)
        t0 = tables[0]
        if f["denominacion_edificio"]:
            _set_cell_text(t0.rows[1].cells[1], f["denominacion_edificio"])
        if f["referencia_catastral"]:
            _set_cell_text(t0.rows[1].cells[3], f["referencia_catastral"])
        if f["direccion"]:
            _set_cell_text(t0.rows[2].cells[1], f["direccion"])
        if f["municipio_cp_ccaa"]:
            _set_cell_text(t0.rows[2].cells[3], f["municipio_cp_ccaa"])
        if f["anio_construccion"]:
            _set_cell_text(t0.rows[3].cells[1], f"{f['anio_construccion']} (según Catastro / Final de Obra)")
        if f["zona_climatica"]:
            _set_cell_text(t0.rows[3].cells[3], f["zona_climatica"])
        if f["numero_viviendas"]:
            _set_cell_text(t0.rows[4].cells[1], f"{f['numero_viviendas']} viviendas")
        if f["numero_locales"]:
            _set_cell_text(t0.rows[4].cells[3], f"{f['numero_locales']} locales")
        if f["numero_portales"]:
            _set_cell_text(t0.rows[5].cells[1], f"{f['numero_portales']} portales")
        if f["plantas_sobre_rasante"] or f["plantas_bajo_rasante"]:
            sr = f["plantas_sobre_rasante"] or "____"
            br = f["plantas_bajo_rasante"] or "____"
            _set_cell_text(t0.rows[5].cells[3], f"{sr} sobre r. / {br} bajo r.")
        if f["superficie_util_m2"]:
            _set_cell_text(t0.rows[6].cells[1], f"{f['superficie_util_m2']} m² (suma viviendas)")
        if f["superficie_construida_m2"]:
            _set_cell_text(t0.rows[6].cells[3], f"{f['superficie_construida_m2']} m² (según catastro)")
        if f["fecha_visita"]:
            _set_cell_text(t0.rows[7].cells[1], f["fecha_visita"])
        if f["tecnico_visita"]:
            _set_cell_text(t0.rows[7].cells[3], f["tecnico_visita"])

        # T1: Técnico y Comunidad (5x4)
        t1 = tables[1]
        if f["tecnico_nombre"]:
            _set_cell_text(t1.rows[1].cells[1], f["tecnico_nombre"])
        if f["titular_nombre"]:
            _set_cell_text(t1.rows[1].cells[3], f["titular_nombre"])
        if f["tecnico_titulacion"]:
            _set_cell_text(t1.rows[2].cells[1], f["tecnico_titulacion"])
        if f["titular_nif"]:
            _set_cell_text(t1.rows[2].cells[3], f["titular_nif"])
        if f["tecnico_colegio_num"]:
            _set_cell_text(t1.rows[3].cells[1], f["tecnico_colegio_num"])
        if f["representante_admin"]:
            _set_cell_text(t1.rows[3].cells[3], f["representante_admin"])
        if f["tecnico_contacto"]:
            _set_cell_text(t1.rows[4].cells[1], f["tecnico_contacto"])
        contact_prop = " / ".join(p for p in [f["titular_telefono"], f["titular_email"]] if p)
        if contact_prop:
            _set_cell_text(t1.rows[4].cells[3], contact_prop)

        # T3: Envolvente global (7x5)
        t3 = tables[3]
        if f["envolvente_fachada_orientacion"]:
            _set_cell_text(t3.rows[1].cells[1], f["envolvente_fachada_orientacion"])
        if f["envolvente_composicion"]:
            _set_cell_text(t3.rows[1].cells[3], f["envolvente_composicion"])
        if f["envolvente_u_fachada"]:
            _set_cell_text(t3.rows[1].cells[4], f["envolvente_u_fachada"])

        # T4: Huecos por orientación (6x6)
        t4 = tables[4]
        for r_idx in (1, 2, 3, 4):
            if f["huecos_marco"]:
                _set_cell_text(t4.rows[r_idx].cells[3], f["huecos_marco"])
            if f["huecos_vidrio"]:
                _set_cell_text(t4.rows[r_idx].cells[4], f["huecos_vidrio"])
            if f["huecos_proteccion_solar"]:
                _set_cell_text(t4.rows[r_idx].cells[5], f["huecos_proteccion_solar"])

        # T5: Instalaciones (6x5)
        t5 = tables[5]
        if f["sistema_calefaccion"]:
            _set_cell_text(t5.rows[1].cells[2], f["sistema_calefaccion"])
        if f["sistema_acs"]:
            _set_cell_text(t5.rows[2].cells[2], f["sistema_acs"])
        if f["sistema_refrigeracion"]:
            _set_cell_text(t5.rows[3].cells[2], f["sistema_refrigeracion"])
        if f["energias_renovables"]:
            _set_cell_text(t5.rows[4].cells[2], f["energias_renovables"])

        # T6: Calificación global (5x4)
        t6 = tables[6]
        if f["energia_primaria"]:
            _set_cell_text(t6.rows[1].cells[1], f"{f['energia_primaria']} kWh/m²·año")
        if f["letra_ep"]:
            _set_cell_text(t6.rows[1].cells[2], f"Letra: [ {f['letra_ep']} ]")
        if f["emisiones_co2"]:
            _set_cell_text(t6.rows[2].cells[1], f"{f['emisiones_co2']} kg CO₂/m²·año")
        if f["letra_co2"]:
            _set_cell_text(t6.rows[2].cells[2], f"Letra: [ {f['letra_co2']} ]")
        if f["demanda_calefaccion"]:
            _set_cell_text(t6.rows[3].cells[1], f"{f['demanda_calefaccion']} kWh/m²·año")
        if f["demanda_refrigeracion"]:
            _set_cell_text(t6.rows[4].cells[1], f"{f['demanda_refrigeracion']} kWh/m²·año")

        # T7: Medidas rehabilitación
        _apply_measures_table(tables[7], expediente, caso)

        # T8: Firmas
        _apply_signatures_table(tables[8], expediente)

    else:  # CASO C (Unifamiliar)
        # T0: Datos identificativos (8x4)
        t0 = tables[0]
        if f["direccion"]:
            _set_cell_text(t0.rows[1].cells[1], f["direccion"])
        if f["referencia_catastral"]:
            _set_cell_text(t0.rows[1].cells[3], f["referencia_catastral"])
        if f["tipologia_unifamiliar"]:
            _set_cell_text(
                t0.rows[2].cells[1],
                _checkbox_line(
                    [("Aislada (4 vientos)", ["aislad"]), ("Pareada", ["paread"]), ("Adosada", ["adosad"])],
                    f["tipologia_unifamiliar"],
                ),
            )
        if f["municipio_cp_ccaa"]:
            _set_cell_text(t0.rows[2].cells[3], f["municipio_cp_ccaa"])
        if f["anio_construccion"]:
            _set_cell_text(t0.rows[3].cells[1], f"{f['anio_construccion']} (según Catastro / Final Obra)")
        if f["superficie_util_m2"]:
            _set_cell_text(t0.rows[3].cells[3], f"{f['superficie_util_m2']} m²")
        if f["superficie_construida_m2"]:
            _set_cell_text(t0.rows[4].cells[1], f"{f['superficie_construida_m2']} m²")
        if f["volumen_bruto_m3"]:
            _set_cell_text(t0.rows[4].cells[3], f"{f['volumen_bruto_m3']} m³")
        if f["plantas_sobre_rasante"]:
            _set_cell_text(t0.rows[5].cells[1], f["plantas_sobre_rasante"])
        if f["plantas_bajo_rasante"]:
            _set_cell_text(t0.rows[5].cells[3], f["plantas_bajo_rasante"])
        if f["compacidad"]:
            _set_cell_text(t0.rows[6].cells[1], f"{f['compacidad']} m³/m²")
        if f["zona_climatica"]:
            _set_cell_text(t0.rows[6].cells[3], f["zona_climatica"])
        if f["fecha_visita"]:
            _set_cell_text(t0.rows[7].cells[1], f["fecha_visita"])
        if f["tecnico_visita"]:
            _set_cell_text(t0.rows[7].cells[3], f["tecnico_visita"])

        # T1: Técnico y Propietario (5x4)
        t1 = tables[1]
        if f["tecnico_nombre"]:
            _set_cell_text(t1.rows[1].cells[1], f["tecnico_nombre"])
        if f["titular_nombre"]:
            _set_cell_text(t1.rows[1].cells[3], f["titular_nombre"])
        if f["tecnico_titulacion"]:
            _set_cell_text(t1.rows[2].cells[1], f["tecnico_titulacion"])
        if f["titular_nif"]:
            _set_cell_text(t1.rows[2].cells[3], f["titular_nif"])
        if f["tecnico_colegio_num"]:
            _set_cell_text(t1.rows[3].cells[1], f["tecnico_colegio_num"])
        if f["titular_telefono"]:
            _set_cell_text(t1.rows[3].cells[3], f["titular_telefono"])
        if f["tecnico_contacto"]:
            _set_cell_text(t1.rows[4].cells[1], f["tecnico_contacto"])
        if f["titular_email"]:
            _set_cell_text(t1.rows[4].cells[3], f["titular_email"])

        # T2: Envolvente (10x6)
        t2 = tables[2]
        for r_idx in (1, 2, 3, 4):
            if f["envolvente_composicion"]:
                _set_cell_text(t2.rows[r_idx].cells[4], f["envolvente_composicion"])
            if f["envolvente_u_fachada"]:
                _set_cell_text(t2.rows[r_idx].cells[5], f["envolvente_u_fachada"])

        # T3: Huecos (7x6)
        t3 = tables[3]
        for r_idx in (1, 2, 3):
            if f["huecos_marco"]:
                _set_cell_text(t3.rows[r_idx].cells[1], f["huecos_marco"])
            if f["huecos_vidrio"]:
                _set_cell_text(t3.rows[r_idx].cells[2], f["huecos_vidrio"])
            if f["huecos_proteccion_solar"]:
                _set_cell_text(t3.rows[r_idx].cells[4], f["huecos_proteccion_solar"])
            if f["huecos_u"]:
                _set_cell_text(t3.rows[r_idx].cells[5], f["huecos_u"])

        # T4: Instalaciones (8x5)
        t4 = tables[4]
        if f["sistema_calefaccion"]:
            _set_cell_text(t4.rows[1].cells[1], f["sistema_calefaccion"])
        if f["sistema_refrigeracion"]:
            _set_cell_text(t4.rows[3].cells[1], f["sistema_refrigeracion"])
        if f["sistema_acs"]:
            _set_cell_text(t4.rows[4].cells[1], f["sistema_acs"])
        if f["energias_renovables"]:
            _set_cell_text(t4.rows[6].cells[1], f["energias_renovables"])
        if f["ventilacion"]:
            _set_cell_text(t4.rows[7].cells[1], f["ventilacion"])

        # T5: Resultados (5x4)
        t5 = tables[5]
        if f["energia_primaria"]:
            _set_cell_text(t5.rows[1].cells[1], f"{f['energia_primaria']} kWh/m²·año")
        if f["letra_ep"]:
            _set_cell_text(t5.rows[1].cells[2], f"Letra: [ {f['letra_ep']} ]")
        if f["emisiones_co2"]:
            _set_cell_text(t5.rows[2].cells[1], f"{f['emisiones_co2']} kg CO₂/m²·año")
        if f["letra_co2"]:
            _set_cell_text(t5.rows[2].cells[2], f"Letra: [ {f['letra_co2']} ]")
        if f["demanda_calefaccion"]:
            _set_cell_text(t5.rows[3].cells[1], f"{f['demanda_calefaccion']} kWh/m²·año")
        if f["demanda_refrigeracion"]:
            _set_cell_text(t5.rows[4].cells[1], f"{f['demanda_refrigeracion']} kWh/m²·año")

        # T6: Medidas de mejora
        _apply_measures_table(tables[6], expediente, caso)

        # T7: Trazabilidad documental (7x4)
        t7 = tables[7]
        ev_map = [
            (1, f["ev_catastro"]),
            (2, f["ev_placa_equipos"]),
            (4, f["ev_fachadas"]),
            (5, f["ev_carpinterias"]),
            (6, f["ev_fichero_calculo"]),
        ]
        for row_idx, val in ev_map:
            if val:
                _set_cell_text(t7.rows[row_idx].cells[1], _yes_no_box(val))

        # T8: Firmas
        _apply_signatures_table(tables[8], expediente)

    buf = io.BytesIO()
    doc.save(buf)
    docx_bytes = buf.getvalue()
    suffix = "_FIRMADO" if expediente.informe_tecnico.firma.status == "firmado_ambos" else ""
    filename = f"INF_TEC_CASO_{caso}_{expediente.id}{suffix}.docx"
    return docx_bytes, filename, caso


def sync_informe_tecnico_docx(
    expediente: Expediente,
    *,
    store: Any = None,
    user_profile: Optional[PerfilUsuario] = None,
    force_even_if_signed: bool = False,
) -> Documento:
    """Regenera y guarda el .docx codificado en el expediente vía DocumentVaultTool.

    Si el documento ya está firmado por ambas partes (`firmado_ambos`), se mantiene inmutable
    salvo que `force_even_if_signed=True` (p. ej. al estampar la firma final del cliente).
    """
    if not force_even_if_signed and expediente.informe_tecnico.firma.status == "firmado_ambos":
        for d in expediente.documentos:
            if d.id == expediente.informe_tecnico.docx_doc_id:
                return d

    if user_profile is None and store is not None and hasattr(store, "get_user_profile"):
        try:
            user_profile = store.get_user_profile()
        except Exception:
            user_profile = None

    docx_bytes, filename, caso = render_informe_tecnico_docx(expediente, user_profile=user_profile)
    vault = DocumentVaultTool(store=store)
    handle = vault.store_document(expediente.id, filename, docx_bytes)
    vm = build_informe_view_model(expediente, user_profile=user_profile)
    comp = vm["completeness"]
    now_iso = utc_now_iso()

    # Actualizar documento existente o crear uno nuevo en expediente.documentos
    existing_doc: Optional[Documento] = None
    for d in expediente.documentos:
        if d.doc_type == TipoDocumento.INFORME_TECNICO_DOCX:
            existing_doc = d
            break

    summary = (
        f"Informe Técnico CEE {CASO_METADATA[caso]['short_title']} · "
        f"{comp['filled']}/{comp['total']} campos ({comp['pct']}%) · "
        f"Firma: {expediente.informe_tecnico.firma.status}"
    )

    if existing_doc is not None:
        existing_doc.filename = filename
        existing_doc.file_path = str(handle.file_path)
        existing_doc.size_bytes = handle.size_bytes
        existing_doc.sha256 = handle.sha256
        existing_doc.uploaded_at = now_iso
        existing_doc.summary = summary
        existing_doc.validation_status = (
            EstadoValidacionDoc.VALIDO if comp["pct"] >= 60 else EstadoValidacionDoc.INCOMPLETO
        )
        doc_obj = existing_doc
    else:
        doc_obj = Documento(
            filename=filename,
            doc_type=TipoDocumento.INFORME_TECNICO_DOCX,
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            file_path=str(handle.file_path),
            size_bytes=handle.size_bytes,
            sha256=handle.sha256,
            uploaded_at=now_iso,
            validation_status=(
                EstadoValidacionDoc.VALIDO if comp["pct"] >= 60 else EstadoValidacionDoc.INCOMPLETO
            ),
            summary=summary,
        )
        expediente.documentos.append(doc_obj)

    expediente.informe_tecnico.caso = caso
    expediente.informe_tecnico.docx_doc_id = doc_obj.id
    expediente.informe_tecnico.docx_filename = filename
    expediente.informe_tecnico.docx_sha256 = handle.sha256
    expediente.informe_tecnico.last_generated_at = now_iso
    return doc_obj
