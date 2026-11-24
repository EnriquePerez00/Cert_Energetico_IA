"""Tests de enrutamiento de modelos LLM por agente orientado a reducir costes."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from core.llm.gemini_client import GeminiClient
from core.llm.model_router import ModelRouter
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from web.app import create_app


def test_default_cost_optimized_model_matrix():
    router = ModelRouter()

    assert router.get_profile("CaseOrchestratorAgent").model_id == "gemini-2.5-flash-lite"
    assert router.get_profile("CaseOrchestratorAgent", complex_context=True).model_id == "gemini-2.5-flash"
    assert router.get_profile("JurisdictionPolicyAgent").model_id == "gemini-2.5-flash-lite"
    assert router.get_profile("JurisdictionPolicyAgent").execution_mode == "deterministic_first"
    assert router.get_profile("DocumentIntakeAgent").model_id == "gemini-2.5-flash"
    assert router.get_profile("DocumentIntakeAgent").execution_mode == "llm_multimodal"
    assert router.get_profile("ConsistencyAuditorAgent").model_id == "gemini-2.5-flash"
    assert router.get_profile("ConsistencyAuditorAgent").execution_mode == "deterministic_first"
    assert router.get_profile("TechnicalCalcAgent").model_id == "gemini-2.5-flash"
    assert router.get_profile("FilingCasuistryAgent").execution_mode == "deterministic_only"
    assert router.get_profile("FilingCasuistryAgent").cost_tier == "zero"


def test_env_override_per_agent(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL_TECHNICAL", "gemini-2.5-pro")
    router = ModelRouter()
    assert router.get_profile("TechnicalCalcAgent").model_id == "gemini-2.5-pro"
    assert router.get_profile("CaseOrchestratorAgent").model_id == "gemini-2.5-flash-lite"


def test_traces_record_model_and_escalation(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    llm = GeminiClient(enable_llm=False)
    orch = CaseOrchestratorAgent(store=store, llm_client=llm)

    case = orch.create_case(titulo="Test Routing")

    # Turno rutinario -> Orchestrator asigna flash-lite
    orch.handle_turn(case.id, user_message="Piso en alquiler en Carrer Balmes 10, Barcelona, 80 m2, año 1990.")
    exp = store.get(case.id)
    assert exp is not None
    synth_traces = [t for t in exp.trazas_agentes if t.action == "synthesize_turn"]
    assert synth_traces[-1].details["model_assigned"] == "gemini-2.5-flash-lite"
    assert synth_traces[-1].details["complex_context"] is False

    # Turno complejo (2 adjuntos + contradicción crítica de superficie) -> escala a flash
    orch.handle_turn(
        case.id,
        user_message="Adjunto catastro y plano.",
        uploads=[
            ("catastro.txt", b"Catastro 1234567DF3813E0001AB Superficie util: 80 m2", "text/plain"),
            ("plano.txt", b"Plano acotado Superficie util: 115 m2", "text/plain"),
        ],
    )
    exp = store.get(case.id)
    assert exp is not None
    synth_traces = [t for t in exp.trazas_agentes if t.action == "synthesize_turn"]
    assert synth_traces[-1].details["model_assigned"] == "gemini-2.5-flash"
    assert synth_traces[-1].details["complex_context"] is True

    # Verifica que FilingCasuistryAgent nunca llama al LLM ($0 determinista)
    filing_traces = [t for t in exp.trazas_agentes if t.agent_name == "FilingCasuistryAgent"]
    assert filing_traces[-1].details["llm_called"] is False
    assert filing_traces[-1].details["cost_tier"] == "zero"


def test_api_model_routing_endpoint(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "web", enable_llm=False)
    client = TestClient(app)
    r = client.get("/api/model-routing")
    assert r.status_code == 200
    payload = r.json()
    assert len(payload["agents"]) == 6
    by_name = {a["agent_name"]: a for a in payload["agents"]}
    assert by_name["CaseOrchestratorAgent"]["model_id"] == "gemini-2.5-flash-lite"
    assert by_name["DocumentIntakeAgent"]["model_id"] == "gemini-2.5-flash"
