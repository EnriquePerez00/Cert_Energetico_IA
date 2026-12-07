"""Tests de enrutamiento de modelos LLM por agente (LiteLLM) y extracción híbrida + Catastro autónomo."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi.testclient import TestClient

from connectors.admins.catastro_client import CatastroApiClient
from core.llm.gemini_client import GeminiClient, _normalize_litellm_base_url
from core.llm.model_router import ModelRouter
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from web.app import create_app


def test_default_cost_optimized_model_matrix():
    router = ModelRouter()

    assert router.get_profile("CaseOrchestratorAgent").model_id == "gemini-3.8-flash"
    assert router.get_profile("CaseOrchestratorAgent", complex_context=True).model_id == "gpt-5-mini"
    assert router.get_profile("JurisdictionPolicyAgent").model_id == "gemini-3.1-flash-lite"
    assert router.get_profile("JurisdictionPolicyAgent").execution_mode == "deterministic_first"
    assert router.get_profile("DocumentIntakeAgent").model_id == "gemini-3.8-flash"
    assert router.get_profile("DocumentIntakeAgent").execution_mode == "llm_multimodal"
    assert router.get_profile("ConsistencyAuditorAgent").model_id == "gpt-5-mini"
    assert router.get_profile("ConsistencyAuditorAgent").execution_mode == "deterministic_first"
    assert router.get_profile("TechnicalCalcAgent").model_id == "gpt-5-mini"
    assert router.get_profile("FilingCasuistryAgent").model_id == "gemini-3.1-flash-lite"
    assert router.get_profile("FilingCasuistryAgent").execution_mode == "deterministic_only"
    assert router.get_profile("FilingCasuistryAgent").cost_tier == "zero"


def test_dynamic_proxy_model_discovery_picks_best_available():
    router = ModelRouter()
    # Si el proxy no tiene gemini-3.8-flash ni gpt-5-mini, cae automáticamente al siguiente óptimo disponible
    router.refresh_available_models(["gemini-3.5-flash", "gpt-4.1-mini", "claude-haiku-5-5"])

    assert router.get_profile("CaseOrchestratorAgent").model_id == "gemini-3.5-flash"
    assert router.get_profile("CaseOrchestratorAgent").resolved_from_proxy is True
    assert router.get_profile("CaseOrchestratorAgent", complex_context=True).model_id == "gpt-4.1-mini"
    assert router.get_profile("DocumentIntakeAgent").model_id == "gemini-3.5-flash"
    assert router.get_profile("TechnicalCalcAgent").model_id == "gpt-4.1-mini"
    assert router.get_profile("FilingCasuistryAgent").model_id == "claude-haiku-5-5"
    summary = router.get_discovery_summary()
    assert summary["available_models_count"] == 3
    assert summary["last_refreshed_at"] is not None


def test_env_override_per_agent(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_TECHNICAL", "claude-haiku-4-5")
    monkeypatch.setenv("GEMINI_MODEL_AUDITOR", "gemini-3.5-flash")
    router = ModelRouter()
    assert router.get_profile("TechnicalCalcAgent").model_id == "claude-haiku-4-5"
    assert router.get_profile("ConsistencyAuditorAgent").model_id == "gemini-3.5-flash"
    assert router.get_profile("CaseOrchestratorAgent").model_id == "gemini-3.8-flash"


def test_litellm_base_url_normalization():
    assert _normalize_litellm_base_url("http://localhost:6655") == "http://localhost:6655/litellm/v1"
    assert _normalize_litellm_base_url("http://localhost:6655/litellm") == "http://localhost:6655/litellm/v1"
    assert _normalize_litellm_base_url("http://localhost:6655/litellm/v1/") == "http://localhost:6655/litellm/v1"


def test_traces_record_model_and_escalation(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    llm = GeminiClient(enable_llm=False)
    orch = CaseOrchestratorAgent(store=store, llm_client=llm)

    case = orch.create_case(titulo="Test Routing")

    # Turno rutinario -> Orchestrator asigna gemini-3.8-flash
    orch.handle_turn(case.id, user_message="Piso en alquiler en Carrer Balmes 10, Barcelona, 80 m2, año 1990.")
    exp = store.get(case.id)
    assert exp is not None
    synth_traces = [t for t in exp.trazas_agentes if t.action == "synthesize_turn"]
    assert synth_traces[-1].details["model_assigned"] == "gemini-3.8-flash"
    assert synth_traces[-1].details["complex_context"] is False

    # Turno complejo (2 adjuntos + contradicción crítica de superficie) -> escala a gpt-5-mini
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
    assert synth_traces[-1].details["model_assigned"] == "gpt-5-mini"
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
    assert by_name["CaseOrchestratorAgent"]["model_id"] == "gemini-3.8-flash"
    assert by_name["DocumentIntakeAgent"]["model_id"] == "gemini-3.8-flash"
    assert "available_models_count" in payload


def test_hybrid_llm_extraction_skips_short_messages_and_uses_llm_for_long_messages(tmp_path: Path):
    extraction_calls: list[str] = []

    class SpyLLM(GeminiClient):
        def __init__(self) -> None:
            super().__init__(api_key="", enable_llm=False)
            self.enabled = True

        def extract_chat_facts_json(
            self,
            user_message: str,
            *,
            context_text: str = "",
            model: Optional[str] = None,
            agent_name: str = "CaseOrchestratorAgent",
        ) -> Optional[dict[str, Any]]:
            extraction_calls.append(user_message)
            return {
                "motivo_solicitud": "reforma",
                "direccion": "Balmes 120",
                "escalera_piso_puerta": "3º 2ª",
                "municipio": "Barcelona",
                "titular_nombre": "Carlos Vega",
            }

        def generate_text(self, *args: Any, **kwargs: Any) -> Optional[str]:
            return None

    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    orch = CaseOrchestratorAgent(store=store, llm_client=SpyLLM())
    case = orch.create_case(titulo="Nuevo expediente CEE")

    # Mensaje muy corto -> usa solo regex ($0), NO llama a extract_chat_facts_json
    assert orch._should_use_llm_for_chat_extraction("82") is False
    assert orch._should_use_llm_for_chat_extraction("Sí, confirmo") is False
    assert orch._should_use_llm_for_chat_extraction("1234567DF3813G0001AB") is False

    # Mensaje largo y natural -> activa extracción híbrida LLM
    long_msg = "Hola, necesito tramitar una reforma integral en Balmes 120 3º 2ª de Barcelona a nombre de Carlos Vega."
    assert orch._should_use_llm_for_chat_extraction(long_msg) is True

    orch.handle_turn(case.id, user_message=long_msg)
    assert len(extraction_calls) == 1
    exp = store.get(case.id)
    assert exp is not None
    assert exp.inmueble.motivo_solicitud == "reforma"
    assert exp.inmueble.direccion == "Balmes 120"
    assert exp.inmueble.escalera_piso_puerta == "3º 2ª"
    assert exp.inmueble.titular_nombre == "Carlos Vega"
    # No debe volver a pedir ni motivo_solicitud ni direccion ni titular_nombre
    pending_names = [r.field_name for r in exp.pending_field_requests]
    assert "motivo_solicitud" not in pending_names
    assert "direccion" not in pending_names
    assert "titular_nombre" not in pending_names


def test_autonomous_catastro_dnploc_resolves_rc_and_disambiguates_floor_door(tmp_path: Path):
    def mock_catastro_handler(request: httpx.Request) -> httpx.Response:
        if "Consulta_DNPLOC" in str(request.url):
            payload = {
                "consulta_dnplocResult": {
                    "lrcdnp": {
                        "rcdnp": [
                            {
                                "rc": {"pc1": "1234567", "pc2": "DF3813E", "car": "0001", "cc1": "A", "cc2": "B"},
                                "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "1", "pt": "02", "pu": "01"}}}}},
                            },
                            {
                                "rc": {"pc1": "1234567", "pc2": "DF3813E", "car": "0002", "cc1": "C", "cc2": "D"},
                                "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "1", "pt": "03", "pu": "02"}}}}},
                            },
                        ]
                    }
                }
            }
            return httpx.Response(200, json=payload)
        if "Consulta_DNPRC" in str(request.url):
            payload = {
                "consulta_dnprcResult": {
                    "bico": {
                        "bi": {
                            "idbi": {"rc": {"pc1": "1234567", "pc2": "DF3813E", "car": "0002", "cc1": "C", "cc2": "D"}},
                            "debi": {"luso": "Residencial", "sfc": "94", "ant": "1974"},
                            "ldt": "CL BALMES 120 Es:1 Pl:03 Pt:02",
                        }
                    }
                }
            }
            return httpx.Response(200, json=payload)
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_catastro_handler)
    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    orch = CaseOrchestratorAgent(store=store, llm_client=GeminiClient(enable_llm=False))
    orch.document_agent.catastro_tool.allow_network = True
    orch.document_agent.catastro_tool.api_client = CatastroApiClient(transport=transport)

    # Caso 1: edificio plurifamiliar sin planta/puerta -> pide planta y puerta en vez de RC de 20 caracteres
    c1 = orch.create_case(titulo="Nuevo expediente CEE", ccaa="ES-CT", municipio="Barcelona")
    orch.handle_turn(c1.id, user_message="Quiero sacar el CEE para alquilar un piso en Carrer Balmes 120, Barcelona.")
    exp1 = store.get(c1.id)
    assert exp1 is not None
    pending_names_1 = [r.field_name for r in exp1.pending_field_requests]
    assert pending_names_1[0] == "escalera_piso_puerta"
    assert "referencia_catastral" not in pending_names_1

    # Turno siguiente: el usuario responde "3º 2ª" -> resuelve RC automáticamente y enriquece año/superficie
    orch.handle_turn(c1.id, user_message="3º 2ª")
    exp1_after = store.get(c1.id)
    assert exp1_after is not None
    assert exp1_after.inmueble.referencia_catastral == "1234567DF3813E0002CD"
    assert exp1_after.inmueble.anio_construccion == 1974
    assert exp1_after.inmueble.superficie_construida_m2 == 94.0
    pending_names_after = [r.field_name for r in exp1_after.pending_field_requests]
    assert "referencia_catastral" not in pending_names_after
    assert "anio_construccion" not in pending_names_after


def test_llm_first_address_correction_no_auditor_loop(tmp_path: Path):
    """Corregir la dirección en el chat vía LLM-first no debe disparar AUD-ADDR-MISMATCH ni pedir reconfirmación."""

    class CorrectionSpyLLM(GeminiClient):
        def __init__(self) -> None:
            super().__init__(api_key="", enable_llm=False)
            self.enabled = True

        def extract_chat_facts_json(
            self,
            user_message: str,
            *,
            context_text: str = "",
            model: Optional[str] = None,
            agent_name: str = "CaseOrchestratorAgent",
        ) -> Optional[dict[str, Any]]:
            low = user_message.lower()
            if "13-15" in low:
                return {
                    "direccion": "Avenida Roma 13-15, escalera B, 3º 1ª",
                    "escalera_piso_puerta": "Esc. B, 3º 1ª",
                    "direccion_componentes": {
                        "sigla": "AV",
                        "calle": "ROMA",
                        "numero": "13-15",
                        "escalera": "B",
                        "planta": "03",
                        "puerta": "01",
                    },
                    "is_correction": True,
                }
            if "roma 10" in low:
                return {
                    "motivo_solicitud": "alquiler",
                    "direccion": "Avenida Roma 10",
                    "municipio": "Barcelona",
                }
            return {}

        def generate_text(self, *args: Any, **kwargs: Any) -> Optional[str]:
            return None

    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    orch = CaseOrchestratorAgent(store=store, llm_client=CorrectionSpyLLM())
    case = orch.create_case(titulo="Nuevo expediente CEE")

    orch.handle_turn(case.id, user_message="Quiero certificar un piso en alquiler en Avenida Roma 10, Barcelona.")
    orch.handle_turn(case.id, user_message="es avenida roma 13-15 escalera B 3-1, cambia direccion")
    orch.handle_turn(case.id, user_message="me confirmas es esta la referencia catastral que tienes ? 8516509DF2881F0086HE")

    exp = store.get(case.id)
    assert exp is not None
    assert exp.inmueble.direccion == "Avenida Roma 13-15, escalera B, 3º 1ª"
    assert exp.inmueble.direccion_componentes["escalera"] == "B"
    assert exp.inmueble.referencia_catastral == "8516509DF2881F0086HE"
    assert exp.campos_requieren_confirmacion == []
    assert not any(h.id == "AUD-ADDR-MISMATCH" and h.status == "abierto" for h in exp.hallazgos_auditoria)


def test_catastro_dnploc_range_portal_and_escalera_disambiguation(tmp_path: Path):
    """Prueba hipótesis de portal compuesto (13-15 -> 13), filtro por escalera y sugerencia de candidatos."""
    queried_numbers: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if "Consulta_DNPLOC" in str(request.url):
            num = request.url.params.get("Numero", "")
            queried_numbers.append(num)
            if num == "13-15":
                return httpx.Response(
                    200,
                    json={"consulta_dnplocResult": {"lerr": {"err": {"cod": "43", "des": "EL NUMERO NO EXISTE"}}}},
                )
            if num == "13":
                return httpx.Response(
                    200,
                    json={
                        "consulta_dnplocResult": {
                            "lrcdnp": {
                                "rcdnp": [
                                    {
                                        "rc": {"pc1": "8516509", "pc2": "DF2881F", "car": "0085", "cc1": "A", "cc2": "B"},
                                        "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "A", "pt": "03", "pu": "01"}}}}},
                                    },
                                    {
                                        "rc": {"pc1": "8516509", "pc2": "DF2881F", "car": "0086", "cc1": "H", "cc2": "E"},
                                        "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "B", "pt": "03", "pu": "01"}}}}},
                                    },
                                ]
                            }
                        }
                    },
                )
        return httpx.Response(404)

    from core.tools.catastro_enrichment import CatastroEnrichmentTool
    from core.models.expediente import Expediente

    tool = CatastroEnrichmentTool(
        allow_network=True,
        api_client=CatastroApiClient(transport=httpx.MockTransport(mock_handler)),
    )

    # 1. Con escalera B -> desambigua automáticamente a 8516509DF2881F0086HE
    exp1 = Expediente()
    exp1.inmueble.municipio = "Barcelona"
    exp1.inmueble.direccion = "Avenida Roma 13-15, escalera B, 3º 1ª"
    exp1.inmueble.direccion_componentes = {
        "sigla": "AV",
        "calle": "ROMA",
        "numero": "13-15",
        "escalera": "B",
        "planta": "03",
        "puerta": "01",
    }
    res1 = tool.resolve_rc_from_address(exp1)
    assert res1.success is True
    assert res1.referencia_catastral == "8516509DF2881F0086HE"
    assert "13-15" in queried_numbers and "13" in queried_numbers

    # 2. Sin escalera -> devuelve las 2 opciones concretas para que el usuario elija
    exp2 = Expediente()
    exp2.inmueble.municipio = "Barcelona"
    exp2.inmueble.direccion = "Avenida Roma 13, 3-1"
    res2 = tool.resolve_rc_from_address(exp2)
    assert res2.success is False
    assert res2.source_mode == "dnploc_ambiguous"
    assert res2.clarification_hint is not None
    assert "8516509DF2881F0085AB" in res2.clarification_hint
    assert "8516509DF2881F0086HE" in res2.clarification_hint


def test_intent_router_uses_llm_first_when_enabled():
    """Cuando el LLM está habilitado, CaseIntentRouter clasifica por LLM antes que por regex."""
    from core.swarm.context_router import CaseIntentRouter, UserIntent, build_case_context
    from core.models.expediente import Expediente

    class IntentSpyLLM(GeminiClient):
        def __init__(self) -> None:
            super().__init__(api_key="", enable_llm=False)
            self.enabled = True
            self.called = False

        def generate_text(self, *args: Any, **kwargs: Any) -> Optional[str]:
            self.called = True
            return json.dumps({
                "intent": UserIntent.NORMATIVE_INQUIRY.value,
                "target_agents": ["JurisdictionPolicyAgent"],
                "full_pipeline": False,
                "rationale": "Consulta normativa clasificada por LLM.",
            })

    spy = IntentSpyLLM()
    router = CaseIntentRouter()
    exp = Expediente()
    ctx = build_case_context(exp)
    decision = router.interpret(ctx, user_message="¿Cómo vamos con este expediente?", llm_client=spy)

    assert spy.called is True
    assert decision.llm_used is True
    assert decision.intent == UserIntent.NORMATIVE_INQUIRY


def test_catastro_consulta_via_and_staircase_izq_matching():
    """Si el usuario omite 'Avenida' (ej. 'josep tarradellas 97-101, esc izq, 5-2'), ConsultaVia descubre AV y resuelve Esc. I."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "ObtenerCallejero" in url:
            return httpx.Response(
                200,
                json={
                    "consulta_callejeroResult": {
                        "callejero": {
                            "calle": [{"dir": {"tv": "AV", "nv": "JOSEP TARRADELLAS"}}]
                        }
                    }
                },
            )
        if "Consulta_DNPLOC" in url:
            sigla = request.url.params.get("Sigla", "")
            num = request.url.params.get("Numero", "")
            if sigla == "AV" and num == "97":
                return httpx.Response(
                    200,
                    json={
                        "consulta_dnplocResult": {
                            "lrcdnp": {
                                "rcdnp": [
                                    {
                                        "rc": {"pc1": "8421501", "pc2": "DF2882A", "car": "0012", "cc1": "X", "cc2": "Y"},
                                        "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "1", "pt": "05", "pu": "02"}}}}},
                                    },
                                    {
                                        "rc": {"pc1": "8421501", "pc2": "DF2882A", "car": "0013", "cc1": "Z", "cc2": "W"},
                                        "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "D", "pt": "05", "pu": "02"}}}}},
                                    },
                                ]
                            }
                        }
                    },
                )
            return httpx.Response(
                200,
                json={"consulta_dnplocResult": {"lerr": {"err": {"cod": "43", "des": "EL NUMERO NO EXISTE"}}}},
            )
        return httpx.Response(404)

    from core.tools.catastro_enrichment import CatastroEnrichmentTool
    from core.models.expediente import Expediente

    tool = CatastroEnrichmentTool(
        allow_network=True,
        api_client=CatastroApiClient(transport=httpx.MockTransport(mock_handler)),
    )
    exp = Expediente()
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.direccion = "josep tarradellas 97-101, esc izq, 5-2"
    exp.inmueble.direccion_componentes = {
        "sigla": "CL",
        "calle": "JOSEP TARRADELLAS",
        "numero": "97-101",
        "escalera": "IZQ",
        "planta": "05",
        "puerta": "02",
    }
    res = tool.resolve_rc_from_address(exp)
    assert res.success is True
    assert res.referencia_catastral == "8421501DF2882A0012XY"


