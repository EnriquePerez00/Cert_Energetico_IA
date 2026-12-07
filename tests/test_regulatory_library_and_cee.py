"""Tests de la Biblioteca Normativa Híbrida (Puntos 3, 4 y 5) y cierre de gaps de Eficiencia Energética (CEE/ICAEN)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from core.models.expediente import Documento, FamiliaEdificacion, SeveridadHallazgo, TipoDocumento
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from core.tools.regulatory_library import RegulatoryLibraryTool
from scripts.sync_regulations import verify_local_corpus


def test_regulatory_corpus_indexed_and_hybrid_search(tmp_path: Path) -> None:
    store = SQLiteCaseStore(data_dir=tmp_path)
    tool = RegulatoryLibraryTool(regulatory_store=store.regulatory)

    stats = tool.get_stats()
    assert stats["documents_count"] == 7
    assert stats["chunks_count"] >= 20

    # Búsqueda híbrida ORPIMO Barcelona (sin tildes / mezcla ES-CA)
    hits_orpimo = tool.search_regulations(
        "comunicat diferit informe idoneidad tecnica COAC",
        jurisdiction="ES-CT-BCN",
        procedure_type="licencias_obras",
    )
    assert hits_orpimo
    assert hits_orpimo[0]["norm_id"] == "ES-CT-BCN-ORPIMO"

    # Búsqueda híbrida Habitabilidad Decret 141/2012
    hits_hab = tool.search_regulations(
        "altura libre minima cedula segunda ocupacion",
        jurisdiction="ES-CT-BCN",
        procedure_type="cedula_habitabilidad",
    )
    assert hits_hab
    assert hits_hab[0]["norm_id"] == "ES-CT-DECRET-141-2012"

    # Búsqueda híbrida Eficiencia Energética (puentes térmicos CTE DB-HE / ICAEN)
    hits_ee = tool.search_regulations(
        "puentes termicos cajas de persiana zona climatica C2",
        jurisdiction="ES-CT-BCN",
        procedure_type="eficiencia_energetica",
    )
    assert hits_ee
    assert hits_ee[0]["norm_id"] in ("ES-CTE-DB-HE", "ES-CT-ICAEN-CRITERIOS")

    # Recuperación exacta de artículo
    art_65 = tool.get_article("ES-RD-390-2021", "Art. 6.5")
    assert art_65 is not None
    assert "tres meses" in art_65["content"].lower()

    art_anexo2 = tool.get_article("ES-CT-DECRET-141-2012", "Anexo 2 Ap. 2")
    assert art_anexo2 is not None
    assert "20 m²" in art_anexo2["content"]


def test_parametric_thresholds_all_four_domains(tmp_path: Path) -> None:
    store = SQLiteCaseStore(data_dir=tmp_path)
    tool = RegulatoryLibraryTool(regulatory_store=store.regulatory)

    # 1. ORPIMO: cambio de uso + patrimonio nivel B -> LLICENCIA_OBRA_MAJOR + hallazgos
    orp = tool.check_thresholds(
        "orpimo",
        {
            "cambio_uso": True,
            "catalogacion_patrimonial": True,
            "nivel_patrimonio": "B",
            "propone_sate": True,
        },
    )
    assert orp["recommended_regime"] == "LLICENCIA_OBRA_MAJOR"
    assert orp["compliant"] is False
    assert any(f["id"] == "REG-ORPIMO-PATRIMONI-SATE" for f in orp["findings"])

    # 2. Habitabilidad: Primera ocupación en cambio de uso Barcelona < 40 m² y altura < 2.50 m
    hab = tool.check_thresholds(
        "habitabilidad",
        {
            "primera_ocupacion": True,
            "cambio_uso": True,
            "municipio": "Barcelona",
            "superficie_util_m2": 34.0,
            "altura_libre_m": 2.35,
        },
    )
    assert hab["compliant"] is False
    assert {f["id"] for f in hab["findings"]} == {
        "REG-HAB-SUP-PRIMERA_OCUPACION",
        "REG-HAB-ALT-PRIMERA_OCUPACION",
    }

    # 3. ITE > 45 años
    ite = tool.check_thresholds(
        "ite",
        {"anio_construccion": 1965, "es_plurifamiliar": True, "deficiencia_maxima": "importantes"},
    )
    assert ite["ite_obligatoria"] is True
    assert ite["aptitude"]["validity_years"] == 6

    # 4. Eficiencia Energética: visita caducada (>90 días) + software CE3X en obra nueva + validez letra G
    old_date = (date.today() - timedelta(days=120)).isoformat()
    ee = tool.check_thresholds(
        "eficiencia_energetica",
        {
            "familia": "B",
            "cee_phase": "edificio_terminado",
            "software_target": "CE3X",
            "estimated_rating": "G",
            "inspection_date": old_date,
            "primary_energy_kwh_m2": 45.0,
        },
    )
    assert ee["compliant"] is False
    assert ee["validity_years"] == 5
    finding_ids = {f["id"] for f in ee["findings"]}
    assert "REG-CEE-SOFTWARE-INADECUADO" in finding_ids
    assert "REG-CEE-VISITA-CADUCADA" in finding_ids
    assert "REG-CTE-HE0-C2-OBRA-NUEVA" in finding_ids


def test_swarm_end_to_end_cee_phases_and_normative_citations(tmp_path: Path) -> None:
    store = SQLiteCaseStore(data_dir=tmp_path)
    orch = CaseOrchestratorAgent(store=store)

    # Caso 1: Obra nueva en Barcelona -> CEE de Proyecto (Ex-Ante) + citas CTE DB-HE C2 + puentes térmicos
    case = orch.create_case(titulo="Obra nueva Eixample", ccaa="ES-CT", municipio="Barcelona")
    orch.handle_turn(
        case.id,
        user_message=(
            "Promoción de obra nueva en Carrer de Mallorca 250, Barcelona. "
            "Superficie útil 120 m², año 2026, referencia catastral 1234567DF3813G0001AB, "
            "titular Promociones Eixample SL. Necesito CEE de proyecto para licencia de obras."
        ),
    )
    exp = store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.B_OBRA_NUEVA
    assert exp.borrador_tecnico.cee_phase == "proyecto"
    assert exp.borrador_tecnico.validity_years == 10
    assert len(exp.borrador_tecnico.thermal_bridges_checklist) >= 4
    assert exp.borrador_tecnico.cte_db_he_limits.get("climate_zone") == "C2"
    assert any("ES-RD-390-2021" in c for c in exp.borrador_tecnico.normative_citations)
    assert all(m.normative_ref for m in exp.borrador_tecnico.recommended_measures)
    assert any("ORPIMO-LLICENCIA_OBRA_MAJOR" in a for a in exp.alertas_municipales)
    assert any(c.id == "icaen_fase_cee_vinculo" and "CEE de Proyecto" in c.notes for c in exp.paquete_registro.checklist)

    # Al aportar CFO y solicitar fin de obra, pasa a CEE de Edificio Terminado (Ex-Post)
    exp.documentos.append(Documento(filename="cfo_visado.pdf", doc_type=TipoDocumento.CFO))
    store.save(exp)
    orch.handle_turn(case.id, user_message="Ya tenemos el CFO para el CEE de edificio terminado.")
    exp2 = store.get(case.id)
    assert exp2 is not None
    assert exp2.borrador_tecnico.cee_phase == "edificio_terminado"
    assert any(c.id == "icaen_fase_cee_vinculo" and "Edificio Terminado" in c.notes for c in exp2.paquete_registro.checklist)

    # Caso 2: Visita caducada (>90 días) dispara hallazgo crítico con normative_ref en ConsistencyAuditorAgent
    case2 = orch.create_case(titulo="Piso visita caducada", ccaa="ES-CT", municipio="Barcelona")
    orch.handle_turn(
        case2.id,
        user_message=(
            "Alquiler piso en Carrer de Balmes 100, Barcelona, 75 m², año 1978, "
            "altura libre 2.05 m, referencia catastral 9876543DF3813G0002CD, titular Marta Puig."
        ),
    )
    old_visit = (date.today() - timedelta(days=120)).isoformat()
    exp_v = orch.hitl_validate_technician(
        case2.id,
        technician_name="Arq. Marc Soler",
        collegiate_no="COAC-12345",
        inspection_date=old_visit,
    )
    # Ejecutar auditoría tras visita caducada
    orch.auditor_agent.run(exp_v)
    visita_h = next((h for h in exp_v.hallazgos_auditoria if h.id == "REG-CEE-VISITA-CADUCADA"), None)
    hab_h = next((h for h in exp_v.hallazgos_auditoria if h.id == "REG-HAB-ALT-SEGUNDA_OCUPACION"), None)
    assert visita_h is not None
    assert visita_h.severity == SeveridadHallazgo.CRITICO
    assert visita_h.normative_ref == "ES-RD-390-2021 · Art. 6.5"
    assert hab_h is not None
    assert hab_h.severity == SeveridadHallazgo.CRITICO
    assert "ES-CT-DECRET-141-2012" in (hab_h.normative_ref or "")


def test_offline_sync_script_verifies_corpus() -> None:
    manifest = Path(__file__).resolve().parents[1] / "packs" / "regulatory" / "corpus" / "manifest.yaml"
    report = verify_local_corpus(manifest, write_hashes=False)
    assert len(report) == 7
    assert all(r["status"] != "MISSING_FILE" for r in report)
