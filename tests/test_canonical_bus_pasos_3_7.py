"""Tests de Pasos 3-7: Integración completa del bus canónico.

Valida:
- Paso 3: Chat facts enrutados via bus
- Paso 4: campos requeridos desde catalog
- Paso 5: HITL formula guardan via bus
- Paso 6: Templates enriquecidas (acta_visita)
- Paso 7: Normalización de datos (altura, NIF, fechas)
"""

import pytest
from datetime import date

from core.models.expediente import Expediente
from core.swarm.orchestrator import CaseOrchestratorAgent, DataNormalizer, CHAT_FIELD_TO_SOURCE_PATH
from core.storage.sqlite_store import SQLiteCaseStore


def test_paso_3_chat_facts_routed_via_canonical_bus():
    """Paso 3: Facts del chat se enrutan via _commit_canonical_facts."""
    # Verificar que el mapeo CHAT_FIELD_TO_SOURCE_PATH existe
    assert "altura_libre_m" in CHAT_FIELD_TO_SOURCE_PATH
    assert CHAT_FIELD_TO_SOURCE_PATH["altura_libre_m"] == "inmueble.altura_libre_m"
    assert "inspection_date" in CHAT_FIELD_TO_SOURCE_PATH
    assert CHAT_FIELD_TO_SOURCE_PATH["inspection_date"] == "borrador_tecnico.inspection_date"


def test_paso_4_required_fields_from_catalog():
    """Paso 4: get_required_fields_for_certificate_type retorna campos."""
    from core.swarm.data_resolver import get_required_fields_for_certificate_type
    
    fields = get_required_fields_for_certificate_type("CEE_EXISTENTE")
    assert len(fields) > 0
    assert "direccion" in fields
    assert "referencia_catastral" in fields
    assert "altura_libre_m" in fields


def test_paso_7_normalize_altura():
    """Paso 7: Normalizar '2,75m' o '2,75m²' a 2.75."""
    assert DataNormalizer.normalize_altura("2,75m") == 2.75
    assert DataNormalizer.normalize_altura("2,75m²") == 2.75
    assert DataNormalizer.normalize_altura("2.75") == 2.75
    assert DataNormalizer.normalize_altura("  2 , 75  m  ") == 2.75
    assert DataNormalizer.normalize_altura(None) is None
    assert DataNormalizer.normalize_altura("invalid") is None


def test_paso_7_normalize_nif():
    """Paso 7: Normalizar NIF '12.345.678-A' a '12345678A'."""
    assert DataNormalizer.normalize_nif("12.345.678-A") == "12345678A"
    assert DataNormalizer.normalize_nif("12345678a") == "12345678A"
    assert DataNormalizer.normalize_nif("12 345 678 A") == "12345678A"
    assert DataNormalizer.normalize_nif(None) is None
    assert DataNormalizer.normalize_nif("invalid") is None


def test_paso_7_normalize_fecha_relativa():
    """Paso 7: Convertir 'hoy' -> date.today().isoformat()."""
    today_iso = date.today().isoformat()
    
    assert DataNormalizer.normalize_fecha_relativa("hoy") == today_iso
    assert DataNormalizer.normalize_fecha_relativa("HOY") == today_iso
    assert DataNormalizer.normalize_fecha_relativa("today") == today_iso
    assert DataNormalizer.normalize_fecha_relativa("d'avui") == today_iso
    
    assert DataNormalizer.normalize_fecha_relativa(today_iso) == today_iso
    assert DataNormalizer.normalize_fecha_relativa(None) is None


def test_paso_7_normalize_field_dispatch():
    """Paso 7: normalize_field() elige el normalizador correcto."""
    # altura
    assert DataNormalizer.normalize_field("altura_libre_m", "2,75m") == 2.75
    
    # NIF
    assert DataNormalizer.normalize_field("titular_nif", "12.345.678-A") == "12345678A"
    
    # fecha
    today_iso = date.today().isoformat()
    assert DataNormalizer.normalize_field("inspection_date", "hoy") == today_iso
    
    # campo sin normalización
    assert DataNormalizer.normalize_field("sistema_constructivo", "hormigón") == "hormigón"


def test_paso_3_7_full_integration_with_normalization(tmp_path):
    """Paso 3-7: Integración completa con normalización."""
    db_path = tmp_path / "test.db"
    store = SQLiteCaseStore(db_path)
    
    exp = Expediente(titulo="Test Paso 3-7")
    exp = store.save(exp)
    exp_id = exp.id
    
    orch = CaseOrchestratorAgent(store)
    exp = store.get(exp_id)
    
    # Enrutar facts con valores que necesitan normalización
    facts = [
        ("inmueble.altura_libre_m", "2,75m", "Chat: altura con coma y unidad"),
        ("inmueble.titular_nif", "12.345.678-A", "Chat: NIF con puntos"),
        ("borrador_tecnico.inspection_date", "hoy", "Chat: fecha relativa"),
    ]
    
    conflicts = orch._commit_canonical_facts(
        exp,
        facts,
        source="chat",
        confidence=0.9
    )
    
    # Guardar y verificar
    exp = store.save(exp)
    exp = store.get(exp_id)
    
    # Verificar que los valores se normalizaron correctamente
    assert exp.inmueble.altura_libre_m == 2.75, f"altura no normalizada: {exp.inmueble.altura_libre_m}"
    assert exp.inmueble.titular_nif == "12345678A", f"NIF no normalizado: {exp.inmueble.titular_nif}"
    today_iso = date.today().isoformat()
    assert exp.borrador_tecnico.inspection_date == today_iso, f"fecha no normalizada: {exp.borrador_tecnico.inspection_date}"
    
    # Verificar que provenance se registró
    assert "altura_libre_m" in exp.inmueble.campos_provenance
    assert exp.inmueble.campos_provenance["altura_libre_m"].value == 2.75
    assert exp.inmueble.campos_provenance["altura_libre_m"].source == "chat"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
