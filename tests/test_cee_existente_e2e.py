"""Test E2E: Certificado de Edificio Existente (CEE_EXISTENTE) desde catálogo central."""

import pytest
from datetime import datetime, timedelta, timezone
from core.domain.certificate_catalog import (
    CertificateCatalogLoader,
    CertificateCatalogEvaluator,
)
from core.models.expediente import (
    Expediente,
    FamiliaEdificacion,
    EstadoExpediente,
    TipoDocumento,
    Documento,
)
from core.swarm.context_router import build_case_context, resolve_certificate_type


def test_cee_existente_full_lifecycle():
    """E2E: Expediente CEE_EXISTENTE desde creación hasta validación de Puerta 3 (visita presencial)."""

    # 1. Crear expediente para venta de piso (familia A, disparador venta)
    exp = Expediente()
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.disparador = "venta"
    exp.inmueble.direccion = "Calle Principal 123, 2-1"
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.referencia_catastral = "1234ABC"
    exp.inmueble.anio_construccion = 2000
    exp.inmueble.superficie_util_m2 = 80.0
    exp.inmueble.altura_libre_m = 2.6
    exp.inmueble.titular_nombre = "Juan Pérez"
    exp.inmueble.titular_nif = "12345678A"
    exp.inmueble.motivo_solicitud = "venta"

    # 2. Resolver tipo de certificado desde catálogo
    resolved_type = resolve_certificate_type(exp)
    assert resolved_type == "CEE_EXISTENTE"
    exp.tipo_certificado = resolved_type

    # 3. Construir contexto del expediente
    context = build_case_context(exp)
    assert context.tipo_certificado == "CEE_EXISTENTE"
    assert context.familia_code == "A"
    assert context.disparador == "venta"

    # 4. Cargar catálogo y validar que CEE_EXISTENTE está en producción
    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()
    cee_existente = catalog.get_certificate_type("CEE_EXISTENTE")
    assert cee_existente is not None
    assert cee_existente.status == "production"

    # 5. Verificar que la única fase es FU_DIAGNOSTICO_EXPLOTACION
    assert len(cee_existente.phases) == 1
    phase = cee_existente.phases[0]
    assert phase.code == "FU_DIAGNOSTICO_EXPLOTACION"

    # 6. Extraer campos requeridos para esta fase
    required_fields = catalog.get_required_fields_for_phase(
        "CEE_EXISTENTE", "FU_DIAGNOSTICO_EXPLOTACION"
    )
    assert "referencia_catastral" in required_fields
    assert "direccion" in required_fields
    assert "municipio" in required_fields
    assert "motivo_solicitud" in required_fields

    # 7. Verificar que todos los campos requeridos están presentes en el expediente
    for field_name in required_fields:
        field_value = getattr(exp.inmueble, field_name, None)
        assert field_value is not None, f"Campo requerido faltante: {field_name}"

    # 8. Crear acta de visita presencial (documento REQUERIDO para CEE_EXISTENTE)
    today = datetime.now(timezone.utc)
    exp.documentos.append(
        Documento(
            filename="acta_visita_20240001.pdf",
            doc_type=TipoDocumento.ACTA_VISITA,
            upload_date=today.isoformat(),
            validation_status="Válido",
            metadata={"firma_cliente": "signed", "firma_tecnico": "signed"},
        )
    )
    exp.borrador_tecnico.inspection_date = today.isoformat()

    # 9. Instanciar evaluador de gates
    evaluator = CertificateCatalogEvaluator(catalog=catalog)

    # 10. Verificar Puerta 3: Visita presencial ≤ 90 días + XML válido
    # Preparar datos para que el gate pase
    exp.paquete_registro.xml_present = True
    exp.paquete_registro.mcp_submission_status = "pending"

    gate_id = "PUERTA_3_VISITA_PRESENCIAL_Y_VALIDEZ_JURIDICA"
    gate_passes = evaluator.evaluate_gate(gate_id, exp)
    assert gate_passes, f"Gate {gate_id} debe pasar cuando visita está dentro de plazo y XML es válido"

    # 11. Verificar que el certificado está listo para registro
    exp.estado = EstadoExpediente.LISTO_PARA_REGISTRO
    assert exp.tipo_certificado == "CEE_EXISTENTE"
    assert exp.inmueble.referencia_catastral is not None
    assert len(
        [d for d in exp.documentos if d.doc_type == TipoDocumento.ACTA_VISITA]
    ) > 0


def test_cee_existente_gate_blocked_without_inspection():
    """Verifica que Puerta 3 se bloquea sin acta de visita presencial."""
    exp = Expediente()
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.disparador = "alquiler"
    exp.tipo_certificado = "CEE_EXISTENTE"

    # Sin inspection_date ni acta de visita
    exp.borrador_tecnico.inspection_date = None
    exp.paquete_registro.xml_present = False

    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()
    evaluator = CertificateCatalogEvaluator(catalog=catalog)

    gate_id = "PUERTA_3_VISITA_PRESENCIAL_Y_VALIDEZ_JURIDICA"
    gate_passes = evaluator.evaluate_gate(gate_id, exp)
    assert not gate_passes, "Gate debe bloquearse sin visita presencial en plazo"


def test_cee_existente_gate_blocked_inspection_expired():
    """Verifica que Puerta 3 se bloquea si la visita presencial tiene > 90 días."""
    exp = Expediente()
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.disparador = "venta"
    exp.tipo_certificado = "CEE_EXISTENTE"

    # Inspection hace 100 días (fuera del plazo)
    old_date = datetime.now(timezone.utc) - timedelta(days=100)
    exp.borrador_tecnico.inspection_date = old_date.isoformat()
    exp.paquete_registro.xml_present = True

    loader = CertificateCatalogLoader()
    catalog = loader.load_catalog()
    evaluator = CertificateCatalogEvaluator(catalog=catalog)

    gate_id = "PUERTA_3_VISITA_PRESENCIAL_Y_VALIDEZ_JURIDICA"
    gate_passes = evaluator.evaluate_gate(gate_id, exp)
    assert not gate_passes, "Gate debe bloquearse si visita presencial es > 90 días"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
