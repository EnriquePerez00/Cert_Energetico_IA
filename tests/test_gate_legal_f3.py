"""Tests para el gate legal de Fase 3: proyecto vs. existente, bloqueos conforme Art. 6.5 RD 390/2021."""

import pytest
from datetime import datetime, timedelta

from core.models.expediente import (
    Expediente,
    EstadoExpediente,
    EstadoFase,
    FamiliaEdificacion,
    TipoDocumento,
    EstadoValidacionDoc,
    Documento,
)
from core.swarm.orchestrator import CaseOrchestratorAgent


def _make_test_case_proyecto() -> Expediente:
    """Crea expediente de Proyecto (CEE Ex-Ante)."""
    exp = Expediente(
        id="test-proyecto",
        titulo="Test CEE Proyecto",
        familia=FamiliaEdificacion.B_OBRA_NUEVA,
        estado=EstadoExpediente.PENDIENTE_REVISION_TECNICA,
    )
    exp.borrador_tecnico.cee_phase = "proyecto"
    return exp


def _make_test_case_existente() -> Expediente:
    """Crea expediente de Edificio Existente (CEE normal)."""
    exp = Expediente(
        id="test-existente",
        titulo="Test CEE Existente",
        familia=FamiliaEdificacion.A_VIVIENDA_EXISTENTE,
        estado=EstadoExpediente.PENDIENTE_REVISION_TECNICA,
    )
    exp.borrador_tecnico.cee_phase = "existente"
    return exp


def _add_complete_visit_data(exp: Expediente):
    """Añade todos los datos y fotos requeridas para completar visita."""
    # Envolvente
    exp.inmueble.sistema_constructivo = "Ladrillo"
    exp.inmueble.tipo_ventanas = "Aluminio"
    exp.inmueble.tipo_vidrio = "Doble"
    exp.inmueble.protecciones_solares = "Persianas"
    exp.borrador_tecnico.thermal_bridges_checklist = ["pilares"]
    
    # Instalaciones
    exp.inmueble.sistema_acs = "Caldera"
    exp.inmueble.sistema_calefaccion = "Caldera"
    
    # Geometría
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


def test_gate_proyecto_sin_visita_requerida(tmp_path):
    """Proyecto (cee_phase='proyecto'): no requiere visita presencial, solo validación técnica."""
    from core.storage.sqlite_store import SQLiteCaseStore
    
    store = SQLiteCaseStore(tmp_path)
    orch = CaseOrchestratorAgent(store=store)
    
    exp = _make_test_case_proyecto()
    exp.inmueble.direccion = "Test St"
    exp.inmueble.referencia_catastral = "12345678901234567890"
    exp.inmueble.titular_nombre = "Test User"
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.superficie_util_m2 = 80.0
    exp.inmueble.anio_construccion = 2020
    
    # Marcar F2 como completada
    exp.familia = FamiliaEdificacion.B_OBRA_NUEVA
    for f in exp.fases:
        if f.code == "F2_INGESTA_AUDITORIA":
            f.status = EstadoFase.COMPLETADA
    
    store.save(exp)
    
    # Invocar _sync_state_machine (a través de orchestrator)
    exp = store.get(exp.id)


def test_gate_existente_bloqueado_sin_datos(tmp_path):
    """Existente: sin datos de visita completos → F3 BLOQUEADA."""
    from core.storage.sqlite_store import SQLiteCaseStore
    
    store = SQLiteCaseStore(tmp_path)
    orch = CaseOrchestratorAgent(store=store)
    
    exp = _make_test_case_existente()
    exp.inmueble.direccion = "Test St"
    exp.inmueble.referencia_catastral = "12345678901234567890"
    exp.inmueble.titular_nombre = "Test User"
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.superficie_util_m2 = 80.0
    exp.inmueble.anio_construccion = 2000
    
    # Marcar F2 como completada y validación técnica
    for f in exp.fases:
        if f.code == "F2_INGESTA_AUDITORIA":
            f.status = EstadoFase.COMPLETADA
    
    exp.borrador_tecnico.technician_validated = True
    exp.borrador_tecnico.technician_name = "Arq. Test"
    exp.borrador_tecnico.technician_collegiate_no = "COAC-12345"
    
    store.save(exp)
    exp = store.get(exp.id)
    
    orch._sync_state_machine(exp)
    
    # F3 debe estar BLOQUEADA (faltan datos de visita y acta)
    f3 = next((f for f in exp.fases if f.code == "F3_BORRADOR_TECNICO_HITL"), None)
    assert f3.status == EstadoFase.BLOQUEADA
    assert any("incompletos" in str(b).lower() for b in f3.blockers)
    assert any("Acta" in str(b) for b in f3.blockers)


