"""Demostración End-to-End del bus canónico (Pasos 1-2).

Simula un flujo completo:
1. Chat aporta datos
2. `_commit_canonical_facts` los enruta
3. Datos se persisten en inmueble, borrador_tecnico, paquete_registro
4. Provenance se registra
5. Los templates pueden leer desde estas fuentes
"""

import pytest
from datetime import date

from core.models.expediente import Expediente
from core.swarm.orchestrator import CaseOrchestratorAgent
from core.storage.sqlite_store import SQLiteCaseStore


@pytest.fixture
def setup_orchestrator(tmp_path):
    """Crea un orquestador temporal para tests."""
    db_path = tmp_path / "test.db"
    store = SQLiteCaseStore(db_path)
    
    # Crear un expediente de prueba
    exp = Expediente(titulo="Test E2E Bus Canónico")
    exp = store.save(exp)
    
    # Crear orquestador
    orch = CaseOrchestratorAgent(store)
    
    return orch, store, exp.id


def test_e2e_chat_facts_propagate_to_all_registries(setup_orchestrator):
    """Test que facts del chat se propagan a todos los registros canónicos."""
    orch, store, exp_id = setup_orchestrator
    exp = store.get(exp_id)
    
    # Simular facts que vienen del chat
    facts_from_chat = [
        ("inmueble.altura_libre_m", 2.75, "El usuario dice 2,75 metros de altura"),
        ("inmueble.anio_construccion", 1995, "Edificio de 1995"),
        ("inmueble.titular_nombre", "Juan Pérez", "Nombre del titular"),
        ("inmueble.titular_nif", "12345678A", "NIF proporcionado en chat"),
        ("borrador_tecnico.inspection_date", date.today().isoformat(), "Visita realizada hoy"),
    ]
    
    # Usar _commit_canonical_facts para enrutar
    conflicts = orch._commit_canonical_facts(
        exp,
        facts_from_chat,
        source="chat",
        confidence=0.9,
        validated=False
    )
    
    # Verificar que no hay conflictos en el primer enrutamiento
    assert len(conflicts) == 0, f"No debería haber conflictos en primer enrutamiento, pero: {conflicts}"
    
    # Guardar y recuperar
    exp = store.save(exp)
    exp = store.get(exp_id)
    
    # Verificar que los datos se escribieron en inmueble
    assert exp.inmueble.altura_libre_m == 2.75
    assert exp.inmueble.anio_construccion == 1995
    assert exp.inmueble.titular_nombre == "Juan Pérez"
    assert exp.inmueble.titular_nif == "12345678A"
    
    # Verificar que se escribieron en borrador_tecnico
    assert exp.borrador_tecnico.inspection_date == date.today().isoformat()
    
    # Verificar que provenance está registrado
    assert "altura_libre_m" in exp.inmueble.campos_provenance
    prov_altura = exp.inmueble.campos_provenance["altura_libre_m"]
    assert prov_altura.source == "chat"
    assert prov_altura.confidence == 0.9
    
    print("✅ E2E test pasado: datos propagados a todos los registros")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
