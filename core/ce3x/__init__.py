"""Motor CE3X v3.2 y generador de intercambio XML oficial MITECO para Cert_Energetico_IA."""

from core.ce3x.cex_builder import build_cex_content, load_payload_from_cex, write_cex_file
from core.ce3x.cte_defaults import (
    FACTORES_PASO_CTE,
    get_envelope_defaults_for_year,
    infer_climate_zone,
    rating_from_co2,
    rating_from_primary_energy,
)
from core.ce3x.engine import (
    compile_ce3x_payload_core,
    parse_cadastral_data_core,
    run_ce3x_calculation,
)
from core.ce3x.manager import (
    Ce3xBufferFullError,
    Ce3xEngineManager,
    Ce3xEngineStartupError,
    Ce3xEngineState,
    get_default_ce3x_manager,
)
from core.ce3x.schemas import (
    CadastralDataModel,
    Ce3xCalculationResult,
    Ce3xMeasureResult,
    Ce3xNormalizedPayload,
    EnvelopeSpec,
    HvacSystemInput,
)
from core.ce3x.xml_generator import build_miteco_xml, validate_miteco_xml_content, write_miteco_xml

__all__ = [
    "CadastralDataModel",
    "Ce3xBufferFullError",
    "Ce3xCalculationResult",
    "Ce3xEngineManager",
    "Ce3xEngineStartupError",
    "Ce3xEngineState",
    "Ce3xMeasureResult",
    "Ce3xNormalizedPayload",
    "EnvelopeSpec",
    "FACTORES_PASO_CTE",
    "HvacSystemInput",
    "build_cex_content",
    "build_miteco_xml",
    "compile_ce3x_payload_core",
    "get_default_ce3x_manager",
    "get_envelope_defaults_for_year",
    "infer_climate_zone",
    "load_payload_from_cex",
    "parse_cadastral_data_core",
    "rating_from_co2",
    "rating_from_primary_energy",
    "run_ce3x_calculation",
    "validate_miteco_xml_content",
    "write_cex_file",
    "write_miteco_xml",
]
