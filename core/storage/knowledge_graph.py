"""Motor de Knowledge Graph (Ontología + SQLite Relacional) para Agentes de Cert_Energetico_IA.

Materializa el catálogo de actuaciones técnicas independientes (MOD-01 a MOD-12), la matriz de
exigencia por tipología edificatoria (Ex-Ante / Ex-Post), la normativa y autoridades de Cataluña,
y el grafo de bloqueos administrativos secuenciales en tablas SQLite consultables por cualquier
agente del enjambre (JurisdictionPolicyAgent, DocumentIntakeAgent, ConsistencyAuditorAgent,
TechnicalCalcAgent, FilingCasuistryAgent y CaseOrchestratorAgent).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

import yaml

from core.models.expediente import (
    ActuacionModuloStatus,
    BloqueoSecuencialStatus,
    Expediente,
    FaseTemporalActuacion,
    TipologiaEdificatoria,
    utc_now_iso,
)


class KnowledgeGraphStore:
    """Almacén y motor de consultas del Knowledge Graph sobre SQLite."""

    def __init__(
        self,
        db_path: str | Path,
        catalog_path: Optional[str | Path] = None,
    ) -> None:
        self.db_path = Path(db_path)
        default_catalog = (
            Path(__file__).resolve().parents[2]
            / "packs"
            / "regulatory"
            / "es-ct"
            / "actuaciones.yaml"
        )
        self.catalog_path = Path(catalog_path) if catalog_path else default_catalog
        self._catalog_cache: dict[str, Any] = {}
        self._init_kg_tables()
        self.seed_from_yaml()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_kg_tables(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS kg_nodes (
                    node_id TEXT PRIMARY KEY,
                    node_type TEXT NOT NULL,
                    label TEXT NOT NULL,
                    jurisdiction TEXT NOT NULL DEFAULT 'ES-CT',
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE INDEX IF NOT EXISTS idx_kg_nodes_type ON kg_nodes(node_type);

                CREATE TABLE IF NOT EXISTS kg_edges (
                    edge_id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    phase TEXT DEFAULT '',
                    mandatory INTEGER NOT NULL DEFAULT 1,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY(source_id) REFERENCES kg_nodes(node_id),
                    FOREIGN KEY(target_id) REFERENCES kg_nodes(node_id)
                );

                CREATE INDEX IF NOT EXISTS idx_kg_edges_source ON kg_edges(source_id);
                CREATE INDEX IF NOT EXISTS idx_kg_edges_target ON kg_edges(target_id);
                CREATE INDEX IF NOT EXISTS idx_kg_edges_relation ON kg_edges(relation);

                CREATE TABLE IF NOT EXISTS expediente_actuaciones (
                    expediente_id TEXT NOT NULL,
                    module_code TEXT NOT NULL,
                    tipologia TEXT NOT NULL,
                    ex_ante_status TEXT NOT NULL,
                    ex_post_status TEXT NOT NULL,
                    mandatory INTEGER NOT NULL DEFAULT 1,
                    completed_procedures_json TEXT NOT NULL DEFAULT '[]',
                    pending_procedures_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (expediente_id, module_code)
                );
                """
            )
            conn.commit()

    def load_catalog_dict(self) -> dict[str, Any]:
        if not self._catalog_cache:
            if self.catalog_path.exists():
                self._catalog_cache = (
                    yaml.safe_load(self.catalog_path.read_text(encoding="utf-8")) or {}
                )
            else:
                self._catalog_cache = {}
        return self._catalog_cache

    def _upsert_node(
        self,
        conn: sqlite3.Connection,
        node_id: str,
        node_type: str,
        label: str,
        jurisdiction: str = "ES-CT",
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO kg_nodes (node_id, node_type, label, jurisdiction, metadata_json)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(node_id) DO UPDATE SET
                node_type = excluded.node_type,
                label = excluded.label,
                jurisdiction = excluded.jurisdiction,
                metadata_json = excluded.metadata_json
            """,
            (
                node_id,
                node_type,
                label,
                jurisdiction,
                json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )

    def _upsert_edge(
        self,
        conn: sqlite3.Connection,
        edge_id: str,
        source_id: str,
        target_id: str,
        relation: str,
        phase: str = "",
        mandatory: bool = True,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO kg_edges (edge_id, source_id, target_id, relation, phase, mandatory, metadata_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(edge_id) DO UPDATE SET
                source_id = excluded.source_id,
                target_id = excluded.target_id,
                relation = excluded.relation,
                phase = excluded.phase,
                mandatory = excluded.mandatory,
                metadata_json = excluded.metadata_json
            """,
            (
                edge_id,
                source_id,
                target_id,
                relation,
                phase,
                1 if mandatory else 0,
                json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )

    def seed_from_yaml(self) -> None:
        """Puebla el Knowledge Graph en SQLite a partir de packs/regulatory/es-ct/actuaciones.yaml."""
        data = self.load_catalog_dict()
        if not data:
            return

        jurisdiction = data.get("jurisdiction_code", "ES-CT")
        modules: dict[str, Any] = data.get("modules") or {}
        typologies: dict[str, Any] = data.get("building_typologies") or {}
        dependencies: list[dict[str, Any]] = data.get("critical_dependencies") or []

        with self._connect() as conn:
            # 1. Nodos de Módulos (MOD-01..MOD-12), Técnicos, Autoridades, Normativas y Trámites
            for mod_code, mod in modules.items():
                mod_node_id = f"module:{mod_code}"
                self._upsert_node(
                    conn,
                    node_id=mod_node_id,
                    node_type="ActuationModule",
                    label=mod.get("title", mod_code),
                    jurisdiction=jurisdiction,
                    metadata={
                        "code": mod_code,
                        "short_title": mod.get("short_title", ""),
                        "scope": mod.get("scope", ""),
                        "competent_technicians": mod.get("competent_technicians", []),
                        "authorities_ct": mod.get("authorities_ct", []),
                        "regulations_ct": mod.get("regulations_ct", []),
                    },
                )

                # Técnicos habilitados
                for idx, tech in enumerate(mod.get("competent_technicians", [])):
                    tech_id = f"tech:{mod_code}:{idx}"
                    self._upsert_node(
                        conn,
                        node_id=tech_id,
                        node_type="CompetentTechnician",
                        label=tech,
                        jurisdiction=jurisdiction,
                    )
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{mod_node_id}->HAS_COMPETENT_TECHNICIAN->{tech_id}",
                        source_id=mod_node_id,
                        target_id=tech_id,
                        relation="HAS_COMPETENT_TECHNICIAN",
                    )

                # Autoridades / Organismos en Cataluña
                for idx, auth in enumerate(mod.get("authorities_ct", [])):
                    auth_id = f"authority:{mod_code}:{idx}"
                    self._upsert_node(
                        conn,
                        node_id=auth_id,
                        node_type="PublicAuthority",
                        label=auth,
                        jurisdiction=jurisdiction,
                    )
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{mod_node_id}->FILED_AT_AUTHORITY->{auth_id}",
                        source_id=mod_node_id,
                        target_id=auth_id,
                        relation="FILED_AT_AUTHORITY",
                    )

                # Normativa aplicable
                for idx, reg in enumerate(mod.get("regulations_ct", [])):
                    reg_id = f"regulation:{mod_code}:{idx}"
                    self._upsert_node(
                        conn,
                        node_id=reg_id,
                        node_type="Regulation",
                        label=reg,
                        jurisdiction=jurisdiction,
                    )
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{mod_node_id}->GOVERNED_BY->{reg_id}",
                        source_id=mod_node_id,
                        target_id=reg_id,
                        relation="GOVERNED_BY",
                    )

                # Trámites Ex-Ante y Ex-Post + Documentos vinculados
                all_procs = list(mod.get("ex_ante_procedures", [])) + list(
                    mod.get("ex_post_procedures", [])
                )
                for proc in all_procs:
                    proc_id = f"procedure:{proc['id']}"
                    phase = proc.get("phase", "EX_ANTE")
                    self._upsert_node(
                        conn,
                        node_id=proc_id,
                        node_type="AdministrativeProcedure",
                        label=proc["title"],
                        jurisdiction=jurisdiction,
                        metadata={
                            "id": proc["id"],
                            "module_code": mod_code,
                            "phase": phase,
                            "authority": proc.get("authority", ""),
                            "mandatory": bool(proc.get("mandatory", True)),
                            "condition": proc.get("condition"),
                            "required_doc_types": proc.get("required_doc_types", []),
                        },
                    )
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{mod_node_id}->INCLUDES_PROCEDURE->{proc_id}",
                        source_id=mod_node_id,
                        target_id=proc_id,
                        relation="INCLUDES_PROCEDURE",
                        phase=phase,
                        mandatory=bool(proc.get("mandatory", True)),
                    )
                    for doc_type in proc.get("required_doc_types", []):
                        doc_node_id = f"doctype:{doc_type}"
                        self._upsert_node(
                            conn,
                            node_id=doc_node_id,
                            node_type="DocumentType",
                            label=doc_type,
                            jurisdiction=jurisdiction,
                        )
                        self._upsert_edge(
                            conn,
                            edge_id=f"edge:{proc_id}->EVIDENCED_BY_DOC->{doc_node_id}",
                            source_id=proc_id,
                            target_id=doc_node_id,
                            relation="EVIDENCED_BY_DOC",
                            phase=phase,
                        )

            # 2. Nodos de Tipologías Edificatorias y Matriz Ex-Ante / Ex-Post
            for typ_code, typ in typologies.items():
                typ_node_id = f"typology:{typ_code}"
                self._upsert_node(
                    conn,
                    node_id=typ_node_id,
                    node_type="BuildingTypology",
                    label=typ.get("name", typ_code),
                    jurisdiction=jurisdiction,
                    metadata={
                        "code": typ_code,
                        "legacy_cee_families": typ.get("legacy_cee_families", []),
                        "default_objeto_registral": typ.get("default_objeto_registral", "edificio"),
                        "inherits_from": typ.get("inherits_from"),
                    },
                )
                for fam in typ.get("legacy_cee_families", []):
                    fam_node_id = f"family:{fam}"
                    self._upsert_node(
                        conn,
                        node_id=fam_node_id,
                        node_type="CEEFamily",
                        label=f"Familia CEE {fam}",
                        jurisdiction=jurisdiction,
                    )
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{typ_node_id}->MAPS_TO_CEE_FAMILY->{fam_node_id}",
                        source_id=typ_node_id,
                        target_id=fam_node_id,
                        relation="MAPS_TO_CEE_FAMILY",
                    )

                for item in typ.get("ex_ante_modules", []):
                    m_code = item["module"]
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{typ_node_id}->REQUIRES_EX_ANTE->module:{m_code}",
                        source_id=typ_node_id,
                        target_id=f"module:{m_code}",
                        relation="REQUIRES_MODULE_EX_ANTE",
                        phase="EX_ANTE",
                        mandatory=bool(item.get("mandatory", True)),
                        metadata={"requirement_summary": item.get("requirement_summary", "")},
                    )

                for item in typ.get("ex_post_modules", []):
                    m_code = item["module"]
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{typ_node_id}->REQUIRES_EX_POST->module:{m_code}",
                        source_id=typ_node_id,
                        target_id=f"module:{m_code}",
                        relation="REQUIRES_MODULE_EX_POST",
                        phase="EX_POST",
                        mandatory=bool(item.get("mandatory", True)),
                        metadata={"requirement_summary": item.get("requirement_summary", "")},
                    )

            # 3. Nodos de Bloqueos Administrativos Secuenciales (BLK-01..BLK-04)
            for dep in dependencies:
                blk_id = f"gate:{dep['id']}"
                self._upsert_node(
                    conn,
                    node_id=blk_id,
                    node_type="SequentialGate",
                    label=dep["title"],
                    jurisdiction=jurisdiction,
                    metadata=dep,
                )
                target_mod = f"module:{dep['target_module']}"
                self._upsert_edge(
                    conn,
                    edge_id=f"edge:{blk_id}->GATES_MODULE->{target_mod}",
                    source_id=blk_id,
                    target_id=target_mod,
                    relation="GATES_MODULE",
                    phase=dep.get("target_phase", "EX_POST"),
                    metadata={"gate_action": dep.get("gate_action", "")},
                )
                for prereq in dep.get("required_prerequisites", []):
                    prereq_mod = f"module:{prereq['module']}"
                    self._upsert_edge(
                        conn,
                        edge_id=f"edge:{blk_id}->DEPENDS_ON->{prereq_mod}:{prereq.get('phase', '')}",
                        source_id=blk_id,
                        target_id=prereq_mod,
                        relation="DEPENDS_ON_MODULE",
                        phase=prereq.get("phase", ""),
                        metadata=prereq,
                    )

            conn.commit()

    # --- Consultas del Knowledge Graph para Agentes ---

    def get_graph_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            node_rows = conn.execute(
                "SELECT node_type, COUNT(*) as cnt FROM kg_nodes GROUP BY node_type"
            ).fetchall()
            edge_rows = conn.execute(
                "SELECT relation, COUNT(*) as cnt FROM kg_edges GROUP BY relation"
            ).fetchall()
            total_nodes = sum(r["cnt"] for r in node_rows)
            total_edges = sum(r["cnt"] for r in edge_rows)
        return {
            "total_nodes": total_nodes,
            "total_edges": total_edges,
            "nodes_by_type": {r["node_type"]: r["cnt"] for r in node_rows},
            "edges_by_relation": {r["relation"]: r["cnt"] for r in edge_rows},
        }

    def list_modules(self) -> list[dict[str, Any]]:
        data = self.load_catalog_dict()
        modules = data.get("modules") or {}
        return [modules[k] for k in sorted(modules.keys())]

    def get_module(self, module_code: str) -> Optional[dict[str, Any]]:
        data = self.load_catalog_dict()
        return (data.get("modules") or {}).get(module_code.upper())

    def list_typologies(self) -> list[dict[str, Any]]:
        data = self.load_catalog_dict()
        typs = data.get("building_typologies") or {}
        return list(typs.values())

    def get_typology_matrix(self, tipologia: TipologiaEdificatoria | str) -> dict[str, Any]:
        code = tipologia.value if isinstance(tipologia, TipologiaEdificatoria) else str(tipologia)
        data = self.load_catalog_dict()
        typs = data.get("building_typologies") or {}
        return typs.get(code, {})

    def query_subgraph_for_typology(
        self, tipologia: TipologiaEdificatoria | str
    ) -> dict[str, Any]:
        """Devuelve el subgrafo completo (nodos y aristas) aplicable a una tipología edificatoria."""
        code = tipologia.value if isinstance(tipologia, TipologiaEdificatoria) else str(tipologia)
        typ_node_id = f"typology:{code}"
        with self._connect() as conn:
            typ_row = conn.execute(
                "SELECT * FROM kg_nodes WHERE node_id = ?", (typ_node_id,)
            ).fetchone()
            if not typ_row:
                return {"typology": code, "nodes": [], "edges": []}

            edges = conn.execute(
                """
                SELECT * FROM kg_edges
                WHERE source_id = ?
                   OR source_id IN (SELECT target_id FROM kg_edges WHERE source_id = ?)
                   OR (source_id LIKE 'gate:%')
                """,
                (typ_node_id, typ_node_id),
            ).fetchall()

            node_ids = {typ_node_id}
            edge_list = []
            for e in edges:
                node_ids.add(e["source_id"])
                node_ids.add(e["target_id"])
                edge_list.append(
                    {
                        "edge_id": e["edge_id"],
                        "source_id": e["source_id"],
                        "target_id": e["target_id"],
                        "relation": e["relation"],
                        "phase": e["phase"],
                        "mandatory": bool(e["mandatory"]),
                        "metadata": json.loads(e["metadata_json"]),
                    }
                )

            placeholders = ",".join("?" for _ in node_ids)
            node_rows = conn.execute(
                f"SELECT * FROM kg_nodes WHERE node_id IN ({placeholders})",
                tuple(node_ids),
            ).fetchall()
            node_list = [
                {
                    "node_id": n["node_id"],
                    "node_type": n["node_type"],
                    "label": n["label"],
                    "jurisdiction": n["jurisdiction"],
                    "metadata": json.loads(n["metadata_json"]),
                }
                for n in node_rows
            ]

        return {
            "typology": code,
            "nodes": node_list,
            "edges": edge_list,
        }

    def evaluate_expediente_knowledge_graph(
        self, expediente: Expediente
    ) -> tuple[list[ActuacionModuloStatus], list[BloqueoSecuencialStatus]]:
        """Cruza el estado documental y técnico del expediente contra el Knowledge Graph.

        1. Determina todos los módulos (MOD-01..MOD-12) requeridos en Fase Ex-Ante y Ex-Post
           según la tipología edificatoria del expediente.
        2. Evalúa qué trámites de cada módulo están cubiertos por documentos aportados o validaciones HITL.
        3. Evalúa los 4 bloqueos críticos secuenciales (BLK-01 a BLK-04).
        4. Persiste la matriz en la tabla SQLite `expediente_actuaciones`.
        """
        data = self.load_catalog_dict()
        modules_catalog: dict[str, Any] = data.get("modules") or {}
        typ_cfg = self.get_typology_matrix(expediente.tipologia_edificatoria)

        if not typ_cfg:
            # Fallback por defecto a reforma/piso en bloque si no está clasificada
            typ_cfg = self.get_typology_matrix(TipologiaEdificatoria.VIVIENDA_REFORMA_PISO)

        ex_ante_map = {
            item["module"]: item for item in typ_cfg.get("ex_ante_modules", [])
        }
        ex_post_map = {
            item["module"]: item for item in typ_cfg.get("ex_post_modules", [])
        }

        # Si el inmueble tiene flag HPO activo, asegurar que MOD-12 esté incluido
        if expediente.inmueble.regimen_hpo and "MOD-12" not in ex_ante_map:
            ex_ante_map["MOD-12"] = {
                "module": "MOD-12",
                "requirement_summary": "Tramitación de Calificación Provisional de HPO ante la Agència de l'Habitatge.",
                "mandatory": True,
            }
            ex_post_map["MOD-12"] = {
                "module": "MOD-12",
                "requirement_summary": "Expedición de Calificación Definitiva de HPO y visado de contratos.",
                "mandatory": True,
            }

        all_mod_codes = sorted(set(ex_ante_map.keys()) | set(ex_post_map.keys()))
        present_doc_types = {d.doc_type.value for d in expediente.documentos}

        # Estado especial para MOD-10 cuando el registro ICAEN ya se ha completado o validado
        cee_registered = (
            expediente.paquete_registro.submission_reference is not None
            or "justificante_registro_icaen" in present_doc_types
            or "etiqueta_oficial" in present_doc_types
        )
        cee_calculated = (
            ("xml_cee" in present_doc_types and "pdf_cee" in present_doc_types)
            or expediente.borrador_tecnico.technician_validated
        )

        mod_statuses: list[ActuacionModuloStatus] = []
        completed_proc_ids: set[str] = set()

        for mod_code in all_mod_codes:
            mod_def = modules_catalog.get(mod_code, {})
            ea_req = ex_ante_map.get(mod_code)
            ep_req = ex_post_map.get(mod_code)

            if ea_req and ep_req:
                phase = FaseTemporalActuacion.AMBAS
            elif ea_req:
                phase = FaseTemporalActuacion.EX_ANTE
            else:
                phase = FaseTemporalActuacion.EX_POST

            mandatory = bool(
                (ea_req and ea_req.get("mandatory", True))
                or (ep_req and ep_req.get("mandatory", True))
            )

            comp_procs: list[str] = []
            pend_procs: list[str] = []

            # Evaluar trámites Ex-Ante
            ea_total = 0
            ea_done = 0
            if ea_req:
                for proc in mod_def.get("ex_ante_procedures", []):
                    cond = proc.get("condition")
                    if cond and not getattr(expediente.inmueble, cond, False):
                        continue
                    ea_total += 1
                    req_docs = set(proc.get("required_doc_types", []))
                    is_done = bool(req_docs and req_docs.intersection(present_doc_types))
                    if mod_code == "MOD-10" and cee_calculated:
                        is_done = True
                    if is_done:
                        ea_done += 1
                        completed_proc_ids.add(proc["id"])
                        comp_procs.append(f"[EX-ANTE] {proc['id']}: {proc['title']}")
                    elif proc.get("mandatory", True):
                        pend_procs.append(f"[EX-ANTE] {proc['id']}: {proc['title']}")

            # Evaluar trámites Ex-Post
            ep_total = 0
            ep_done = 0
            if ep_req:
                for proc in mod_def.get("ex_post_procedures", []):
                    cond = proc.get("condition")
                    if cond and not getattr(expediente.inmueble, cond, False):
                        continue
                    ep_total += 1
                    req_docs = set(proc.get("required_doc_types", []))
                    is_done = bool(req_docs and req_docs.intersection(present_doc_types))
                    if proc["id"] == "MOD-10-EP-01" and cee_calculated:
                        is_done = True
                    elif proc["id"] == "MOD-10-EP-02" and cee_registered:
                        is_done = True
                    if is_done:
                        ep_done += 1
                        completed_proc_ids.add(proc["id"])
                        comp_procs.append(f"[EX-POST] {proc['id']}: {proc['title']}")
                    elif proc.get("mandatory", True):
                        pend_procs.append(f"[EX-POST] {proc['id']}: {proc['title']}")

            if not ea_req:
                ea_status = "no_aplica"
            elif ea_total == 0 or ea_done >= ea_total:
                ea_status = "completado"
            elif ea_done > 0:
                ea_status = "en_curso"
            else:
                ea_status = "pendiente"

            if not ep_req:
                ep_status = "no_aplica"
            elif ep_total == 0 or ep_done >= ep_total:
                ep_status = "completado"
            elif ep_done > 0:
                ep_status = "en_curso"
            else:
                ep_status = "pendiente"

            mod_statuses.append(
                ActuacionModuloStatus(
                    module_code=mod_code,
                    title=mod_def.get("title", mod_code),
                    short_title=mod_def.get("short_title", mod_code),
                    phase=phase,
                    mandatory=mandatory,
                    ex_ante_summary=ea_req.get("requirement_summary") if ea_req else None,
                    ex_post_summary=ep_req.get("requirement_summary") if ep_req else None,
                    ex_ante_status=ea_status,
                    ex_post_status=ep_status,
                    competent_technicians=list(mod_def.get("competent_technicians", [])),
                    authorities=list(mod_def.get("authorities_ct", [])),
                    regulations=list(mod_def.get("regulations_ct", [])),
                    completed_procedures=comp_procs,
                    pending_procedures=pend_procs,
                )
            )

        # Evaluar los 4 bloqueos críticos secuenciales (BLK-01..BLK-04)
        typ_code = (
            expediente.tipologia_edificatoria.value
            if expediente.tipologia_edificatoria != TipologiaEdificatoria.NO_CLASIFICADA
            else "VIVIENDA_REFORMA_PISO"
        )
        gate_statuses: list[BloqueoSecuencialStatus] = []
        for dep in data.get("critical_dependencies", []):
            applies_to = dep.get("applies_to_typologies", [])
            if applies_to and typ_code not in applies_to and not (
                dep["id"] == "BLK-04-HABITABILIDAD-VENTAS" and expediente.inmueble.regimen_hpo
            ):
                continue

            missing_prereqs: list[str] = []
            satisfied_prereqs: list[str] = []
            for prereq in dep.get("required_prerequisites", []):
                only_typs = prereq.get("only_for_typologies", [])
                if only_typs and typ_code not in only_typs and not (
                    prereq["module"] == "MOD-12" and expediente.inmueble.regimen_hpo
                ):
                    continue
                proc_ids = prereq.get("procedure_ids", [])
                label = f"{prereq['module']} ({prereq['phase']}): {prereq['reason']}"
                if all(pid in completed_proc_ids for pid in proc_ids):
                    satisfied_prereqs.append(label)
                else:
                    missing_prereqs.append(label)

            is_blocked = len(missing_prereqs) > 0
            gate_statuses.append(
                BloqueoSecuencialStatus(
                    id=dep["id"],
                    title=dep["title"],
                    description=dep["description"].strip(),
                    target_module=dep["target_module"],
                    target_phase=dep["target_phase"],
                    gate_action=dep["gate_action"],
                    blocked=is_blocked,
                    missing_prerequisites=missing_prereqs,
                    satisfied_prerequisites=satisfied_prereqs,
                )
            )

        # Marcar módulos bloqueados si tienen un gate activo sobre ellos
        blocked_targets = {(g.target_module, g.target_phase) for g in gate_statuses if g.blocked}
        for ms in mod_statuses:
            if (ms.module_code, "EX_ANTE") in blocked_targets and ms.ex_ante_status == "pendiente":
                ms.ex_ante_status = "bloqueado"
            if (ms.module_code, "EX_POST") in blocked_targets and ms.ex_post_status == "pendiente":
                ms.ex_post_status = "bloqueado"

        expediente.modulos_actuacion = mod_statuses
        expediente.bloqueos_secuenciales = gate_statuses
        self._persist_expediente_actuaciones(expediente.id, typ_code, mod_statuses)
        return mod_statuses, gate_statuses

    def _persist_expediente_actuaciones(
        self,
        expediente_id: str,
        typ_code: str,
        mod_statuses: list[ActuacionModuloStatus],
    ) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM expediente_actuaciones WHERE expediente_id = ?",
                (expediente_id,),
            )
            for ms in mod_statuses:
                conn.execute(
                    """
                    INSERT INTO expediente_actuaciones (
                        expediente_id, module_code, tipologia, ex_ante_status, ex_post_status,
                        mandatory, completed_procedures_json, pending_procedures_json, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        expediente_id,
                        ms.module_code,
                        typ_code,
                        ms.ex_ante_status,
                        ms.ex_post_status,
                        1 if ms.mandatory else 0,
                        json.dumps(ms.completed_procedures, ensure_ascii=False),
                        json.dumps(ms.pending_procedures, ensure_ascii=False),
                        now,
                    ),
                )
            conn.commit()
