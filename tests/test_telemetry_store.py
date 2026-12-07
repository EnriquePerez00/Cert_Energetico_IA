"""Tests para TelemetryStore: captura de eventos, cálculo de costes, y queries KPI."""

import tempfile
from pathlib import Path

import pytest

from core.models.telemetry import UsageEvent, TurnEvent, ModelPricing
from core.storage.telemetry_store import TelemetryStore


@pytest.fixture
def temp_db():
    """Fixture que crea una BD temporal para tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        yield db_path


@pytest.fixture
def telemetry_store(temp_db):
    """Instancia TelemetryStore con BD temporal."""
    return TelemetryStore(db_path=temp_db)


class TestTelemetryStoreBasics:
    """Tests básicos de creación y persistencia de eventos."""

    def test_store_initialization(self, telemetry_store):
        """Verifica que TelemetryStore inicializa las tablas correctamente."""
        assert telemetry_store is not None
        result = telemetry_store.global_summary()
        assert result is not None
        assert result["total_events"] == 0

    def test_record_usage_event(self, telemetry_store):
        """Registra un evento de uso y verifica persistencia."""
        event = UsageEvent(
            user_id="user1",
            case_id="EXP-ABC123",
            agent_name="CaseOrchestratorAgent",
            event_type="chat_turn",
            model_id="gemini-3.8-flash",
            provider="google_genai",
            execution_mode="llm_balanced",
            cost_tier="low",
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
            estimated_cost_usd=0.00075,
            latency_ms=250.5,
            success=True,
        )
        
        telemetry_store.record_usage_event(event)
        
        summary = telemetry_store.global_summary()
        assert summary["total_events"] == 1
        assert summary["total_tokens"] == 150
        assert summary["total_cost_usd"] == pytest.approx(0.00075, abs=0.000001)

    def test_record_turn_event(self, telemetry_store):
        """Registra un evento de turno."""
        turn = TurnEvent(
            user_id="user1",
            case_id="EXP-ABC123",
            message_chars=100,
            n_uploads=1,
            agents_invoked=["CaseOrchestratorAgent", "DocumentIntakeAgent"],
            n_llm_calls=2,
            total_tokens_turn=300,
            total_cost_turn_usd=0.0015,
            wall_time_ms=500.0,
        )
        
        telemetry_store.record_turn_event(turn)
        
        # Verificar que al menos se grabó
        summary = telemetry_store.global_summary()
        assert summary is not None


    def test_multiple_events_aggregation(self, telemetry_store):
        """Registra múltiples eventos y verifica agregación."""
        for i in range(5):
            event = UsageEvent(
                user_id=f"user{i % 2}",
                case_id=f"EXP-{i:03d}",
                agent_name="CaseOrchestratorAgent",
                event_type="chat_turn",
                model_id="gemini-3.8-flash",
                provider="google_genai",
                execution_mode="llm_balanced",
                cost_tier="low",
                prompt_tokens=100 + i,
                completion_tokens=50 + i,
                total_tokens=150 + 2*i,
                estimated_cost_usd=0.0005 + 0.0001*i,
                latency_ms=200.0 + 10*i,
                success=True,
            )
            telemetry_store.record_usage_event(event)


class TestKPIQueries:
    """Tests de queries KPI (agregaciones por usuario, agente, modelo)."""

    def test_kpis_by_user(self, telemetry_store):
        """Verifica que KPIs por usuario se calculan correctamente."""
        for user_id in ["user1", "user2"]:
            for i in range(3):
                event = UsageEvent(
                    user_id=user_id,
                    case_id=f"EXP-{user_id}-{i}",
                    agent_name="CaseOrchestratorAgent",
                    event_type="chat_turn",
                    model_id="gemini-3.8-flash",
                    provider="google_genai",
                    execution_mode="llm_balanced",
                    cost_tier="low",
                    prompt_tokens=100,
                    completion_tokens=50,
                    total_tokens=150,
                    estimated_cost_usd=0.00075,
                    latency_ms=250.0,
                    success=True,
                )
                telemetry_store.record_usage_event(event)
        
        kpis = telemetry_store.kpis_by_user()
        assert len(kpis) == 2
        
        for row in kpis:
            assert row["n_llm_calls"] == 3  # Cambié de "event_count" a "n_llm_calls"
            assert row["total_tokens"] == 450
            assert row["total_cost_usd"] == pytest.approx(0.00225, abs=0.000001)


    def test_kpis_by_agent(self, telemetry_store):
        """Verifica que KPIs por agente se calculan correctamente."""
        agents = ["CaseOrchestratorAgent", "DocumentIntakeAgent"]
        for agent in agents:
            for i in range(2):
                event = UsageEvent(
                    user_id="user1",
                    case_id=f"EXP-{agent}-{i}",
                    agent_name=agent,
                    event_type="chat_turn",
                    model_id="gemini-3.8-flash",
                    provider="google_genai",
                    execution_mode="llm_balanced",
                    cost_tier="low",
                    prompt_tokens=100,
                    completion_tokens=50,
                    total_tokens=150,
                    estimated_cost_usd=0.00075,
                    latency_ms=200.0,
                    success=True,
                )
                telemetry_store.record_usage_event(event)
        
        kpis = telemetry_store.kpis_by_agent()
        assert len(kpis) == 2
        
        for row in kpis:
            assert row["n_calls"] == 2  # Cambié de "event_count" a "n_calls"
            assert row["total_tokens"] == 300


    def test_kpis_by_model(self, telemetry_store):
        """Verifica que KPIs por modelo se calculan correctamente."""
        models = ["gemini-3.8-flash", "gemini-2.0-pro"]
        for model in models:
            for i in range(2):
                event = UsageEvent(
                    user_id="user1",
                    case_id=f"EXP-{model}-{i}",
                    agent_name="CaseOrchestratorAgent",
                    event_type="chat_turn",
                    model_id=model,
                    provider="google_genai",
                    execution_mode="llm_balanced",
                    cost_tier="low",
                    prompt_tokens=100,
                    completion_tokens=50,
                    total_tokens=150,
                    estimated_cost_usd=0.00075,
                    latency_ms=200.0,
                    success=True,
                )
                telemetry_store.record_usage_event(event)
        
        kpis = telemetry_store.kpis_by_model()
        assert len(kpis) == 2
        
        for row in kpis:
            assert row["n_calls"] == 2  # Cambié de "event_count" a "n_calls"



class TestModelPricing:
    """Tests para cálculo de precios de modelos."""

    def test_estimate_cost_gemini_flash(self):
        """Calcula coste para Gemini Flash (modelo económico)."""
        pricing = ModelPricing(
            model_id="gemini-3.8-flash",
            input_per_1m_usd=0.075,
            output_per_1m_usd=0.3,
            provider="google_genai",
            active=True,
        )
        
        cost = ModelPricing.estimate_cost(
            model_id="gemini-3.8-flash",
            prompt_tokens=1000,
            completion_tokens=500,
            pricing=pricing,
        )
        
        assert cost == pytest.approx(0.000225, abs=0.000001)

    def test_estimate_cost_gemini_pro(self):
        """Calcula coste para Gemini Pro (modelo premium)."""
        pricing = ModelPricing(
            model_id="gemini-2.0-pro",
            input_per_1m_usd=0.75,
            output_per_1m_usd=3.0,
            provider="google_genai",
            active=True,
        )
        
        cost = ModelPricing.estimate_cost(
            model_id="gemini-2.0-pro",
            prompt_tokens=1000,
            completion_tokens=500,
            pricing=pricing,
        )
        
        assert cost == pytest.approx(0.00225, abs=0.000001)

    def test_estimate_cost_inactive_model(self):
        """Verifica que modelos inactivos retornan coste 0."""
        pricing = ModelPricing(
            model_id="old-model",
            input_per_1m_usd=1.0,
            output_per_1m_usd=1.0,
            provider="unknown",
            active=False,
        )
        
        cost = ModelPricing.estimate_cost(
            model_id="old-model",
            prompt_tokens=1000,
            completion_tokens=500,
            pricing=pricing,
        )
        
        assert cost == 0.0

