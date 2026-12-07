"""Test de integridad referencial del Catálogo Central de Certificados CEE."""

import pytest
from core.domain.certificate_catalog import CertificateCatalogLoader, TipoCertificado, PuertaBloqueoCEE
from core.models.expediente import TipoDocumento, FamiliaEdificacion


def test_certificate_catalog_loads():
    """Verifica que el catálogo YAML se carga correctamente."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    assert catalog is not None
    assert len(catalog.certificate_types) == 4
    assert "CEE_EXISTENTE" in catalog.certificate_types
    assert "CEE_PROYECTO" in catalog.certificate_types


def test_certificate_types_enum_completeness():
    """Verifica que todos los tipos en el YAML corresponden al enum TipoCertificado."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    for tipo_id in catalog.certificate_types.keys():
        assert hasattr(TipoCertificado, tipo_id), f"TipoCertificado.{tipo_id} no existe en enum"


def test_certificate_types_map_to_valid_familias():
    """Verifica que las familias referenciadas en el catálogo existen en FamiliaEdificacion."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    valid_familias = {f.value for f in FamiliaEdificacion}
    for cert_type in catalog.certificate_types.values():
        for familia in cert_type.familias:
            assert familia in valid_familias, (
                f"Familia '{familia}' en {cert_type.label} no existe en FamiliaEdificacion"
            )


def test_certificate_document_types_exist():
    """Verifica que los tipos de documento referenciados en el catálogo existen en TipoDocumento."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    valid_doc_types = {d.value for d in TipoDocumento}
    missing_docs = set()

    for tipo_id, cert_type in catalog.certificate_types.items():
        for phase in cert_type.phases:
            for doc_ref in phase.required_inputs.get("documents", []):
                if doc_ref not in valid_doc_types:
                    missing_docs.add((tipo_id, phase.code, doc_ref))

    assert not missing_docs, f"Tipos de documento no encontrados: {missing_docs}"


def test_gates_resolve_to_valid_enum():
    """Verifica que los gates (Puertas) referenciados existen en PuertaBloqueoCEE."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    valid_gates = {g.value for g in PuertaBloqueoCEE}
    missing_gates = set()

    for tipo_id, cert_type in catalog.certificate_types.items():
        for phase in cert_type.phases:
            if phase.gate and phase.gate.id not in valid_gates:
                missing_gates.add((tipo_id, phase.code, phase.gate.id))

    assert not missing_gates, f"Puertas de Bloqueo no encontradas: {missing_gates}"


def test_cee_existente_has_correct_config():
    """Verifica que CEE_EXISTENTE (producción) tiene la configuración esperada."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    cee_existente = catalog.get_certificate_type("CEE_EXISTENTE")
    assert cee_existente is not None
    assert cee_existente.status == "production"
    assert cee_existente.cee_phase == "existente"
    assert "acta_visita" in [d for phase in cee_existente.phases for d in phase.required_inputs.get("documents", [])]


def test_alias_resolution():
    """Verifica que la resolución de alias funciona correctamente."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    # Buscar CEE_EXISTENTE por alias
    resolved = catalog.resolve_certificate_type_by_alias("vender mi piso")
    assert resolved == "CEE_EXISTENTE"

    resolved = catalog.resolve_certificate_type_by_alias("alquilar")
    assert resolved == "CEE_EXISTENTE"

    resolved = catalog.resolve_certificate_type_by_alias("etiqueta energética")
    assert resolved == "CEE_EXISTENTE"


def test_required_fields_per_phase():
    """Verifica que se pueden extraer los campos requeridos por fase."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    # CEE_EXISTENTE, fase FU_DIAGNOSTICO_EXPLOTACION
    required = catalog.get_required_fields_for_phase("CEE_EXISTENTE", "FU_DIAGNOSTICO_EXPLOTACION")
    assert len(required) > 0
    assert "referencia_catastral" in required
    assert "direccion" in required
    assert "motivo_solicitud" in required


def test_certificate_types_by_familia():
    """Verifica que se pueden buscar tipos de certificado por familia."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    # Familia A debe incluir CEE_EXISTENTE
    tipos_a = catalog.get_certificate_types_by_familia("A")
    tipos_a_ids = [ct.label for ct in tipos_a]
    assert "CEE de Edificio Existente" in tipos_a_ids

    # Familia B debe incluir CEE_PROYECTO y CEE_OBRA_TERMINADA
    tipos_b = catalog.get_certificate_types_by_familia("B")
    tipos_b_ids = [ct.label for ct in tipos_b]
    assert "CEE de Proyecto (Nueva Planta / Gran Reforma)" in tipos_b_ids
    assert "CEE de Obra Terminada (as-built)" in tipos_b_ids


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