def test_partial_portal_correction_preserves_floor_door_and_context_exposes_phases(tmp_path: Path):
    """Corregir solo el portal ('es el 97') NO borra escalera/planta/puerta y el contexto expone fases y unidad."""
    from core.swarm.context_router import build_case_context

    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    orch = CaseOrchestratorAgent(store=store, llm_client=GeminiClient(enable_llm=False))
    case = orch.create_case(titulo="Nuevo expediente CEE", ccaa="ES-CT", municipio="Barcelona")

    # Simular que ya tenemos dirección con escalera, planta, puerta y CP
    exp = store.get(case.id)
    assert exp is not None
    orch.document_agent.mapper_tool.apply(
        exp,
        extracted_fields={
            "direccion": "Josep Tarradellas 97-101, esc izq, 5-2",
            "escalera_piso_puerta": "Esc. Izq., 5º 2ª",
            "codigo_postal": "08029",
            "direccion_componentes": {
                "sigla": "AV",
                "calle": "JOSEP TARRADELLAS",
                "numero": "97-101",
                "escalera": "IZQ",
                "planta": "05",
                "puerta": "02",
            },
        },
        source_label="chat",
    )
    store.save(exp)

    # El usuario responde solo "es el 97"
    orch.handle_turn(case.id, user_message="es el 97")
    exp_after = store.get(case.id)
    assert exp_after is not None
    assert exp_after.inmueble.direccion_componentes["numero"] == "97"
    assert exp_after.inmueble.direccion_componentes["escalera"] == "IZQ"
    assert exp_after.inmueble.direccion_componentes["planta"] == "05"
    assert exp_after.inmueble.direccion_componentes["puerta"] == "02"
    assert exp_after.inmueble.escalera_piso_puerta == "Esc. Izq., 5º 2ª"
    assert exp_after.inmueble.codigo_postal == "08029"

    ctx_text = build_case_context(exp_after).to_prompt_text()
    assert "Mapa end-to-end de fases:" in ctx_text
    assert "08029" in ctx_text
    assert "Esc. Izq., 5º 2ª" in ctx_text


