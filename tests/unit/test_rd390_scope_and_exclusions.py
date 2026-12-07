"""Tests unitarios de ámbito Art. 3.1, exclusiones Art. 3.2 (NO_SUJETO_EXENTO), VUT y renovación RD 390/2021."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.llm.gemini_client import GeminiClient
from core.models.expediente import EstadoExpediente, EstadoFase, Expediente, FamiliaEdificacion
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.jurisdiction import JurisdictionPolicyAgent
from core.swarm.orchestrator import CaseOrchestratorAgent


@pytest.mark.parametrize(
    ("prompt", "expected_code", "needs_decl"),
    [
        (
            "Compro una casa vieja en Barcelona para demolición total el mes que viene.",
            "ART3_2_DEMOLICION_REFORMA_INTEGRAL",
            True,
        ),
        (
            "Necesito saber si una construcción provisional de obra con uso inferior a 2 años lleva CEE.",
            "ART3_2_PROVISIONAL_2_ANIOS",
            False,
        ),
        (
            "Tengo una nave industrial destinada a taller industrial sin zona residencial en Zaragoza.",
            "ART3_2_INDUSTRIAL_DEFENSA_AGRICOLA",
            False,
        ),
        (
            "Es un edificio aislado de 38 m2 útiles en una parcela rústica de Girona.",
            "ART3_2_AISLADO_MENOR_50M2",
            False,
        ),
        (
            "Inmueble declarado Bien de Interés Cultural (BIC) donde el CEE supone alteración inaceptable.",
            "ART3_2_BIC_PATRIMONIO_INACEPTABLE",
            False,
        ),
    ],
)
def test_art3_2_exclusions_finalize_case_as_no_sujeto_exento(
    tmp_path: Path, prompt: str, expected_code: str, needs_decl: bool
):
    store = SQLiteCaseStore(data_dir=tmp_path)
    orch = CaseOrchestratorAgent(store=store, llm_client=GeminiClient(enable_llm=False))
    case = orch.create_case(titulo="Test Exención")

    out = orch.handle_turn(case.id, user_message=prompt)
    exp = store.get(case.id)
    assert exp is not None
    assert out.estado_actual == EstadoExpediente.NO_SUJETO_EXENTO
    assert exp.estado == EstadoExpediente.NO_SUJETO_EXENTO
    assert exp.inmueble.exencion_rd390_codigo == expected_code
    assert exp.inmueble.requiere_declaracion_responsable_exencion is needs_decl
    assert all(f.status == EstadoFase.COMPLETADA for f in exp.fases)
    assert out.quick_actions == []


def test_flat_under_50m2_in_block_is_not_exempt():
    agent = JurisdictionPolicyAgent(llm_client=GeminiClient(enable_llm=False))
    exp = Expediente(titulo="Estudio 40m2 en bloque")
    exp.inmueble.superficie_util_m2 = 40.0
    exp.inmueble.posicion_en_bloque = "planta_intermedia"

    out = agent.run(exp, user_message="Quiero alquilar un piso de 40 m2 en bloque en Barcelona.")
    assert out.obligatorio is True
    assert exp.estado != EstadoExpediente.NO_SUJETO_EXENTO
    assert exp.familia == FamiliaEdificacion.A_VIVIENDA_EXISTENTE


def test_vut_and_renewal_and_cumulative_reform_threshold():
    agent = JurisdictionPolicyAgent(llm_client=GeminiClient(enable_llm=False))

    # 1. Vivienda de uso turístico (VUT) -> obligatoria Familia A
    exp_vut = Expediente(titulo="VUT Gràcia")
    out_vut = agent.run(exp_vut, user_message="Necesito CEE para un apartamento turístico (VUT) en Barcelona.")
    assert out_vut.obligatorio is True
    assert exp_vut.inmueble.es_vivienda_uso_turistico is True
    assert exp_vut.familia == FamiliaEdificacion.A_VIVIENDA_EXISTENTE

    # 2. Actualización/renovación de CEE existente
    exp_ren = Expediente(titulo="Renovación CEE")
    agent.run(
        exp_ren,
        user_message="Quiero actualizar certificado energético caducado ICAEN-2016-009912 de mi piso en alquiler en Barcelona.",
    )
    assert exp_ren.inmueble.tipo_tramite_cee == "actualizacion_renovacion"
    assert exp_ren.inmueble.codigo_registro_previo == "ICAEN-2016-009912"
    assert any("RD390-ACTUALIZACION" in a for a in exp_ren.alertas_municipales)

    # 3. Umbral acumulativo de ampliación (>10% Y >50 m2 útiles)
    exp_amp = Expediente(titulo="Ampliación")
    exp_amp.inmueble.porcentaje_ampliacion_superficie_volumen = 15.0
    exp_amp.inmueble.superficie_util_ampliada_m2 = 65.0
    out_amp = agent.run(exp_amp, user_message="Consulta en Barcelona.")
    assert out_amp.familia_detectada == FamiliaEdificacion.C_REFORMA_AMPLIACION
