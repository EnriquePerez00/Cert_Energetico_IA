"""Tools / Skills específicos del Agente Agregador de Información CEE."""

from __future__ import annotations

from core.tools.case_state_mapper import CaseStateMapperTool, INMUEBLE_MAPPABLE_FIELDS
from core.tools.catastro_enrichment import CatastroEnrichmentResult, CatastroEnrichmentTool
from core.tools.document_classifier import DocumentClassifierTool
from core.tools.document_vault import DocumentVaultTool, StoredDocumentHandle
from core.tools.knowledge_graph_tool import KnowledgeGraphQueryTool
from core.tools.regulatory_library import RegulatoryLibraryTool
from core.tools.multimodal_extractor import (
    ALTURA_LIBRE_RE,
    CATASTRO_RE,
    DIRECCION_RE,
    ESCALERA_PISO_RE,
    NIF_RE,
    ORIENTACION_RE,
    SURFACE_CONSTR_RE,
    SURFACE_UTIL_RE,
    TITULAR_RE,
    YEAR_RE,
    ExtractionResult,
    MultimodalExtractorTool,
)


def get_aggregator_tools_manifest() -> list[dict[str, str]]:
    """Devuelve el catálogo de tools/skills disponibles para el agente agregador de documentos."""
    tools = [
        DocumentVaultTool,
        DocumentClassifierTool,
        MultimodalExtractorTool,
        CatastroEnrichmentTool,
        CaseStateMapperTool,
        KnowledgeGraphQueryTool,
        RegulatoryLibraryTool,
    ]
    return [{"name": t.name, "description": t.description} for t in tools]


__all__ = [
    "ALTURA_LIBRE_RE",
    "CATASTRO_RE",
    "CaseStateMapperTool",
    "CatastroEnrichmentResult",
    "CatastroEnrichmentTool",
    "DIRECCION_RE",
    "DocumentClassifierTool",
    "DocumentVaultTool",
    "ESCALERA_PISO_RE",
    "ExtractionResult",
    "INMUEBLE_MAPPABLE_FIELDS",
    "KnowledgeGraphQueryTool",
    "MultimodalExtractorTool",
    "RegulatoryLibraryTool",
    "NIF_RE",
    "ORIENTACION_RE",
    "SURFACE_CONSTR_RE",
    "SURFACE_UTIL_RE",
    "StoredDocumentHandle",
    "TITULAR_RE",
    "YEAR_RE",
    "get_aggregator_tools_manifest",
]
