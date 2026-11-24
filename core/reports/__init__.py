"""Generador de informes (Dossier ICAEN + Entrega Cliente Final) y paquete ZIP."""

from __future__ import annotations

from core.reports.generator import (
    build_icaen_zip_package,
    render_client_report_html,
    render_icaen_dossier_html,
    render_pdf_or_html,
)

__all__ = [
    "render_icaen_dossier_html",
    "render_client_report_html",
    "render_pdf_or_html",
    "build_icaen_zip_package",
]
