"""Tests de las best practices del agente coordinador CEE:
1. Precedencia de fuentes, EstadoCampo e invalidación downstream.
2. Bandas de confianza (alta / media / baja) y regla anti-bucle.
3. Intención OUT_OF_SCOPE ($0, 0 agentes).
4. Validación sintáctica de rangos, inferencia por CP y diagnóstico de documentos ilegibles.
5. Integración Catálogo Central -> DataResolver.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from core.llm.gemini_client import GeminiClient
from core.models.expediente import (
    EstadoCampo,
    EstadoValidacionDoc,
    Expediente,
    source_precedence,
)
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.context_router import CaseIntentRouter, UserIntent, build_case_context
from core.swarm.data_resolver import CaseDataResolver
from core.swarm.document_intake import DocumentIntakeAgent
from core.swarm.orchestrator import CaseOrchestratorAgent
from core.tools.case_state_mapper import CaseStateMapperTool


def test_source_precedence_and_downstream_invalidation():
    assert source_precedence("hitl_technician") > source_precedence("chat_correction")
    assert source_precedence("chat_correction") > source_precedence("api:catastro_ovc")
    assert source_precedence("api:catastro_ovc") > source_precedence("chat_llm")
    assert source_precedence("chat_llm") > source_precedence("inferred:chat_llm")

    exp = Expediente()
    inm = exp.inmueble

    # Catastro fija año=1974 y RC
    inm.set_field_with_provenance("anio_construccion", 1974, source="api:catastro_ovc", confidence=0.95)
    inm.set_field_with_provenance("referencia_catastral", "8421501DF2882A0012XY", source="api:catastro_ovc", confidence=0.95)
    assert inm.anio_construccion == 1974
    assert inm.campos_provenance["anio_construccion"].status == EstadoCampo.VALIDADO

    # Una inferencia o chat genérico NO sobrescribe silenciosamente a Catastro
    conflict = inm.set_field_with_provenance("anio_construccion", 1985, source="chat_llm", confidence=0.80)
    assert conflict is not None
    assert inm.anio_construccion == 1974
    assert inm.campos_provenance["anio_construccion"].status == EstadoCampo.CONFLICTO

    # Una corrección explícita (force_override=True) SÍ actualiza
    inm.set_field_with_provenance("anio_construccion", 1976, source="chat_correction", confidence=0.92, force_override=True)
    assert inm.anio_construccion == 1976

    # Invalidación downstream al cambiar de finca: limpia campos derivados de api:catastro_*
    inm.set_field_with_provenance("superficie_construida_m2", 110.0, source="api:catastro_ovc", confidence=0.95)
    invalidated = inm.invalidate_catastro_derived_fields()
    assert "referencia_catastral" in invalidated
    assert "superficie_construida_m2" in invalidated
    assert inm.referencia_catastral is None
    assert inm.superficie_construida_m2 is None
    # anio_construccion vino de chat_correction, no de api:catastro, así que se conserva
    assert inm.anio_construccion == 1976


def test_confidence_bands_and_anti_loop_deferral(tmp_path: Path):
    class BandSpyLLM(GeminiClient):
        def __init__(self) -> None:
            super().__init__(api_key="", enable_llm=False)
            self.enabled = True

        def extract_chat_facts_json(
            self,
            user_message: str,
            *,
            context_text: str = "",
            last_assistant_message: str = "",
            model: Optional[str] = None,
            agent_name: str = "CaseOrchestratorAgent",
        ) -> Optional[dict[str, Any]]:
            if "piso en barcelona" in user_message.lower():
                return {
                    "motivo_solicitud": "alquiler",
                    "direccion": "Carrer Balmes 120, 3º 2ª",
                    "inferred_hypotheses": [
                        {"field": "uso_principal", "value": "Residencial", "confidence": 0.92, "reason": "vivienda"},
                        {
                            "field": "sistema_calefaccion",
                            "value": "Caldera individual de gas natural",
                            "confidence": 0.72,
                            "reason": "el año del edificio en Barcelona",
                        },
                        {"field": "orientacion", "value": "S", "confidence": 0.30, "reason": "suposición débil"},
                    ],
                }
            return {}

        def generate_text(self, *args: Any, **kwargs: Any) -> Optional[str]:
            return None

    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    orch = CaseOrchestratorAgent(store=store, llm_client=BandSpyLLM())
    case = orch.create_case(titulo="Test Bandas", ccaa="ES-CT", municipio="Barcelona")

    orch.handle_turn(case.id, user_message="Quiero certificar un piso en Barcelona en alquiler, Carrer Balmes 120 3º 2ª")
    exp = store.get(case.id)
    assert exp is not None
    # Alta (>=0.85): aplicada al estado
    assert exp.inmueble.uso_principal == "Residencial"
    # Baja (<0.55): descartada
    assert exp.inmueble.orientacion is None
    # Media (0.55-0.84): propuesta cerrada en pending_field_requests
    cal_reqs = [r for r in exp.pending_field_requests if r.field_name == "sistema_calefaccion"]
    assert len(cal_reqs) == 1
    assert cal_reqs[0].awaiting_approval is True
    assert cal_reqs[0].proposed_value == "Caldera individual de gas natural"

    # Anti-bucle: diferir cuando el usuario dice "no lo sé ahora"
    resolver = CaseDataResolver()
    exp2 = Expediente()
    resolver.compute_pending_field_requests(exp2, mandatory_fields=["referencia_catastral", "superficie_util_m2", "titular_nombre"])
    first_before = exp2.pending_field_requests[0].field_name
    resolver.capture_pending_answer(exp2, user_message="no lo sé ahora mismo", already_extracted_fields=set())
    resolver.compute_pending_field_requests(exp2, mandatory_fields=["referencia_catastral", "superficie_util_m2", "titular_nombre"])
    assert exp2.pending_field_requests[0].field_name != first_before
    deferred_item = next(r for r in exp2.pending_field_requests if r.field_name == first_before)
    assert deferred_item.deferred is True


def test_out_of_scope_intent_zero_agents(tmp_path: Path):
    router = CaseIntentRouter()
    exp = Expediente()
    ctx = build_case_context(exp)
    decision = router.interpret(ctx, user_message="¿Puedes ayudarme a hacer la declaración de la renta?")
    assert decision.intent == UserIntent.OUT_OF_SCOPE
    assert decision.target_agents == []
    assert decision.full_pipeline is False

    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    orch = CaseOrchestratorAgent(store=store, llm_client=GeminiClient(enable_llm=False))
    case = orch.create_case(titulo="Test OOS")
    out = orch.handle_turn(case.id, user_message="Redáctame un contrato de arras o hazme un chiste")
    assert out.intent == UserIntent.OUT_OF_SCOPE.value
    assert "fuera de mi ámbito" in out.reply_markdown.lower()
    assert out.agents_invoked == ["CaseOrchestratorAgent"]


def test_input_range_validation_cp_inference_and_unreadable_doc(tmp_path: Path):
    exp = Expediente()
    exp.inmueble.municipio = ""
    exp.inmueble.ccaa = ""
    mapper = CaseStateMapperTool()
    res = mapper.apply(
        exp,
        extracted_fields={
            "superficie_util_m2": 2.0,       # fuera de rango
            "anio_construccion": 1492,       # fuera de rango
            "codigo_postal": "08029",        # válido -> infiere ES-CT / Barcelona
        },
        source_label="chat",
    )
    assert exp.inmueble.superficie_util_m2 is None
    assert exp.inmueble.anio_construccion is None
    assert len(res.rejected_fields) == 2
    assert exp.inmueble.codigo_postal == "08029"
    assert exp.inmueble.ccaa == "ES-CT"
    assert exp.inmueble.municipio == "Barcelona"

    # Documento vacío / ilegible -> INCOMPLETO con alternativa accionable
    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    intake_agent = DocumentIntakeAgent(llm_client=GeminiClient(enable_llm=False), store=store)
    out = intake_agent.ingest(
        exp,
        filename="placa_caldera_borrosa.jpg",
        content_bytes=b"",
        mime_type="image/jpeg",
    )
    assert out.documento.validation_status == EstadoValidacionDoc.INCOMPLETO
    assert any("foto más nítida" in n or "borrosa" in n for n in out.documento.notes)


def test_data_resolver_uses_catalog_required_fields():
    exp = Expediente(tipo_certificado="CEE_EXISTENTE")
    resolver = CaseDataResolver()
    reqs, _ = resolver.compute_pending_field_requests(
        exp,
        mandatory_fields=["direccion"],
        tipo_certificado="CEE_EXISTENTE",
    )
    field_names = {r.field_name for r in reqs}
    assert "direccion" in field_names
    assert "referencia_catastral" in field_names
    assert "superficie_util_m2" in field_names
