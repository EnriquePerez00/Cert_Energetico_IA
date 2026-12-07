"""Test E2E: renderizado de acta en modo blanco vs. pre-rellenado (Fase C)."""

import pytest
from pathlib import Path

from core.models.expediente import (
    Expediente,
    EstadoExpediente,
    FamiliaEdificacion,
)
from core.reports.generator import render_template_output


def test_acta_visita_modo_blanco():
    """Acta de visita en modo blanco: casillas vacías para rellenar."""
    exp = Expediente(
        id="test-blanco",
        titulo="Test Acta Blanco",
        familia=FamiliaEdificacion.A_VIVIENDA_EXISTENTE,
        estado=EstadoExpediente.PENDIENTE_REVISION_TECNICA,
    )
    
    # Rellenar algunos datos (aunque en modo blanco se ignorarán algunos)
    exp.inmueble.direccion = "Calle Principal 123"
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.referencia_catastral = "1234567890123456789A"
    exp.inmueble.titular_nombre = "Juan García Pérez"
    exp.inmueble.titular_nif = "12345678A"
    
    exp.borrador_tecnico.technician_name = "Arq. Marc Soler"
    exp.borrador_tecnico.technician_nif = "87654321B"
    exp.borrador_tecnico.technician_collegiate_no = "COAC-45821"
    exp.borrador_tecnico.inspection_date = "2026-11-24"
    exp.borrador_tecnico.inspection_time = "10:30"
    
    # Renderizar en modo blanco
    content, media_type, ext, tpl_def = render_template_output(
        exp, "TPL_ACTA_VISITA", output_format="md", blank=True
    )
    
    md_text = content.decode("utf-8")
    
    # Verificaciones: acta debe tener casillas vacías (guiones)
    assert "___________________________________________________________________" in md_text
    assert "____________________________" in md_text
    assert "________/________/________" in md_text
    assert "__________ horas" in md_text
    
    # Verificaciones: NO debe tener datos específicos
    assert "Juan García Pérez" not in md_text  # Nombre del titular no debe aparecer
    assert "12345678A" not in md_text  # NIF del titular no debe aparecer
    assert "10:30 horas" not in md_text  # Hora específica no debe aparecer


def test_acta_visita_modo_pre_rellenado():
    """Acta de visita pre-rellenada: datos completados."""
    exp = Expediente(
        id="test-pre-rellenada",
        titulo="Test Acta Pre-rellenada",
        familia=FamiliaEdificacion.A_VIVIENDA_EXISTENTE,
        estado=EstadoExpediente.PENDIENTE_REVISION_TECNICA,
    )
    
    # Rellenar todos los datos
    exp.inmueble.direccion = "Calle Principal 123"
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.referencia_catastral = "1234567890123456789A"
    exp.inmueble.titular_nombre = "Juan García Pérez"
    exp.inmueble.titular_nif = "12345678A"
    exp.inmueble.sistema_acs = "Caldera mixta"
    exp.inmueble.sistema_calefaccion = "Radiadores"
    
    exp.borrador_tecnico.technician_name = "Arq. Marc Soler"
    exp.borrador_tecnico.technician_nif = "87654321B"
    exp.borrador_tecnico.technician_qualification = "Arquitecto Técnico"
    exp.borrador_tecnico.technician_collegiate_no = "COAC-45821"
    exp.borrador_tecnico.technician_college = "COAC"
    exp.borrador_tecnico.inspection_date = "2026-11-24"
    exp.borrador_tecnico.inspection_time = "10:30"
    
    # Renderizar en modo pre-rellenado
    content, media_type, ext, tpl_def = render_template_output(
        exp, "TPL_ACTA_VISITA", output_format="md", blank=False
    )
    
    md_text = content.decode("utf-8")
    
    # Verificaciones: debe contener datos específicos
    assert "Juan García Pérez" in md_text
    assert "12345678A" in md_text or "NIF" in md_text
    assert "Arq. Marc Soler" in md_text
    assert "2026-11-24" in md_text
    assert "10:30" in md_text
    assert "Barcelona" in md_text
    
    # Verificaciones: NO debe tener casillas vacías (guiones excesivos)
    assert "___________________________________________________________________" not in md_text


def test_acta_visita_pdf_blanco(tmp_path):
    """Acta en PDF blanco: conversión correcta."""
    exp = Expediente(
        id="test-pdf-blanco",
        titulo="Test Acta PDF Blanco",
        familia=FamiliaEdificacion.A_VIVIENDA_EXISTENTE,
        estado=EstadoExpediente.PENDIENTE_REVISION_TECNICA,
    )
    
    exp.inmueble.direccion = "Calle Principal 123"
    exp.inmueble.municipio = "Barcelona"
    
    exp.borrador_tecnico.inspection_date = "2026-11-24"
    
    # Renderizar como PDF en modo blanco
    content, media_type, ext, tpl_def = render_template_output(
        exp, "TPL_ACTA_VISITA", output_format="pdf", blank=True
    )
    
    # Debe ser PDF o HTML
    assert media_type in ("application/pdf", "text/html; charset=utf-8")
    assert ext in (".pdf", ".html")
    
    # Debe haber contenido
    assert len(content) > 100


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