def test_gate_existente_bloqueado_sin_acta(tmp_path):
    """Existente: datos OK pero sin acta firmada → F3 BLOQUEADA."""
    from core.storage.sqlite_store import SQLiteCaseStore
    
    store = SQLiteCaseStore(tmp_path)
    orch = CaseOrchestratorAgent(store=store)
    
    exp = _make_test_case_existente()
    exp.inmueble.direccion = "Test St"
    exp.inmueble.referencia_catastral = "12345678901234567890"
    exp.inmueble.titular_nombre = "Test User"
    exp.inmueble.municipio = "Barcelona"
    
    # Validación técnica
    exp.borrador_tecnico.technician_validated = True
    exp.borrador_tecnico.technician_name = "Arq. Test"
    exp.borrador_tecnico.technician_collegiate_no = "COAC-12345"
    
    # Datos de visita completos
    _add_complete_visit_data(exp)
    
    # Marcar F2 como completada
    for f in exp.fases:
        if f.code == "F2_INGESTA_AUDITORIA":
            f.status = EstadoFase.COMPLETADA
    
    # ❌ NO firmar acta
    exp.paquete_registro.acta_visita_firmada = False
    
    store.save(exp)
    exp = store.get(exp.id)
    
    orch._sync_state_machine(exp)
    
    # F3 debe estar BLOQUEADA (falta acta)
    f3 = next((f for f in exp.fases if f.code == "F3_BORRADOR_TECNICO_HITL"), None)
    assert f3.status == EstadoFase.BLOQUEADA
    assert any("Acta" in str(b) for b in f3.blockers)


def test_gate_existente_completada(tmp_path):
    """Existente: todo OK → F3 COMPLETADA."""
    from core.storage.sqlite_store import SQLiteCaseStore
    
    store = SQLiteCaseStore(tmp_path)
    orch = CaseOrchestratorAgent(store=store)
    
    exp = _make_test_case_existente()
    exp.inmueble.direccion = "Test St"
    exp.inmueble.referencia_catastral = "12345678901234567890"
    exp.inmueble.titular_nombre = "Test User"
    exp.inmueble.municipio = "Barcelona"
    
    # Validación técnica
    exp.borrador_tecnico.technician_validated = True
    exp.borrador_tecnico.technician_name = "Arq. Test"
    exp.borrador_tecnico.technician_collegiate_no = "COAC-12345"
    exp.borrador_tecnico.inspection_date = (datetime.now() - timedelta(days=10)).isoformat()[:10]
    
    # Datos de visita completos
    _add_complete_visit_data(exp)
    
    # Acta firmada
    exp.paquete_registro.acta_visita_firmada = True
    
    # Marcar F2 como completada
    for f in exp.fases:
        if f.code == "F2_INGESTA_AUDITORIA":
            f.status = EstadoFase.COMPLETADA
    
    store.save(exp)
    exp = store.get(exp.id)
    
    orch._sync_state_machine(exp)
    
    # F3 debe estar COMPLETADA
    f3 = next((f for f in exp.fases if f.code == "F3_BORRADOR_TECNICO_HITL"), None)
    assert f3.status == EstadoFase.COMPLETADA
    assert len(f3.blockers) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

    orch._sync_state_machine(exp)
    
    # Verificar: sin validación técnica, F3 debe estar EN_CURSO (no bloqueada)
    f3 = next((f for f in exp.fases if f.code == "F3_BORRADOR_TECNICO_HITL"), None)
    assert f3 is not None
    assert f3.status == EstadoFase.EN_CURSO
    assert "Proyecto no requiere visita presencial" in str(f3.blockers)
    
    # Ahora validar técnicamente
    exp.borrador_tecnico.technician_validated = True
    exp.borrador_tecnico.technician_name = "Arq. Test"
    exp.borrador_tecnico.technician_collegiate_no = "COAC-12345"
    
    orch._sync_state_machine(exp)
    
    # F3 debe estar COMPLETADA
    f3 = next((f for f in exp.fases if f.code == "F3_BORRADOR_TECNICO_HITL"), None)
    assert f3.status == EstadoFase.COMPLETADA
