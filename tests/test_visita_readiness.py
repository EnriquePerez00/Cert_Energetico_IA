"""Tests para _visita_readiness: completitud de datos de visita conforme Art. 6.5.2 RD 390/2021."""

import pytest
from datetime import datetime
from pathlib import Path

from core.models.expediente import (
    Expediente,
    EstadoExpediente,
    FamiliaEdificacion,
    TipoDocumento,
    EstadoValidacionDoc,
    Documento,
)
from core.reports.library import _visita_readiness


def _make_base_expediente(familia: FamiliaEdificacion = FamiliaEdificacion.A_VIVIENDA_EXISTENTE) -> Expediente:
    """Crea expediente base con datos mínimos para testing."""
    return Expediente(
        id="test-visita",
        titulo=f"Test Visita {familia.value}",
        familia=familia,
        estado=EstadoExpediente.PENDIENTE_REVISION_TECNICA,
    )


def test_visita_readiness_residencial_incompleta():
    """Familia A (residencial): incompleta sin datos de envolvente."""
    exp = _make_base_expediente(FamiliaEdificacion.A_VIVIENDA_EXISTENTE)
    
    result = _visita_readiness(exp)
    
    assert result["complete"] is False
    assert "sistema_constructivo" in result["missing"]
    assert "tipo_ventanas" in result["missing"]
    assert result["photos_complete"] is False
    assert result["is_terciario"] is False


def test_visita_readiness_residencial_completa():
    """Familia A (residencial): completa con todos los datos de envolvente, instalaciones y 4 fotos."""
    exp = _make_base_expediente(FamiliaEdificacion.A_VIVIENDA_EXISTENTE)
    
    # Rellenar envolvente
    exp.inmueble.sistema_constructivo = "Ladrillo cerámico"
    exp.inmueble.tipo_ventanas = "Aluminio con rotura de puente térmico"
    exp.inmueble.tipo_vidrio = "Doble bajo emisivo"
    exp.inmueble.protecciones_solares = "Persianas con cajón"
    exp.borrador_tecnico.thermal_bridges_checklist = ["pilares_integrados", "frentes_forjado"]
    
    # Rellenar instalaciones
    exp.inmueble.sistema_acs = "Caldera mixta de gas"
    exp.inmueble.sistema_calefaccion = "Caldera de gas natural"
    
    # Rellenar geometría
    exp.inmueble.superficie_util_m2 = 90.5
    exp.inmueble.altura_libre_m = 2.6
    exp.inmueble.orientacion = "N"
    
    # Añadir las 4 fotos requeridas
    for foto_type in [
        TipoDocumento.FOTO_FACHADA_SALON,
        TipoDocumento.FOTO_VENTANA_ENVOLVENTE,
        TipoDocumento.FOTO_PLACA_CALDERA_ACS,
        TipoDocumento.FOTO_PLACA_CLIMA,
    ]:
        exp.documentos.append(
            Documento(
                filename=f"{foto_type}_test.jpg",
                doc_type=foto_type,
                mime_type="image/jpeg",
                file_path="/tmp/test.jpg",
                size_bytes=1024,
                sha256="abc123",
                validation_status=EstadoValidacionDoc.VALIDO,
                confidence=1.0,
                summary=f"Test {foto_type}",
            )
        )
    
    result = _visita_readiness(exp)
    
    assert result["complete"] is True
    assert result["missing"] == []
    assert result["photos_complete"] is True
    assert result["photos_count"] == 4
    assert result["thermal_bridges_checked"] == 2


def test_visita_readiness_residencial_sin_fotos():
    """Familia A: datos de envolvente/instalaciones OK pero falta 1 foto → incompleta."""
    exp = _make_base_expediente(FamiliaEdificacion.A_VIVIENDA_EXISTENTE)
    
    # Rellenar todos los datos
    exp.inmueble.sistema_constructivo = "Ladrillo"
    exp.inmueble.tipo_ventanas = "Aluminio con RPT"
    exp.inmueble.tipo_vidrio = "Doble"
    exp.inmueble.protecciones_solares = "Persianas"
    exp.borrador_tecnico.thermal_bridges_checklist = ["pilares"]


def test_visita_readiness_terciario_incompleta():
    """Familia D (terciario): requiere campos adicionales (refrigeración, ventilación, iluminación)."""
    exp = _make_base_expediente(FamiliaEdificacion.D_EDIFICIO_PUBLICO_250)
    
    # Rellenar envolvente/instalaciones básicas
    exp.inmueble.sistema_constructivo = "Hormigón"
    exp.inmueble.tipo_ventanas = "Aluminio"
    exp.inmueble.tipo_vidrio = "Triple"
    exp.inmueble.protecciones_solares = "Lamas"
    exp.borrador_tecnico.thermal_bridges_checklist = ["pilares"]
    exp.inmueble.sistema_acs = "Bomba de calor"
    exp.inmueble.sistema_calefaccion = "Radiadores"
    exp.inmueble.superficie_util_m2 = 500.0
    exp.inmueble.altura_libre_m = 3.0
    exp.inmueble.orientacion = "S"
    
    # Agregar 4 fotos
    for foto_type in [
        TipoDocumento.FOTO_FACHADA_SALON,
        TipoDocumento.FOTO_VENTANA_ENVOLVENTE,
        TipoDocumento.FOTO_PLACA_CALDERA_ACS,
        TipoDocumento.FOTO_PLACA_CLIMA,
    ]:
        exp.documentos.append(
            Documento(
                filename=f"{foto_type}_test.jpg",
                doc_type=foto_type,
                mime_type="image/jpeg",
                file_path="/tmp/test.jpg",
                size_bytes=1024,
                sha256="abc123",
                validation_status=EstadoValidacionDoc.VALIDO,
            )
        )
    
    result = _visita_readiness(exp)
    
    # Debe estar incompleta porque faltan campos de terciario
    assert result["complete"] is False
    assert result["is_terciario"] is True
    assert "refrigeracion" in result["missing"]
    assert "ventilacion" in result["missing"]
    assert "iluminacion_potencia" in result["missing"]
    assert "iluminacion_tipo" in result["missing"]


