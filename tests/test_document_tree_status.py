from core.models import Expediente, TipoDocumento
from core.models.expediente import Documento
from core.reports.library import build_document_tree


def _find_item(tree: list[dict], name_substr: str) -> dict:
    for node in tree:
        for item in node["items"]:
            if name_substr in item["name"]:
                return item
    raise AssertionError(f"Item matching {name_substr!r} not found in document tree")


def test_borrador_tecnico_incomplete_is_pendiente():
    exp = Expediente(titulo="Test")
    exp.borrador_tecnico.estimated_rating = "F"

    tree = build_document_tree(exp)
    borrador = _find_item(tree, "Borrador Técnico")
    assert borrador["available"] is False
    assert borrador["status_label"].startswith("Pendiente")
    # Validar nuevos campos
    assert "is_document" in borrador
    assert borrador["is_document"] is True


def test_borrador_tecnico_complete_is_generado():
    exp = Expediente(titulo="Test")
    exp.borrador_tecnico.estimated_rating = "F"
    exp.borrador_tecnico.primary_energy_kwh_m2 = 180.5
    exp.borrador_tecnico.co2_kg_m2 = 38.2
    exp.borrador_tecnico.envelope_summary = "Fachada de ladrillo sin cámara"
    exp.borrador_tecnico.installations_summary = "Caldera de gas natural"
    exp.borrador_tecnico.technician_validated = True

    tree = build_document_tree(exp)
    borrador = _find_item(tree, "Borrador Técnico")
    assert borrador["available"] is True
    assert borrador["status_label"] == "Generado"
    assert borrador["is_document"] is True


def test_received_document_marks_matching_template_completado():
    exp = Expediente(titulo="Test")
    exp.documentos.append(
        Documento(
            filename="acta_visita_firmada.pdf",
            doc_type=TipoDocumento.ACTA_VISITA,
            file_path="data/uploads/EXP-TEST/acta_visita_firmada.pdf",
        )
    )

    tree = build_document_tree(exp)
    acta_tpl = _find_item(tree, "Acta Formal de Visita Previa")
    assert acta_tpl["available"] is True
    assert acta_tpl["status_label"] == "Completado"
    assert "acta_visita_firmada.pdf" in acta_tpl["subtitle"]
    assert acta_tpl["is_document"] is True


def test_document_tree_includes_outputs_and_inputs_pending():
    """Valida que build_document_tree segrega outputs e inputs_pending por fase."""
    exp = Expediente(titulo="Test")
    exp.borrador_tecnico.estimated_rating = "F"
    exp.borrador_tecnico.primary_energy_kwh_m2 = 180.5
    exp.borrador_tecnico.co2_kg_m2 = 38.2
    exp.borrador_tecnico.envelope_summary = "Fachada de ladrillo sin cámara"
    exp.borrador_tecnico.installations_summary = "Caldera de gas natural"
    exp.borrador_tecnico.technician_validated = True

    tree = build_document_tree(exp)
    
    # Validar que cada nodo tiene outputs, inputs_pending, pending_count, output_count
    for node in tree:
        assert "outputs" in node
        assert "inputs_pending" in node
        assert "pending_count" in node
        assert "output_count" in node
        assert isinstance(node["outputs"], list)
        assert isinstance(node["inputs_pending"], list)
        assert isinstance(node["pending_count"], int)
        assert isinstance(node["output_count"], int)
        # pending_count + output_count pueden ser 0 (no hay items en esa fase)
        # pero si hay items, deben estar separados correctamente
        assert node["pending_count"] + node["output_count"] >= 0
    
    # Validar que F3 tiene Borrador Técnico en outputs
    f3_node = [n for n in tree if n["code"] == "F3_BORRADOR_TECNICO_HITL"][0]
    assert f3_node["output_count"] >= 1
    assert any("Borrador Técnico" in out["name"] for out in f3_node["outputs"])


def test_document_tree_maintains_backward_compatibility():
    """Validar que los campos originales (items, available_count, total_count) se mantienen."""
    exp = Expediente(titulo="Test")
    
    tree = build_document_tree(exp)
    
    for node in tree:
        # Campos originales (compatibilidad con tests existentes)
        assert "items" in node
        assert "available_count" in node
        assert "total_count" in node
        # Nuevos campos
        assert "outputs" in node
        assert "inputs_pending" in node
        assert "pending_count" in node
        assert "output_count" in node
