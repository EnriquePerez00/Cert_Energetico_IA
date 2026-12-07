"""Motor de renderizado de informes CEE (Expediente ICAEN + Informe Cliente Final + ZIP)."""

from __future__ import annotations

import html as html_lib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from core.models.expediente import Expediente, utc_now_iso
from core.reports.library import TemplateDefinition, default_template_library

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
    html, _ = render_template_by_id(expediente, "TPL_DOSSIER_ICAEN")
    return html


def render_client_report_html(expediente: Expediente) -> str:
    """Renderiza el Informe de Entrega para el Cliente Final (Propietario / Inquilino)."""
    html, _ = render_template_by_id(expediente, "TPL_INFORME_CLIENTE")
    return html


def render_acta_visita_markdown(expediente: Expediente) -> str:
    """Renderiza el Acta Formal de Visita Previa Presencial en formato Markdown."""
    md_text, _ = render_template_by_id(expediente, "TPL_ACTA_VISITA")
    return md_text


def _inline_md(text: str) -> str:
    """Convierte formato inline Markdown (**negrita**, *cursiva*, `código`) conservando <br>."""
    # Proteger saltos <br> explícitos y &nbsp; antes de escapar HTML
    placeholder_br = "§§BR§§"
    placeholder_nbsp = "§§NBSP§§"
    text = text.replace("<br>", placeholder_br).replace("<br/>", placeholder_br)
    text = text.replace("&nbsp;", placeholder_nbsp)
    escaped = html_lib.escape(text)
    escaped = re.sub(r"`([^`]+)`", r'<code class="mono">\1</code>', escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    escaped = escaped.replace(placeholder_br, "<br/>").replace(placeholder_nbsp, "&nbsp;")
    return escaped


def markdown_to_html_document(md_text: str, title: str = "Documento CEE") -> str:
    """Convierte un documento Markdown en HTML A4 imprimible listo para conversión a PDF."""
    lines = md_text.splitlines()
    body_parts: list[str] = []
    in_ul = False
    i = 0

    def _close_ul() -> None:
        nonlocal in_ul
        if in_ul:
            body_parts.append("</ul>")
            in_ul = False

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            _close_ul()
            i += 1
            continue

        if stripped == "---":
            _close_ul()
            body_parts.append("<hr/>")
            i += 1
            continue

        if stripped.startswith("### "):
            _close_ul()
            body_parts.append(f"<h3>{_inline_md(stripped[4:])}</h3>")
            i += 1
            continue

        if stripped.startswith("## "):
            _close_ul()
            body_parts.append(f"<h2>{_inline_md(stripped[3:])}</h2>")
            i += 1
            continue

        if stripped.startswith("# "):
            _close_ul()
            body_parts.append(f"<h1>{_inline_md(stripped[2:])}</h1>")
            i += 1
            continue

        if stripped.startswith("- "):
            if not in_ul:
                body_parts.append("<ul>")
                in_ul = True
            body_parts.append(f"<li>{_inline_md(stripped[2:])}</li>")
            i += 1
            continue

        # Tablas Markdown (usadas para el bloque de firmas)
        if stripped.startswith("|") and i + 1 < len(lines) and lines[i + 1].strip().startswith("|"):
            _close_ul()
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2  # Saltar fila separadora | :---: | :---: |
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(row_cells)
                i += 1
            table_html = ['<table class="md-table"><thead><tr>']
            for cell in header_cells:
                table_html.append(f"<th>{_inline_md(cell)}</th>")
            table_html.append("</tr></thead><tbody>")
            for row in rows:
                table_html.append("<tr>")
                for cell in row:
                    table_html.append(f"<td>{_inline_md(cell)}</td>")
                table_html.append("</tr>")
            table_html.append("</tbody></table>")
            body_parts.append("".join(table_html))
            continue

        _close_ul()
        body_parts.append(f"<p>{_inline_md(stripped)}</p>")
        i += 1

    _close_ul()
    body_html = "\n    ".join(body_parts)
    safe_title = html_lib.escape(title)
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <title>{safe_title}</title>
  <style>
    @page {{ size: A4; margin: 20mm 18mm; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; font-size: 13px; line-height: 1.6; margin: 0; padding: 24px; background: #fff; }}
    .container {{ max-width: 760px; margin: 0 auto; }}
    h1 {{ font-size: 18px; color: #064e3b; border-bottom: 2px solid #047857; padding-bottom: 8px; margin-bottom: 10px; }}
    h2 {{ font-size: 14px; color: #0f172a; margin-top: 18px; margin-bottom: 8px; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; }}
    h3 {{ font-size: 13px; color: #1e293b; margin-top: 14px; }}
    p {{ margin: 8px 0; }}
    ul {{ margin: 8px 0 12px 20px; padding: 0; }}
    li {{ margin: 4px 0; }}
    hr {{ border: 0; border-top: 1px solid #cbd5e1; margin: 16px 0; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; background: #f1f5f9; padding: 1px 4px; border-radius: 3px; }}
    .md-table {{ width: 100%; border-collapse: collapse; margin-top: 24px; }}
    .md-table th, .md-table td {{ border: 1px solid #cbd5e1; padding: 10px 12px; text-align: center; vertical-align: bottom; width: 50%; }}
    .md-table th {{ background: #f8fafc; font-size: 12px; color: #334155; }}
    @media print {{ body {{ padding: 0; }} }}
  </style>
</head>
<body>
  <div class="container">
    {body_html}
  </div>
</body>
</html>"""


def render_template_output(
    expediente: Expediente, template_id: str, output_format: str = "html", blank: bool = False
) -> tuple[bytes, str, str, TemplateDefinition]:
    """Renderiza un template en el formato solicitado ('md', 'html' o 'pdf').
    
    Para template 'TPL_ACTA_VISITA', parámetro blank=True genera acta con casillas vacías para rellenar a mano.
    """
    rendered, tpl_def = render_template_by_id(expediente, template_id, blank=blank)
    fmt = output_format.lower().strip()
    is_md_tpl = tpl_def.template_file.endswith(".md")

    if is_md_tpl and fmt in ("md", "markdown"):
        return rendered.encode("utf-8"), "text/markdown; charset=utf-8", ".md", tpl_def

    html_doc = (
        markdown_to_html_document(rendered, title=f"{tpl_def.nombre} — {expediente.id}")
        if is_md_tpl
        else rendered
    )
    out_bytes, media_type, ext = render_pdf_or_html(html_doc, prefer_pdf=(fmt == "pdf"))
    return out_bytes, media_type, ext, tpl_def


def render_template_by_id(
    expediente: Expediente, template_id: str, blank: bool = False
) -> tuple[str, TemplateDefinition]:
    """Renderiza cualquier template registrado en la biblioteca por su ID.
    
    Para 'TPL_ACTA_VISITA', blank=True genera acta vacía para rellenar manualmente.
    """
    tpl_def = default_template_library.get_template(template_id)
    if tpl_def is None:
        raise KeyError(f"Template no registrado en biblioteca: {template_id}")
    tmpl = _jinja_env.get_template(tpl_def.template_file)
    readiness = default_template_library.evaluate_template_for_case(expediente, template_id)
    ctx = _common_context(expediente)
    ctx["template_def"] = tpl_def
    ctx["template_readiness"] = readiness
    ctx["blank_mode"] = blank  # ✅ Pasar parámetro blank a la template
    return tmpl.render(ctx), tpl_def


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
            "acta_visita_firmada": expediente.paquete_registro.acta_visita_firmada,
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
        "biblioteca_templates": [
            {
                "template_id": r.template_id,
                "nombre": r.nombre,
                "template_file": r.template_file,
                "audiencia": r.audiencia,
                "firma_requerida": r.firma_requerida,
                "applies": r.applies,
                "ready_to_render": r.ready_to_render,
                "readiness_pct": r.readiness_pct,
                "missing_required_fields": [m["key"] for m in r.missing_required_fields],
            }
            for r in default_template_library.evaluate_for_case(expediente)
        ],
    }


def build_icaen_zip_package(expediente: Expediente) -> bytes:
    """Genera un paquete ZIP con todos los templates aplicables de la biblioteca, manifiesto y adjuntos."""
    buf = io.BytesIO()
    manifest_bytes = json.dumps(
        build_icaen_manifest(expediente), indent=2, ensure_ascii=False
    ).encode("utf-8")

    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for readiness in default_template_library.evaluate_for_case(expediente):
            if not readiness.applies:
                continue
            tpl_def = default_template_library.get_template(readiness.template_id)
            if not tpl_def or not tpl_def.incluir_en_zip:
                continue
            rendered, _ = render_template_by_id(expediente, tpl_def.id)
            base_name = tpl_def.output_filename_pattern.format(expediente_id=expediente.id)
            if tpl_def.template_file.endswith(".md"):
                zf.writestr(f"{base_name}.md", rendered.encode("utf-8"))
                html_doc = markdown_to_html_document(
                    rendered, title=f"{tpl_def.nombre} — {expediente.id}"
                )
                out_bytes, _, ext = render_pdf_or_html(html_doc, prefer_pdf=True)
                zf.writestr(f"{base_name}{ext}", out_bytes)
            else:
                out_bytes, _, ext = render_pdf_or_html(rendered, prefer_pdf=True)
                zf.writestr(f"{base_name}{ext}", out_bytes)

        zf.writestr("03_manifest_expediente.json", manifest_bytes)
        for doc in expediente.documentos:
            if doc.file_path:
                p = Path(doc.file_path)
                if p.exists() and p.is_file():
                    zf.write(p, arcname=f"adjuntos/{doc.doc_type.value}_{doc.filename}")

    return buf.getvalue()