def test_google_maps_geocoder_normalization():
    """GoogleMapsGeocodingClient normaliza calle/sigla/CP/coordenadas cuando hay API key."""
    from connectors.admins.google_maps_client import GoogleMapsGeocodingClient

    def gmaps_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "OK",
                "results": [
                    {
                        "formatted_address": "Av. de Josep Tarradellas, 97, 08029 Barcelona, España",
                        "address_components": [
                            {"long_name": "97", "types": ["street_number"]},
                            {"long_name": "Avinguda de Josep Tarradellas", "types": ["route"]},
                            {"long_name": "Barcelona", "types": ["locality"]},
                            {"long_name": "Barcelona", "types": ["administrative_area_level_2"]},
                            {"long_name": "08029", "types": ["postal_code"]},
                        ],
                        "geometry": {
                            "location": {"lat": 41.3879, "lng": 2.1421},
                            "location_type": "ROOFTOP",
                        },
                    }
                ],
            },
        )

    client = GoogleMapsGeocodingClient(api_key="fake-key", transport=httpx.MockTransport(gmaps_handler))
    norm = client.normalize_address("josep tarradellas 97", municipio="Barcelona")
    assert norm is not None
    assert norm.sigla == "AV"
    assert norm.calle == "Josep Tarradellas"
    assert norm.codigo_postal == "08029"


