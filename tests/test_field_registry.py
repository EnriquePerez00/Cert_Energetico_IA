"""Test de paridad: valida que todos los campos usados en informe/chat estén en el registry."""

import sys
from pathlib import Path

# Agregar core al path
sys.path.insert(0, str(Path(__file__).parent.parent))

from core.domain.field_registry_loader import FieldRegistry


def test_registry_loads():
    """Test: registry carga correctamente."""
    registry = FieldRegistry()
    assert registry.version == "1.0.0"
    assert len(registry.fields) > 15
    assert len(registry.parsers) > 10
    print(f"✓ Registry cargado: {len(registry.fields)} campos, {len(registry.parsers)} parsers")


def test_all_fields_have_required_attrs():
    """Test: cada campo tiene source_path, label, phase, appears_in."""
    registry = FieldRegistry()
    for field in registry.fields:
        key = field.get("key")
        assert key, "Campo sin key"
        assert field.get("source_path"), f"{key}: falta source_path"
        assert field.get("label"), f"{key}: falta label"
        assert field.get("phase") in ["intake", "visita", "cierre"], f"{key}: phase inválida"
        assert isinstance(field.get("appears_in", []), list), f"{key}: appears_in debe ser lista"
    print(f"✓ Todos los {len(registry.fields)} campos tienen atributos requeridos")


def test_critical_fields_present():
    """Test: campos críticos están en el registry."""
    registry = FieldRegistry()
    critical = [
        "motivo_solicitud",
        "direccion",
        "referencia_catastral",
        "titular_nombre",
        "titular_nif",
        "superficie_util_m2",
        "anio_construccion",
        "altura_libre_m",
        "inspection_date",  # ← NUEVA CAPTURA POR CHAT
    ]
    for field_key in critical:
        field = registry.get_field(field_key)
        assert field is not None, f"Campo crítico {field_key} falta en registry"
    print(f"✓ {len(critical)} campos críticos presentes")


def test_motivo_solicitud_no_venta_alquiler():
    """Test: motivo_solicitud parser NO incluye 'venta_alquiler'."""
    registry = FieldRegistry()
    field = registry.get_field("motivo_solicitud")
    assert field is not None
    # El parser debe listar valores enum
    parser_def = registry.parsers.get("motivo_solicitud", {})
    values = parser_def.get("values", [])
    assert "venta_alquiler" not in values, "FALLO: 'venta_alquiler' aún en enum!"
    assert "alquiler" in values and "venta" in values, "Faltan alquiler/venta separados"
    print("✓ motivo_solicitud: 'venta_alquiler' eliminado; alquiler y venta separados")


def test_inspection_date_is_phase_cierre():
    """Test: inspection_date está en fase 'cierre' (última pregunta)."""
    registry = FieldRegistry()
    field = registry.get_field("inspection_date")
    assert field is not None
    assert field.get("phase") == "cierre", "inspection_date debe estar en fase cierre"
    assert field.get("chat") is not None, "inspection_date debe tener pregunta de chat"
    assert field.get("required") or field.get("required_when"), "inspection_date debe ser requerida"
    print("✓ inspection_date: fase 'cierre', requerida, con pregunta de chat")


def test_parser_exists_for_each_field():
    """Test: cada campo con chat tiene parser definido."""
    registry = FieldRegistry()
    for field in registry.fields_with_chat():
        parser_name = field.get("chat", {}).get("parser")
        assert parser_name, f"Campo {field.get('key')}: falta parser en chat"
        assert parser_name in registry.parsers, f"Parser '{parser_name}' no definido en registry"
    print(f"✓ {len(registry.fields_with_chat())} campos con chat tienen parsers definidos")


def test_fields_appear_in_at_least_one_doc():
    """Test: cada campo aparece en al menos un documento."""
    registry = FieldRegistry()
    for field in registry.fields:
        appears = field.get("appears_in", [])
        assert len(appears) > 0, f"Campo {field.get('key')}: no aparece en ningún documento"
    print(f"✓ Todos los campos aparecen en al menos un documento")


def test_no_duplicate_keys():
    """Test: no hay keys duplicadas."""
    registry = FieldRegistry()
    keys = [f.get("key") for f in registry.fields]
    assert len(keys) == len(set(keys)), f"Keys duplicadas detectadas"
    print(f"✓ No hay keys duplicadas ({len(keys)} únicos)")


def test_phases_in_order():
    """Test: fases tienen secuencia correcta."""
    registry = FieldRegistry()
    phases = registry.phases
    intake_seq = phases.get("intake", {}).get("sequence", 0)
    visita_seq = phases.get("visita", {}).get("sequence", 0)
    cierre_seq = phases.get("cierre", {}).get("sequence", 0)
    assert intake_seq < visita_seq < cierre_seq, "Fases no en orden de secuencia"
    print(f"✓ Fases en secuencia correcta: intake({intake_seq}) < visita({visita_seq}) < cierre({cierre_seq})")


if __name__ == "__main__":
    print("\n========== TEST DE PARIDAD: FIELD REGISTRY ==========\n")
    
    try:
        test_registry_loads()
        test_all_fields_have_required_attrs()
        test_critical_fields_present()
        test_motivo_solicitud_no_venta_alquiler()
        test_inspection_date_is_phase_cierre()
        test_parser_exists_for_each_field()
        test_fields_appear_in_at_least_one_doc()
        test_no_duplicate_keys()
        test_phases_in_order()
        
        print("\n========== ✅ TODOS LOS TESTS PASADOS ==========\n")
        sys.exit(0)
    except AssertionError as e:
        print(f"\n❌ TEST FALLIDO: {e}\n")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ ERROR: {e}\n")
        import traceback
        traceback.print_exc()
        sys.exit(1)
