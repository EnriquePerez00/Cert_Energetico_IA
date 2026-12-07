"""Test de integración: Catálogo Central → Contexto → Data Resolver."""

import pytest
from core.domain.certificate_catalog import CertificateCatalogLoader
from core.models.expediente import Expediente, FamiliaEdificacion
from core.swarm.context_router import build_case_context, resolve_certificate_type


def test_certificate_type_resolution():
    """Verifica que se resuelve correctamente el tipo de certificado desde la familia y disparador."""
    # Caso 1: Venta de piso (familia A, disparador venta) → CEE_EXISTENTE
    exp = Expediente()
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.disparador = "venta"
    resolved = resolve_certificate_type(exp)
    assert resolved == "CEE_EXISTENTE"

    # Caso 2: Obra nueva (familia B, disparador obra_nueva, cee_phase proyecto) → CEE_PROYECTO
    exp2 = Expediente()
    exp2.familia = FamiliaEdificacion.B_OBRA_NUEVA
    exp2.disparador = "obra_nueva"
    exp2.borrador_tecnico.cee_phase = "proyecto"
    resolved2 = resolve_certificate_type(exp2)
    assert resolved2 == "CEE_PROYECTO"

    # Caso 3: ITE (familia D, disparador ite) → CEE_EXISTENTE
    exp3 = Expediente()
    exp3.familia = FamiliaEdificacion.F_EDIFICIO_ITE
    exp3.disparador = "ite"
    resolved3 = resolve_certificate_type(exp3)
    assert resolved3 == "CEE_EXISTENTE"


def test_certificate_type_in_case_context():
    """Verifica que el tipo de certificado se expone en el caso contexto."""
    exp = Expediente()
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.disparador = "alquiler"
    exp.inmueble.direccion = "Calle Principal 123"

    context = build_case_context(exp)
    assert context.tipo_certificado == "CEE_EXISTENTE"


def test_certificate_type_persistence():
    """Verifica que el tipo de certificado se guarda en el expediente."""
    exp = Expediente()
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.disparador = "venta"

    context = build_case_context(exp)
    # El contexto actualiza el expediente
    assert exp.tipo_certificado == "CEE_EXISTENTE"


def test_catalog_required_fields_extraction():
    """Verifica que se pueden extraer campos requeridos del catálogo para una fase."""
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()

    # CEE_EXISTENTE, fase FU_DIAGNOSTICO_EXPLOTACION
    required = catalog.get_required_fields_for_phase(
        "CEE_EXISTENTE", "FU_DIAGNOSTICO_EXPLOTACION"
    )
    assert "referencia_catastral" in required
    assert "direccion" in required
    assert "municipio" in required
    assert "motivo_solicitud" in required


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