def test_precedence_chat_over_document_and_product_rejection():
    """Validar que chat > doc en precedencia y se rechacen datos derivados de productos."""
    from core.models.expediente import Expediente, TipoDocumento, Documento, EstadoValidacionDoc, source_precedence
    from core.tools.case_state_mapper import CaseStateMapperTool, _is_product_derived_value, _is_official_document_type

    # 1. Validar precedencia
    assert source_precedence("chat:user") == 75, "Chat debe ser 75"
    assert source_precedence("doc:otro") == 70, "Doc genérico debe ser 70"
    assert source_precedence("chat") == 75, "Chat debe superar doc (75 > 70)"
    assert source_precedence("api:catastro") == 80, "API catastro debe ser 80"

    # 2. Validar rechazo de derivación de producto
    assert _is_product_derived_value("3-4 zonas") is True, "Con palabra 'zonas' debe detectarse"
    assert _is_product_derived_value("5-10 kg") is True, "Con 'kg' debe detectarse"
    assert _is_product_derived_value("3-4") is False, "Solo número sin unidad puede ser dirección"
    assert _is_product_derived_value("5º 2ª") is False, "Planta/puerta formal no es producto"
    assert _is_product_derived_value("Esc. B, 5-2") is False, "Dirección formal no es producto"

    # 3. Validar tipología de documento oficial
    assert _is_official_document_type("doc:catastro:filename") is True
    assert _is_official_document_type("doc:otro:filename") is False
    assert _is_official_document_type("doc:factura:filename") is False

    # 4. Test mapper: rechaza escalera_piso_puerta del Excel cuando hay dato del chat
    mapper = CaseStateMapperTool()
    
    # Crear expediente con escalera_piso_puerta del chat
    exp = Expediente(titulo="Josep Tarradellas 97, Esc. Izq., 5º 2ª")
    exp.inmueble.escalera_piso_puerta = "5º 2ª"  # Del chat del usuario
    
    # Intentar aplicar escalera_piso_puerta del Excel (derivado de "3-4 zonas" del equipamiento)
    extracted = {"escalera_piso_puerta": "3-4 zonas"}  # Texto real del Excel
    result = mapper.apply(
        exp,
        extracted_fields=extracted,
        source_label="doc:otro:Equipamiento.xlsx",
        confidence=0.8,
    )
    
    # Validar que fue rechazado por ser derivado de producto
    rejected_fields = [r["field"] for r in result.rejected_fields]
    assert "escalera_piso_puerta" in rejected_fields, f"Debe rechazar escalera_piso_puerta derivada de producto; rejected={rejected_fields}"
    
    # Validar que el dato del chat se mantiene
    assert exp.inmueble.escalera_piso_puerta == "5º 2ª", "Debe mantener dato del chat"

    # 5. Test mapper: rechaza topónimo sin número
    exp2 = Expediente(titulo="Josep Tarradellas 97")
    exp2.inmueble.direccion = "Josep Tarradellas 97, Barcelona"  # Con número (del chat)
    
    extracted2 = {"direccion": "Eixample, Barcelona"}  # Topónimo sin número
    result2 = mapper.apply(
        exp2,
        extracted_fields=extracted2,
        source_label="doc:plano:plano.pdf",
        confidence=0.8,
    )
    
    rejected_fields2 = [r["field"] for r in result2.rejected_fields]
    assert "direccion" in rejected_fields2, f"Debe rechazar topónimo; rejected={rejected_fields2}"
    assert "Josep Tarradellas 97" in exp2.inmueble.direccion, "Debe mantener dirección con número"
