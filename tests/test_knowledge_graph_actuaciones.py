"""Suite de tests para el Knowledge Graph (MOD-01 a MOD-12, 5 tipologías edificatorias y 4 bloqueos secuenciales)."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from core.llm.gemini_client import GeminiClient
from core.models.expediente import TipologiaEdificatoria
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from core.tools.knowledge_graph_tool import KnowledgeGraphQueryTool
from web.app import create_app


def _make_orchestrator(tmp_path: Path) -> CaseOrchestratorAgent:
    store = SQLiteCaseStore(data_dir=tmp_path / "kg_data")
    llm = GeminiClient(enable_llm=False)
    return CaseOrchestratorAgent(store=store, llm_client=llm)


def test_knowledge_graph_seeded_12_modules_and_5_typologies(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path / "kg_seed")
    stats = store.kg.get_graph_stats()

    assert stats["nodes_by_type"]["ActuationModule"] == 12
    assert stats["nodes_by_type"]["BuildingTypology"] == 5
    assert stats["nodes_by_type"]["SequentialGate"] == 4
    assert stats["total_nodes"] > 60
    assert stats["total_edges"] > 100

    modules = store.kg.list_modules()
    codes = [m["code"] for m in modules]
    assert codes == [f"MOD-{i:02d}" for i in range(1, 13)]


def test_typology_matrices_ex_ante_and_ex_post(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)

    # 1. Vivienda Unifamiliar Nueva -> MOD-01, MOD-03, MOD-04, MOD-07, MOD-10, MOD-11
    c_uni = orch.create_case(titulo="Unifamiliar Sant Cugat")
    orch.handle_turn(
        c_uni.id,
        user_message="Obra nueva de vivienda unifamiliar aislada en Sant Cugat, Barcelona, 240 m2, titular Marc Soler.",
    )
    exp_uni = orch.store.get(c_uni.id)
    assert exp_uni is not None
    assert exp_uni.tipologia_edificatoria == TipologiaEdificatoria.VIVIENDA_UNIFAMILIAR_NUEVA
    uni_mods = {m.module_code for m in exp_uni.modulos_actuacion}
    assert uni_mods == {"MOD-01", "MOD-03", "MOD-04", "MOD-07", "MOD-10", "MOD-11"}

    # 2. Vivienda Individual Reforma / Piso en bloque -> MOD-02, MOD-03, MOD-04, MOD-07, MOD-10
    c_piso = orch.create_case(titulo="Reforma Piso Gràcia")
    orch.handle_turn(
        c_piso.id,
        user_message="Reforma interior y alquiler de piso en Carrer Verdi 40, Barcelona, 75 m2, año 1975.",
    )
    exp_piso = orch.store.get(c_piso.id)
    assert exp_piso is not None
    assert exp_piso.tipologia_edificatoria == TipologiaEdificatoria.VIVIENDA_REFORMA_PISO
    piso_mods = {m.module_code for m in exp_piso.modulos_actuacion}
    assert piso_mods == {"MOD-02", "MOD-03", "MOD-04", "MOD-07", "MOD-10"}

    # 3. Bloque de Viviendas Plurifamiliar -> MOD-01, MOD-03..MOD-08, MOD-10, MOD-11
    c_blq = orch.create_case(titulo="Bloque Plurifamiliar Eixample")
    orch.handle_turn(
        c_blq.id,
        user_message="Promoción de obra nueva de bloque de viviendas plurifamiliar de 2200 m2 en Barcelona.",
    )
    exp_blq = orch.store.get(c_blq.id)
    assert exp_blq is not None
    assert exp_blq.tipologia_edificatoria == TipologiaEdificatoria.BLOQUE_VIVIENDAS_PLURIFAMILIAR
    blq_mods = {m.module_code for m in exp_blq.modulos_actuacion}
    assert blq_mods == {"MOD-01", "MOD-03", "MOD-04", "MOD-05", "MOD-06", "MOD-07", "MOD-08", "MOD-10", "MOD-11"}

    # 4. Edificio de Oficinas / Terciario -> Incluye MOD-09 (Actividad Ambiental + Bomberos + Acústica EAC)
    c_ofi = orch.create_case(titulo="Torre Oficinas 22@")
    orch.handle_turn(
        c_ofi.id,
        user_message="Edificio de oficinas de pública concurrencia de 1800 m2 en Poblenou, Barcelona.",
    )
    exp_ofi = orch.store.get(c_ofi.id)
    assert exp_ofi is not None
    assert exp_ofi.tipologia_edificatoria == TipologiaEdificatoria.EDIFICIO_OFICINAS_TERCIARIO
    ofi_mods = {m.module_code for m in exp_ofi.modulos_actuacion}
    assert "MOD-09" in ofi_mods
    assert ofi_mods == {
        "MOD-01",
        "MOD-03",
        "MOD-04",
        "MOD-05",
        "MOD-06",
        "MOD-07",
        "MOD-08",
        "MOD-09",
        "MOD-10",
        "MOD-11",
    }

    # 5. Vivienda Pública HPO / VPO -> Incluye todo Bloque de Viviendas + MOD-12
    c_hpo = orch.create_case(titulo="Promoción HPO IMHAB")
    orch.handle_turn(
        c_hpo.id,
        user_message="Promoción de vivienda pública protegida HPO en Barcelona, 3500 m2, titular IMHAB.",
    )
    exp_hpo = orch.store.get(c_hpo.id)
    assert exp_hpo is not None
    assert exp_hpo.tipologia_edificatoria == TipologiaEdificatoria.VIVIENDA_PUBLICA_HPO
    assert exp_hpo.inmueble.regimen_hpo is True
    hpo_mods = {m.module_code for m in exp_hpo.modulos_actuacion}
    assert "MOD-12" in hpo_mods
    assert any(h.id == "AUD-KG-MOD12-HPO" for h in exp_hpo.hallazgos_auditoria)


def test_sequential_blockers_and_telecom_lpo_auditor(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Bloque sin SETID ICT")

    # Intento de aportar solicitud de Primera Ocupación en un bloque plurifamiliar sin CFO ni ICT SETID
    orch.handle_turn(
        case.id,
        user_message="Bloque de viviendas plurifamiliar de obra nueva en Barcelona, 1500 m2.",
        uploads=[
            (
                "solicitud_primera_ocupacion.txt",
                b"Solicitud de Licencia de Primera Ocupacion municipal del edificio.",
                "text/plain",
            ),
        ],
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    crit_ids = {h.id for h in exp.hallazgos_criticos_abiertos}
    assert "AUD-KG-BLK-02-ICT-LPO" in crit_ids

    # Aportamos CFO (MOD-01) + Protocolo de Pruebas ICT y CFO ICT registrado en SETID (MOD-05)
    orch.handle_turn(
        case.id,
        user_message="Aporto el CFO y el expediente de fin de obra ICT sellado por SETID.",
        uploads=[
            ("certificado_final_obra.txt", b"Certificado Final de Obra (CFO) visado DO y DEO.", "text/plain"),
            ("protocolo_pruebas_ict.txt", b"Protocolo de Pruebas de Telecomunicaciones reflectometria.", "text/plain"),
            ("cfo_ict_setid.txt", b"Certificado Fin de Obra ICT registrado en SETID.", "text/plain"),
        ],
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    blk_02 = next(b for b in exp.bloqueos_secuenciales if b.id == "BLK-02-TELECOM-PRIMERA-OCUPACION")
    assert blk_02.blocked is False
    crit_ids_after = {h.id for h in exp.hallazgos_criticos_abiertos}
    assert "AUD-KG-BLK-02-ICT-LPO" not in crit_ids_after


def test_knowledge_graph_api_and_tool(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "web_kg", enable_llm=False)
    client = TestClient(app)

    r_stats = client.get("/api/knowledge-graph/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["nodes_by_type"]["ActuationModule"] == 12

    r_mod = client.get("/api/knowledge-graph/modules/MOD-05")
    assert r_mod.status_code == 200
    assert "SETID" in str(r_mod.json())

    r_sub = client.get("/api/knowledge-graph/typologies/BLOQUE_VIVIENDAS_PLURIFAMILIAR/subgraph")
    assert r_sub.status_code == 200
    assert len(r_sub.json()["nodes"]) > 10

    client.get("/")
    cases = client.get("/api/cases").json()
    case_id = cases[0]["id"]
    r_case_kg = client.get(f"/api/cases/{case_id}/knowledge-graph")
    assert r_case_kg.status_code == 200
    assert "modulos_actuacion" in r_case_kg.json()

    tool = KnowledgeGraphQueryTool(case_store=app.state.store)
    mod_10 = tool.get_module_details("MOD-10")
    assert mod_10 is not None
    assert mod_10["code"] == "MOD-10"
