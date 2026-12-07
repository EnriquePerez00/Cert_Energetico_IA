"""Tests de contexto estructurado del expediente e interpretación de intención + activación selectiva de agentes."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi.testclient import TestClient

from core.llm.gemini_client import GeminiClient
from core.models.expediente import EstadoExpediente, FamiliaEdificacion
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.context_router import UserIntent, build_case_context
from core.swarm.orchestrator import CaseOrchestratorAgent
from web.app import create_app


def _make_orchestrator(tmp_path: Path) -> CaseOrchestratorAgent:
    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    llm = GeminiClient(enable_llm=False)
    return CaseOrchestratorAgent(store=store, llm_client=llm)


def test_create_case_initializes_structured_context_and_welcome(tmp_path: Path) -> None:
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(
        titulo="Carrer Provença 210",
        ccaa="ES-CT",
        municipio="Barcelona",
        persona_rol="gestor",
    )

    assert any(t.action == "case_context_initialized" for t in case.trazas_agentes)
    assert len(case.mensajes) == 1
    assert case.mensajes[0].content == "Hola, ¿por dónde empezamos?"

    ctx = orch.get_case_context(case.id, trigger_event="created")
    assert ctx.expediente_id == case.id
    assert ctx.is_new_case is True
    assert ctx.fase_actual["code"] == "F1_ALTA_CLASIFICACION"
    assert ctx.ubicacion["municipio"] == "Barcelona"
    prompt_txt = ctx.to_prompt_text()
    assert case.id in prompt_txt
    assert "Carrer Provença 210" in prompt_txt
    assert "F1" in prompt_txt or "Alta y clasificación" in prompt_txt


def test_intent_routing_activates_targeted_agents_using_case_context(tmp_path: Path) -> None:
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Piso Eixample", ccaa="ES-CT", municipio="Barcelona")

    # Turno 1: alta con datos -> full pipeline
    t1 = orch.handle_turn(
        case.id,
        user_message=(
            "Quiero sacar el CEE para alquilar un piso en Carrer València 250, Barcelona, "
            "88 m2, construido en 1975, titular Marta Soler, NIF 12345678A."
        ),
    )
    assert t1.intent == UserIntent.CASE_INTAKE_AND_UPDATE.value
    assert "JurisdictionPolicyAgent" in t1.agents_invoked
    assert "ConsistencyAuditorAgent" in t1.agents_invoked
    assert "TechnicalCalcAgent" in t1.agents_invoked
    assert "FilingCasuistryAgent" in t1.agents_invoked
    assert t1.case_context["familia_code"] == FamiliaEdificacion.A_VIVIENDA_EXISTENTE.value

    # Turno 2: consulta de estado y siguientes pasos -> respuesta corta y operativa sin volcar contexto
    t2 = orch.handle_turn(
        case.id,
        user_message="¿Cómo vamos con este expediente y qué me falta para cerrarlo?",
    )
    assert t2.intent == UserIntent.STATUS_AND_NEXT_STEPS.value
    assert "FilingCasuistryAgent" in t2.agents_invoked
    assert "TechnicalCalcAgent" not in t2.agents_invoked
    assert "DocumentIntakeAgent" not in t2.agents_invoked
    assert "Siguiente paso:" in t2.reply_markdown
    assert "EXPEDIENTE ACTIVO:" not in t2.reply_markdown
    assert "Progreso:" not in t2.reply_markdown

    # Turno 3: consulta normativa -> activa solo JurisdictionPolicyAgent (+ Orchestrator)
    t3 = orch.handle_turn(
        case.id,
        user_message="¿Qué normativa y reglas municipales aplican en Barcelona sobre amianto o cédula?",
    )
    assert t3.intent == UserIntent.NORMATIVE_INQUIRY.value
    assert "JurisdictionPolicyAgent" in t3.agents_invoked
    assert "TechnicalCalcAgent" not in t3.agents_invoked
    assert "FilingCasuistryAgent" not in t3.agents_invoked
    assert "Normativa clave aplicable" in t3.reply_markdown
    assert "Siguiente paso:" in t3.reply_markdown

    # Turno 4: consulta técnica -> activa TechnicalCalcAgent
    t4 = orch.handle_turn(
        case.id,
        user_message="¿Qué calificación energética estimada tiene y qué medidas de mejora recomiendas?",
    )
    assert t4.intent == UserIntent.TECHNICAL_CALC_AND_MEASURES.value
    assert "TechnicalCalcAgent" in t4.agents_invoked
    assert "FilingCasuistryAgent" not in t4.agents_invoked
    assert "Mejoras sugeridas" in t4.reply_markdown
    assert "Siguiente paso:" in t4.reply_markdown

    # Turno 5: consulta de auditoría -> activa ConsistencyAuditorAgent
    t5 = orch.handle_turn(
        case.id,
        user_message="¿Hay contradicciones o errores de coherencia en este expediente?",
    )
    assert t5.intent == UserIntent.AUDIT_AND_CONSISTENCY.value
    assert "ConsistencyAuditorAgent" in t5.agents_invoked
    assert "TechnicalCalcAgent" not in t5.agents_invoked

    # Turno 6: consulta de registro ICAEN -> activa FilingCasuistryAgent
    t6 = orch.handle_turn(
        case.id,
        user_message="¿Qué falta para presentar el registro en el ICAEN y la firma electrónica?",
    )
    assert t6.intent == UserIntent.FILING_AND_REGISTRATION.value
    assert "FilingCasuistryAgent" in t6.agents_invoked
    assert "TechnicalCalcAgent" not in t6.agents_invoked

    # Turno 7: solicitud explícita de pago de tasa -> activa FilingCasuistryAgent + PaymentProcedureService
    t7 = orch.handle_turn(
        case.id,
        user_message="Quiero pagar la tasa ICAEN, inicia el pago por favor.",
    )
    assert t7.intent == UserIntent.PAYMENT_AND_FEES.value
    assert "FilingCasuistryAgent" in t7.agents_invoked
    assert "PaymentProcedureService" in t7.agents_invoked
    exp = orch.store.get(case.id)
    assert exp is not None
    assert any(p.codigo == "TASA_ICAEN" for p in exp.tramites_pago)


def test_llm_receives_full_case_context_and_intent(tmp_path: Path) -> None:
    captured_calls: list[dict[str, Any]] = []

    class SpyGeminiClient(GeminiClient):
        def __init__(self) -> None:
            super().__init__(api_key="", enable_llm=False)
            self.enabled = True

        def generate_text(
            self,
            system_prompt: str,
            user_prompt: str,
            *,
            model: Optional[str] = None,
            agent_name: Optional[str] = None,
            complex_context: bool = False,
            max_output_tokens: int = 600,
        ) -> Optional[str]:
            captured_calls.append(
                {
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                    "agent_name": agent_name,
                }
            )
            return "Respuesta sintetizada con contexto completo del expediente."

    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    spy_llm = SpyGeminiClient()
    orch = CaseOrchestratorAgent(store=store, llm_client=spy_llm)
    case = orch.create_case(titulo="Piso Gràcia", ccaa="ES-CT", municipio="Barcelona")

    out = orch.handle_turn(
        case.id,
        user_message="¿En qué fase está este expediente y qué tengo que hacer ahora?",
    )
    assert out.intent == UserIntent.STATUS_AND_NEXT_STEPS.value
    assert len(captured_calls) >= 1
    synth_call = captured_calls[-1]
    assert "CONTEXTO DEL EXPEDIENTE ACTIVO:" in synth_call["user_prompt"]
    assert case.id in synth_call["user_prompt"]
    assert "Piso Gràcia" in synth_call["user_prompt"]
    assert "INTENCIÓN INTERPRETADA: consulta_estado_y_pasos" in synth_call["user_prompt"]
    assert "AGENTES ACTIVADOS:" in synth_call["user_prompt"]


def test_web_api_exposes_context_internally_without_showing_it_in_chat(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "web_data", enable_llm=False)
    client = TestClient(app)

    r_create = client.post(
        "/cases",
        data={"titulo": "Carrer Roselló 99", "ccaa": "ES-CT", "municipio": "Barcelona", "persona_rol": "tecnico"},
        headers={"HX-Request": "true"},
    )
    assert r_create.status_code == 200
    assert "chat-case-context" not in r_create.text
    assert "Contexto activo:" not in r_create.text

    cases = client.get("/api/cases").json()
    target = next(c for c in cases if c["titulo"] == "Carrer Roselló 99")

    r_ctx = client.get(f"/api/cases/{target['id']}/context")
    assert r_ctx.status_code == 200
    payload = r_ctx.json()
    assert payload["expediente_id"] == target["id"]
    assert payload["persona_rol"] == "tecnico"
    assert payload["fase_actual"]["code"] == "F1_ALTA_CLASIFICACION"
    assert "EXPEDIENTE ACTIVO:" in payload["prompt_text"]

    # Al seleccionar el expediente, el chat permanece limpio sin mostrar el contexto interno
    r_sel = client.get(f"/cases/{target['id']}/select")
    assert r_sel.status_code == 200
    assert "chat-case-context" not in r_sel.text
    assert "Contexto activo:" not in r_sel.text


def test_single_orchestrator_chat_channel_and_isolated_conversation_contexts(tmp_path: Path) -> None:
    orch = _make_orchestrator(tmp_path)
    case_a = orch.create_case(titulo="Conversación A", ccaa="ES-CT", municipio="Barcelona")
    case_b = orch.create_case(titulo="Conversación B", ccaa="ES-CT", municipio="Barcelona")

    # Turnos en A: cada turno debe añadir exactamente 1 mensaje de asistente del orquestador
    for msg in (
        "Quiero el CEE para vender un piso en Carrer Balmes 120, Barcelona.",
        "La superficie útil es de 90 m2.",
        "Quiero pagar la tasa ICAEN, inicia el pago.",
    ):
        before = len([m for m in orch.store.get(case_a.id).mensajes if m.role == "assistant"])  # type: ignore[union-attr]
        orch.handle_turn(case_a.id, user_message=msg)
        after_msgs = [m for m in orch.store.get(case_a.id).mensajes if m.role == "assistant"]  # type: ignore[union-attr]
        assert len(after_msgs) == before + 1
        assert "CaseOrchestratorAgent" in after_msgs[-1].agents_invoked

    # Turno en B: conversación completamente separada
    orch.handle_turn(case_b.id, user_message="Necesito CEE para alquiler en Carrer Muntaner 50.")

    ctx_a = orch.get_case_context(case_a.id, trigger_event="chat_turn")
    ctx_b = orch.get_case_context(case_b.id, trigger_event="chat_turn")

    prompt_a = ctx_a.to_prompt_text()
    prompt_b = ctx_b.to_prompt_text()

    # El contexto de A contiene su historial completo y nada de B
    assert "Balmes 120" in prompt_a
    assert "90 m2" in prompt_a
    assert "Muntaner 50" not in prompt_a

    # El contexto de B contiene su historial y nada de A
    assert "Muntaner 50" in prompt_b
    assert "Balmes 120" not in prompt_b
    assert "90 m2" not in prompt_b
