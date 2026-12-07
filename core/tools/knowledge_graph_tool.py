"""Tool/Skill: KnowledgeGraphQueryTool — Consulta del grafo de actuaciones, tipologías y bloqueos."""

from __future__ import annotations

from typing import Any, Optional

from core.models.expediente import Expediente, TipologiaEdificatoria
from core.storage.knowledge_graph import KnowledgeGraphStore
from core.storage.sqlite_store import SQLiteCaseStore


class KnowledgeGraphQueryTool:
    """Skill que permite a cualquier agente consultar el Knowledge Graph de actuaciones y normativa."""

    name = "knowledge_graph_query"
    description = (
        "Consulta el Knowledge Graph (ontología + SQLite) de los 12 módulos técnicos (MOD-01 a MOD-12), "
        "la matriz de exigencia por tipología edificatoria (Ex-Ante y Ex-Post), autoridades y normativa de "
        "Cataluña, y evalúa los 4 bloqueos críticos secuenciales entre subprocesos técnicos."
    )

    def __init__(
        self,
        kg_store: Optional[KnowledgeGraphStore] = None,
        case_store: Optional[SQLiteCaseStore] = None,
    ) -> None:
        if kg_store is not None:
            self.kg = kg_store
        elif case_store is not None:
            self.kg = case_store.kg
        else:
            self.kg = SQLiteCaseStore().kg

    def get_module_details(self, module_code: str) -> Optional[dict[str, Any]]:
        return self.kg.get_module(module_code)

    def get_typology_subgraph(self, tipologia: TipologiaEdificatoria | str) -> dict[str, Any]:
        return self.kg.query_subgraph_for_typology(tipologia)

    def evaluate_case(self, expediente: Expediente) -> dict[str, Any]:
        modulos, bloqueos = self.kg.evaluate_expediente_knowledge_graph(expediente)
        return {
            "tipologia": expediente.tipologia_edificatoria.value,
            "modulos_count": len(modulos),
            "bloqueos_activos_count": sum(1 for b in bloqueos if b.blocked),
            "modulos": [m.model_dump() for m in modulos],
            "bloqueos": [b.model_dump() for b in bloqueos],
        }