def test_visita_readiness_terciario_completa():
    """Familia D (terciario): completa con todos los campos de terciario."""
    exp = _make_base_expediente(FamiliaEdificacion.D_EDIFICIO_PUBLICO_250)
    
    # Envolvente
    exp.inmueble.sistema_constructivo = "Hormigón"
    exp.inmueble.tipo_ventanas = "Aluminio"
    exp.inmueble.tipo_vidrio = "Triple"
    exp.inmueble.protecciones_solares = "Lamas"
    exp.borrador_tecnico.thermal_bridges_checklist = ["pilares", "contornos_hueco"]
    
    # Instalaciones base
    exp.inmueble.sistema_acs = "Bomba de calor"
    exp.inmueble.sistema_calefaccion = "Radiadores"
    
    # Terciario adicional
    exp.inmueble.sistema_refrigeracion = "Split inverter"
    exp.inmueble.caudal_ventilacion_m3_h = 1200.0
    exp.inmueble.potencia_iluminacion_w_m2 = 8.5
    exp.inmueble.tipo_luminarias = "LED"
    
    # Geometría
    exp.inmueble.superficie_util_m2 = 500.0
    exp.inmueble.altura_libre_m = 3.0
    exp.inmueble.orientacion = "S"
    
    # 4 fotos
    for foto_type in [
        TipoDocumento.FOTO_FACHADA_SALON,
        TipoDocumento.FOTO_VENTANA_ENVOLVENTE,
        TipoDocumento.FOTO_PLACA_CALDERA_ACS,
        TipoDocumento.FOTO_PLACA_CLIMA,
    ]:
        exp.documentos.append(
            Documento(
                filename=f"{foto_type}_test.jpg",
                doc_type=foto_type,
                mime_type="image/jpeg",
                file_path="/tmp/test.jpg",
                size_bytes=1024,
                sha256="abc123",
                validation_status=EstadoValidacionDoc.VALIDO,
            )
        )
    
    result = _visita_readiness(exp)
    
    assert result["complete"] is True
    assert result["missing"] == []
    assert result["photos_complete"] is True
    assert result["is_terciario"] is True


def test_visita_readiness_thermal_bridges_obligatorio():
    """Puentes térmicos: checklist vacío → incompleta (ICAEN Criterios Art. 4)."""
    exp = _make_base_expediente(FamiliaEdificacion.A_VIVIENDA_EXISTENTE)
    
    # Rellenar todo excepto puentes térmicos
    exp.inmueble.sistema_constructivo = "Ladrillo"
    exp.inmueble.tipo_ventanas = "Aluminio"
    exp.inmueble.tipo_vidrio = "Doble"
    exp.inmueble.protecciones_solares = "Persianas"
    exp.borrador_tecnico.thermal_bridges_checklist = []  # ❌ Vacío
    exp.inmueble.sistema_acs = "Caldera"
    exp.inmueble.sistema_calefaccion = "Caldera"
    exp.inmueble.superficie_util_m2 = 90.0
    exp.inmueble.altura_libre_m = 2.6
    exp.inmueble.orientacion = "N"
    
    # 4 fotos
    for foto_type in [
        TipoDocumento.FOTO_FACHADA_SALON,
        TipoDocumento.FOTO_VENTANA_ENVOLVENTE,
        TipoDocumento.FOTO_PLACA_CALDERA_ACS,
        TipoDocumento.FOTO_PLACA_CLIMA,
    ]:
        exp.documentos.append(
            Documento(
                filename=f"{foto_type}_test.jpg",
                doc_type=foto_type,
                mime_type="image/jpeg",
                file_path="/tmp/test.jpg",
                size_bytes=1024,
                sha256="abc123",
                validation_status=EstadoValidacionDoc.VALIDO,
            )
        )
    
    result = _visita_readiness(exp)
    
    assert result["complete"] is False
    assert "thermal_bridges" in result["missing"]
    assert result["thermal_bridges_checked"] == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

    exp.inmueble.sistema_acs = "Caldera"
    exp.inmueble.sistema_calefaccion = "Caldera"
    exp.inmueble.superficie_util_m2 = 90.0
    exp.inmueble.altura_libre_m = 2.6
    exp.inmueble.orientacion = "N"
    
    # Solo 3 de 4 fotos
    for foto_type in [
        TipoDocumento.FOTO_FACHADA_SALON,
        TipoDocumento.FOTO_VENTANA_ENVOLVENTE,
        TipoDocumento.FOTO_PLACA_CALDERA_ACS,
    ]:
        exp.documentos.append(
            Documento(
                filename=f"{foto_type}_test.jpg",
                doc_type=foto_type,
                mime_type="image/jpeg",
                file_path="/tmp/test.jpg",
                size_bytes=1024,
                sha256="abc123",
                validation_status=EstadoValidacionDoc.VALIDO,
                confidence=1.0,
                summary=f"Test {foto_type}",
            )
        )
    
    result = _visita_readiness(exp)
    
    assert result["complete"] is False
    assert result["photos_complete"] is False
    assert result["photos_count"] == 3
    assert TipoDocumento.FOTO_PLACA_CLIMA not in result["photos"]
