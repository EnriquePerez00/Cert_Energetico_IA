"""Test del Paso 1: Bus canónico generalista para propagación de datos.

Verifica que:
1. canonical_registry carga campos desde library.yaml
2. set_by_path escribe en cualquier ruta (inmueble.*, borrador_tecnico.*, paquete_registro.*)
3. Los datos se persisten con provenance en los 4 registros canónicos
4. La precedencia de fuentes se respeta
"""

import pytest
from datetime import date

from core.domain.canonical_fields import canonical_registry
from core.models.expediente import Expediente, EstadoCampo
from core.reports.library import set_by_path


def test_canonical_registry_loads_fields():
    """Test que canonical_registry carga campos desde library.yaml."""
    fields = canonical_registry.list_all_fields()
    assert len(fields) > 0, "Registry debe tener al menos 1 campo"
    
    # Verificar que tenemos campos de diferentes áreas
    source_paths = {f.source_path for f in fields}
    assert any('inmueble.' in sp for sp in source_paths), "Debe haber campos de inmueble"
    assert any('borrador_tecnico.' in sp for sp in source_paths), "Debe haber campos de borrador_tecnico"
    assert any('paquete_registro.' in sp for sp in source_paths), "Debe haber campos de paquete_registro"


def test_canonical_field_mapping():
    """Test que los campos se mapean correctamente."""
    # El campo 'tecnico_nombre' debe mapear a 'borrador_tecnico.technician_name'
    campo = canonical_registry.get_field('tecnico_nombre')
    assert campo is not None, "Campo 'tecnico_nombre' debe existir"
    assert campo.source_path == 'borrador_tecnico.technician_name'


def test_set_by_path_writes_to_borrador_tecnico():
    """Test que set_by_path escribe en borrador_tecnico."""
    exp = Expediente(titulo="Test")
    
    hoy = date.today().isoformat()
    success, conflict = set_by_path(
        exp,
        "borrador_tecnico.inspection_date",
        hoy,
        source="chat",
        confidence=0.9
    )
    
    assert success, f"set_by_path debe tener éxito, conflict={conflict}"
    assert exp.borrador_tecnico.inspection_date == hoy


def test_set_by_path_writes_to_inmueble():
    """Test que set_by_path escribe en inmueble también."""
    exp = Expediente(titulo="Test")
    
    success, conflict = set_by_path(
        exp,
        "inmueble.altura_libre_m",
        2.75,
        source="chat",
        confidence=0.95
    )
    
    assert success
    assert exp.inmueble.altura_libre_m == 2.75


def test_set_by_path_respects_precedence():
    """Test que set_by_path respeta la precedencia de fuentes."""
    exp = Expediente(titulo="Test")
    
    # Primero, escribir desde fuente de baja precedencia (inferencia)
    success1, _ = set_by_path(
        exp,
        "inmueble.altura_libre_m",
        2.5,
        source="inferred:google_maps",
        confidence=0.6,
        validated=False  # NO validada
    )
    assert success1
    assert exp.inmueble.altura_libre_m == 2.5
    
    # Luego, escribir desde fuente de MAYOR precedencia (chat)
    # (inferred=40 < chat=75, así que chat debería ganar)
    success2, conflict = set_by_path(
        exp,
        "inmueble.altura_libre_m",
        3.0,
        source="chat",
        confidence=0.8
    )
    # Chat tiene mayor precedencia, así que debe ganar
    assert success2, f"Chat debe superar inferencia en precedencia. Conflict: {conflict}"
    assert exp.inmueble.altura_libre_m == 3.0
    
    # Ahora validar desde técnico (máxima precedencia)
    success3, _ = set_by_path(
        exp,
        "inmueble.altura_libre_m",
        3.5,
        source="hitl",
        confidence=1.0,
        validated=True
    )
    assert success3
    assert exp.inmueble.altura_libre_m == 3.5
    
    # Intentar sobrescribir desde chat (que tiene menor precedencia ahora porque fue validado)
    success4, conflict = set_by_path(
        exp,
        "inmueble.altura_libre_m",
        2.0,  # Intentamos cambiar
        source="chat",
        confidence=0.9
    )
    # Debe FALLAR porque el valor anterior fue validado por técnico
    assert not success4, "No debe permitir sobrescribir dato validado por técnico sin force_override"
    assert exp.inmueble.altura_libre_m == 3.5  # Debe quedar el valor validado


def test_provenance_recorded_in_borrador_tecnico():
    """Test que la provenance se registra correctamente en borrador_tecnico."""
    exp = Expediente(titulo="Test")
    
    hoy = date.today().isoformat()
    set_by_path(
        exp,
        "borrador_tecnico.inspection_date",
        hoy,
        source="hitl",
        confidence=1.0,
        validated=True
    )
    
    prov = exp.borrador_tecnico.campos_provenance.get('inspection_date')
    assert prov is not None, "Provenance debe estar registrado"
    assert prov.value == hoy
    assert prov.source == "hitl"
    assert prov.confidence == 1.0
    assert prov.validated is True
    assert prov.status == EstadoCampo.VALIDADO


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
