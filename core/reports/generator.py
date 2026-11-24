"""Motor de renderizado de informes CEE (Expediente ICAEN + Informe Cliente Final + ZIP)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from core.models.expediente import Expediente, utc_now_iso

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)

ENERGY_SCALE = [
    {"letter": "A", "color": "#009a44", "label": "Muy eficiente", "width_pct": 38},
    {"letter": "B", "color": "#50b848", "label": "Eficiente", "width_pct": 47},
    {"letter": "C", "color": "#b2d235", "label": "Moderadamente eficiente", "width_pct": 56},
    {"letter": "D", "color": "#fff200", "label": "Normal", "width_pct": 65},
    {"letter": "E", "color": "#fdb913", "label": "Mejorable", "width_pct": 74},
    {"letter": "F", "color": "#f37021", "label": "Poco eficiente", "width_pct": 83},
    {"letter": "G", "color": "#ed1c24", "label": "Muy poco eficiente", "width_pct": 92},
]


def _common_context(expediente: Expediente) -> dict[str, Any]:
    rating = (expediente.borrador_tecnico.estimated_rating or "E").strip().upper()
    return {
        "expediente": expediente,
        "inmueble": expediente.inmueble,
        "draft": expediente.borrador_tecnico,
        "pkg": expediente.paquete_registro,
        "rating": rating,
        "vigencia_anos": expediente.vigencia_max_anos,
        "energy_scale": ENERGY_SCALE,
        "generated_at": utc_now_iso(),
    }


def render_icaen_dossier_html(expediente: Expediente) -> str:
    """Renderiza el Dossier de Presentación Administrativa (ICAEN / Tràmits gencat)."""
    tmpl = _jinja_env.get_template("dossier_icaen.html")
    return tmpl.render(_common_context(expediente))


def render_client_report_html(expediente: Expediente) -> str:
    """Renderiza el Informe de Entrega para el Cliente Final (Propietario / Inquilino)."""
    tmpl = _jinja_env.get_template("informe_cliente.html")
    return tmpl.render(_common_context(expediente))


def render_pdf_or_html(html: str, prefer_pdf: bool = True) -> tuple[bytes, str, str]:
    """Convierte HTML a PDF con WeasyPrint si está disponible; si no, devuelve HTML imprimible."""
    if prefer_pdf:
        try:
            from weasyprint import HTML  # type: ignore

            pdf_bytes = HTML(string=html).write_pdf()
            return pdf_bytes, "application/pdf", ".pdf"
        except Exception:
            pass
    return html.encode("utf-8"), "text/html; charset=utf-8", ".html"


def build_icaen_manifest(expediente: Expediente) -> dict[str, Any]:
    """Construye el manifiesto JSON auditable del expediente listo para registro."""
    sig = expediente.paquete_registro.signature_evidence
    return {
        "schema_version": expediente.schema_version,
        "generated_at": utc_now_iso(),
        "expediente_id": expediente.id,
        "titulo": expediente.titulo,
        "jurisdiccion": {
            "ccaa": expediente.inmueble.ccaa,
            "organismo_registro": expediente.paquete_registro.portal_name,
            "municipio": expediente.inmueble.municipio,
            "codigo_postal": expediente.inmueble.codigo_postal,
        },
        "clasificacion": {
            "familia": expediente.familia.value,
            "familia_label": expediente.familia_label,
            "motivo": expediente.inmueble.motivo_solicitud or expediente.disparador,
            "vigencia_max_anos": expediente.vigencia_max_anos,
        },
        "estado_actual": expediente.estado.value,
        "progreso_pct": expediente.progreso_pct,
        "inmueble": {
            "direccion": expediente.inmueble.direccion,
            "escalera_piso_puerta": expediente.inmueble.escalera_piso_puerta,
            "referencia_catastral": expediente.inmueble.referencia_catastral,
            "anio_construccion": expediente.inmueble.anio_construccion,
            "superficie_util_m2": expediente.inmueble.superficie_util_m2,
            "titular": {
                "nombre": expediente.inmueble.titular_nombre,
                "nif": expediente.inmueble.titular_nif,
                "tramita_tercero": expediente.inmueble.tramita_tercero,
                "representante": expediente.inmueble.representante_autorizado,
            },
        },
        "calificacion": {
            "letra": expediente.borrador_tecnico.estimated_rating,
            "energia_primaria_kwh_m2": expediente.borrador_tecnico.primary_energy_kwh_m2,
            "emisiones_co2_kg_m2": expediente.borrador_tecnico.co2_kg_m2,
            "software": expediente.borrador_tecnico.software_target,
            "zona_climatica": expediente.borrador_tecnico.climate_zone,
        },
        "firma_electronica": sig.model_dump() if sig else None,
        "registro": {
            "ready_to_file": expediente.paquete_registro.ready_to_file,
            "fee_amount_eur": expediente.paquete_registro.fee_amount_eur,
            "fee_status": expediente.paquete_registro.fee_status,
            "submission_reference": expediente.paquete_registro.submission_reference,
            "label_code": expediente.paquete_registro.label_code,
            "blocking_reasons": expediente.paquete_registro.blocking_reasons,
        },
        "documentos": [
            {
                "id": d.id,
                "filename": d.filename,
                "doc_type": d.doc_type.value,
                "validation_status": d.validation_status.value,
                "size_bytes": d.size_bytes,
                "sha256": d.sha256,
            }
            for d in expediente.documentos
        ],
    }


def build_icaen_zip_package(expediente: Expediente) -> bytes:
    """Genera un paquete ZIP listo para revisión técnica, archivo y presentación ante ICAEN."""
    buf = io.BytesIO()
    dossier_html = render_icaen_dossier_html(expediente)
    client_html = render_client_report_html(expediente)

    dossier_bytes, _, dossier_ext = render_pdf_or_html(dossier_html, prefer_pdf=True)
    client_bytes, _, client_ext = render_pdf_or_html(client_html, prefer_pdf=True)
    manifest_bytes = json.dumps(
        build_icaen_manifest(expediente), indent=2, ensure_ascii=False
    ).encode("utf-8")

    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"01_dossier_presentacion_ICAEN_{expediente.id}{dossier_ext}", dossier_bytes)
        zf.writestr(f"02_informe_cliente_final_{expediente.id}{client_ext}", client_bytes)
        zf.writestr("03_manifest_expediente.json", manifest_bytes)
        for doc in expediente.documentos:
            if doc.file_path:
                p = Path(doc.file_path)
                if p.exists() and p.is_file():
                    zf.write(p, arcname=f"adjuntos/{doc.doc_type.value}_{doc.filename}")

    return buf.getvalue()
