"""Tests unitarios del motor CE3X v3.2, generador XML MITECO y servidor MCP ce3x-calc-server."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.ce3x.cex_builder import load_payload_from_cex
from core.llm.gemini_client import GeminiClient
from core.models.expediente import Expediente, FamiliaEdificacion, TipoDocumento
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.technical_calc import TechnicalCalcAgent
from core.tools.document_vault import DocumentVaultTool
from core.tools.multimodal_extractor import MultimodalExtractorTool
from mcp_servers.ce3x_server.server import (
    compile_ce3x_payload,
    create_ce3x_mcp_server,
    parse_cadastral_data,
    run_ce3x_headless,
    validate_miteco_xml,
)


def test_mcp_server_registers_all_ce3x_tools():
    server = create_ce3x_mcp_server()
    tool_names = {t.name for t in server._tool_manager.list_tools()}
    assert {
        "parse_cadastral_data",
        "compile_ce3x_payload",
        "run_ce3x_headless",
        "validate_miteco_xml",
    }.issubset(tool_names)


def test_parse_cadastral_data_valid_and_invalid():
    cad = parse_cadastral_data("1234567DF3813D0008WP", municipio="Barcelona")
    assert cad["cadastral_reference"] == "1234567DF3813D0008WP"
    assert cad["climate_zone"] == "C2"
    assert cad["anio_construccion"] == 1978
    assert "NBE-CT-79" in cad["normativa_termica"]

    with pytest.raises(ValueError):
        parse_cadastral_data("SHORT")


def test_full_ce3x_mcp_pipeline_and_miteco_xml_roundtrip(tmp_path: Path):
    cad = parse_cadastral_data("9876543DF3813D0001AB", municipio="Barcelona")
    cad["anio_construccion"] = 1972
    cad["direccion"] = "Carrer Balmes 120, 3º 2ª"

    cex_out = tmp_path / "balmes120.cex"
    compiled = compile_ce3x_payload(
        cadastral_data=cad,
        hvac_systems=[
            {
                "tipo_equipo": "caldera_estandar",
                "servicio": "calefaccion_acs",
                "combustible": "gas_natural",
                "potencia_nominal_kw": 24.0,
                "rendimiento_nominal_pct": 88.0,
                "marca": "Vaillant",
                "modelo": "ecoTEC",
            }
        ],
        useful_area=85.5,
        envelope_overrides={"tipo_ventanas": "PVC", "tipo_vidrio": "doble cristal bajo emisivo"},
        catalogacion_patrimonial=True,
        output_cex_path=str(cex_out),
    )

    assert Path(compiled["ce3x_project_file"]).exists()
    # Verificar round-trip del archivo .cex
    reloaded = load_payload_from_cex(compiled["ce3x_project_file"])
    assert reloaded.useful_area_m2 == 85.5
    assert reloaded.envelope.u_huecos <= 1.80
    assert reloaded.catalogacion_patrimonial is True

    # Ejecutar motor headless CE3X v3.2
    calc = run_ce3x_headless(compiled["ce3x_project_file"], output_dir=str(tmp_path))
    assert calc["procedure_version"] == "CE3X v3.2"
    assert calc["xsd_valid"] is True
    assert calc["validation_errors"] == []
    assert calc["rating_primary_energy"] in {"A", "B", "C", "D", "E", "F", "G"}
    assert calc["primary_energy_kwh_m2"] > 0
    assert calc["co2_kg_m2"] > 0
    assert len(calc["measures"]) >= 2
    assert any("trasdosado" in m["nombre"].lower() for m in calc["measures"])

    xml_path = Path(calc["xml_file_path"])
    assert xml_path.exists()

    # Validar con la tool MCP validate_miteco_xml
    val = validate_miteco_xml(str(xml_path))
    assert val["valid"] is True
    assert val["metrics"]["cadastral_reference"] == "9876543DF3813D0001AB"
    assert val["metrics"]["rating_primary_energy"] == calc["rating_primary_energy"]

    # Verificar compatibilidad exacta con MultimodalExtractorTool.parse_xml_cee()
    extractor = MultimodalExtractorTool(llm_client=GeminiClient(enable_llm=False))
    parsed = extractor.parse_xml_cee(xml_path.read_text(encoding="utf-8"))
    assert parsed["referencia_catastral"] == "9876543DF3813D0001AB"
    assert parsed["xml_software"] == "CE3X v3.2"
    assert parsed["xml_climate_zone"] == "C2"
    assert parsed["xml_rating"] == calc["rating_primary_energy"]
    assert parsed["xml_primary_energy_kwh_m2"] == calc["primary_energy_kwh_m2"]
    assert parsed["xml_co2_kg_m2"] == calc["co2_kg_m2"]
    assert parsed["xml_measures_count"] == len(calc["measures"])


def test_technical_calc_agent_persists_cex_and_xml_in_vault(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path)
    vault = DocumentVaultTool(store=store)
    exp = Expediente(titulo="Piso CE3X Vault Test")
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.inmueble.direccion = "Carrer de Mallorca 210, 4º 1ª"
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.referencia_catastral = "1122334DF3813D0004KL"
    exp.inmueble.superficie_util_m2 = 78.0
    exp.inmueble.anio_construccion = 1985

    agent = TechnicalCalcAgent(llm_client=GeminiClient(enable_llm=False), vault=vault)
    out = agent.run(exp)
    draft = out.borrador_tecnico

    assert draft.ready_for_simulation is True
    assert draft.ce3x_xsd_valid is True
    assert draft.ce3x_project_doc_id is not None
    assert draft.ce3x_xml_doc_id is not None
    assert any(d.doc_type == TipoDocumento.XML_CEE for d in exp.documentos)
    assert any(d.filename.endswith(".cex") for d in exp.documentos)
