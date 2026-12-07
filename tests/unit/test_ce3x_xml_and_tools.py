"""Tests unitarios aislados de tools (clasificador .ejf, parser XML CE3X/HULC, provenance) y TechnicalCalcAgent."""

from __future__ import annotations

from core.llm.gemini_client import GeminiClient
from core.models.expediente import (
    CerramientoEnvolvente,
    EquipoTermico,
    Expediente,
    FamiliaEdificacion,
    TipoDocumento,
)
from core.swarm.technical_calc import TechnicalCalcAgent
from core.tools.case_state_mapper import CaseStateMapperTool
from core.tools.document_classifier import DocumentClassifierTool
from core.tools.multimodal_extractor import MultimodalExtractorTool


def test_classifier_supports_ejf_and_miteco_xml():
    clf = DocumentClassifierTool()
    assert clf.classify("vivienda_ce3x.ejf", "") == TipoDocumento.XML_CEE
    assert clf.classify("export.dat", "<DatosEnergeticosDelEdificio></DatosEnergeticosDelEdificio>") == TipoDocumento.XML_CEE


def test_parse_xml_cee_extracts_official_miteco_metrics():
    xml_sample = """
    <DatosEnergeticosDelEdificio>
      <IdentificacionEdificio>
        <ReferenciaCatastral>1234567DF3813D0008WP</ReferenciaCatastral>
        <Municipio>Barcelona</Municipio>
        <ZonaClimatica>C2</ZonaClimatica>
        <Procedimiento>CE3X v2.3</Procedimiento>
        <AnoConstruccion>1978</AnoConstruccion>
      </IdentificacionEdificio>
      <DatosGeneralesyGeometria>
        <SuperficieUtilHabitable>84.5</SuperficieUtilHabitable>
      </DatosGeneralesyGeometria>
      <Demanda>
        <DemandaCalefaccion>78.4</DemandaCalefaccion>
        <DemandaRefrigeracion>19.2</DemandaRefrigeracion>
      </Demanda>
      <Consumo>
        <EnergiaPrimariaNoRenovable>164.3</EnergiaPrimariaNoRenovable>
      </Consumo>
      <EmisionesCO2>34.1</EmisionesCO2>
      <Calificacion>
        <CalificacionEnergiaPrimaria>E</CalificacionEnergiaPrimaria>
      </Calificacion>
      <MedidasDeMejora>
        <MedidaDeMejora><Nombre>Aislamiento fachada</Nombre></MedidaDeMejora>
        <MedidaDeMejora><Nombre>Aerotermia</Nombre></MedidaDeMejora>
      </MedidasDeMejora>
    </DatosEnergeticosDelEdificio>
    """
    extractor = MultimodalExtractorTool(llm_client=GeminiClient(enable_llm=False))
    parsed = extractor.parse_xml_cee(xml_sample)

    assert parsed["referencia_catastral"] == "1234567DF3813D0008WP"
    assert parsed["xml_climate_zone"] == "C2"
    assert parsed["xml_software"] == "CE3X v2.3"
    assert parsed["superficie_util_m2"] == 84.5
    assert parsed["xml_heating_demand_kwh_m2"] == 78.4
    assert parsed["xml_cooling_demand_kwh_m2"] == 19.2
    assert parsed["xml_primary_energy_kwh_m2"] == 164.3
    assert parsed["xml_co2_kg_m2"] == 34.1
    assert parsed["xml_rating"] == "E"
    assert parsed["xml_measures_count"] == 2


def test_provenance_protects_validated_fields_from_silent_overwrite():
    exp = Expediente(titulo="Provenance Guard")
    exp.inmueble.set_field_with_provenance(
        "superficie_util_m2", 85.0, source="technician", confidence=1.0, validated=True
    )

    mapper = CaseStateMapperTool()
    res = mapper.apply(
        exp,
        extracted_fields={"superficie_util_m2": 110.0},
        source_label="doc:plano:plano.pdf",
        confidence=0.8,
    )
    assert exp.inmueble.superficie_util_m2 == 85.0
    assert len(res.conflicts) == 1
    assert res.conflicts[0]["existing_value"] == 85.0
    assert res.conflicts[0]["new_value"] == 110.0


def test_technical_calc_always_outputs_at_least_two_measures_with_target_rating_and_fiscal_incentives():
    exp = Expediente(titulo="Piso post-2007 y Terciario")
    exp.familia = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    exp.inmueble.municipio = "Madrid"
    exp.inmueble.anio_construccion = 2012
    exp.inmueble.superficie_util_m2 = 90.0
    exp.inmueble.cerramientos.append(
        CerramientoEnvolvente(tipo="fachada", orientacion="S", superficie_m2=28.0, superficie_huecos_m2=6.5)
    )
    exp.inmueble.equipos_termicos.append(
        EquipoTermico(tipo_equipo="caldera", marca="Vaillant", potencia_nominal_kw=24.0, rendimiento_nominal_pct=94.0)
    )
    exp.inmueble.potencia_iluminacion_w_m2 = 8.5

    agent = TechnicalCalcAgent(llm_client=GeminiClient(enable_llm=False))
    out = agent.run(exp)
    draft = out.borrador_tecnico

    assert len(draft.recommended_measures) >= 2
    assert all(m.target_rating in {"A", "B", "C", "D", "E", "F", "G"} for m in draft.recommended_measures)
    assert all(m.new_primary_energy_kwh_m2 is not None for m in draft.recommended_measures)
    assert len(draft.fiscal_incentives) >= 2
    assert any("IBI" in inc for inc in draft.fiscal_incentives)
    assert "Cerramientos medidos: 1" in draft.envelope_summary
    assert "rend. 94%" in draft.installations_summary
    assert "Iluminación: 8.5 W/m²" in draft.installations_summary
