"""Generador de informes y biblioteca declarativa de templates por tipo de actuación."""

from __future__ import annotations

from core.reports.generator import (
    build_icaen_zip_package,
    markdown_to_html_document,
    render_acta_visita_markdown,
    render_client_report_html,
    render_icaen_dossier_html,
    render_pdf_or_html,
    render_template_by_id,
    render_template_output,
)
from core.reports.library import (
    ActuacionCatalogEntry,
    TemplateDefinition,
    TemplateFieldMapping,
    TemplateLibrary,
    TemplateReadiness,
    build_document_tree,
    default_template_library,
)

__all__ = [
    "ActuacionCatalogEntry",
    "TemplateDefinition",
    "TemplateFieldMapping",
    "TemplateLibrary",
    "TemplateReadiness",
    "build_document_tree",
    "default_template_library",
    "render_icaen_dossier_html",
    "render_client_report_html",
    "render_acta_visita_markdown",
    "markdown_to_html_document",
    "render_template_by_id",
    "render_template_output",
    "render_pdf_or_html",
    "build_icaen_zip_package",
]
