"""Capa 2 — Almacén e índice híbrido (SQLite FTS5 + similitud semántica local) del Corpus Normativo.

Indexa los textos oficiales consolidados en Markdown estructurado (`packs/regulatory/corpus/`)
por jerarquía Norma -> Capítulo/Título -> Artículo/Anexo, permitiendo:
  1. Búsqueda híbrida (BM25 vía SQLite FTS5 + similitud coseno local TF-IDF sin dependencias externas).
  2. Recuperación exacta por `norm_id` + `article_ref`.
  3. Carga de tablas paramétricas de Capa 1 (`packs/regulatory/es-ct/*.yaml`).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml


STOPWORDS_ES_CA = {
    "de", "la", "el", "en", "y", "a", "los", "las", "del", "al", "un", "una", "por", "para",
    "con", "sin", "que", "se", "su", "sus", "o", "u", "es", "son", "como", "mas", "pero",
    "este", "esta", "estos", "estas", "si", "no", "lo", "le", "les", "entre", "sobre", "ante",
    "dels", "els", "les", "amb", "per", "que", "mes", "tot", "tots", "tota", "totes", "una",
}

TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.IGNORECASE)


def _normalize_text(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return norm.lower()


def _tokenize(text: str) -> list[str]:
    norm = _normalize_text(text)
    return [t for t in TOKEN_RE.findall(norm) if t not in STOPWORDS_ES_CA]


def _compute_tf_vector(text: str) -> dict[str, float]:
    tokens = _tokenize(text)
    if not tokens:
        return {}
    counts = Counter(tokens)
    total = float(len(tokens))
    return {k: (1.0 + math.log(v)) / math.sqrt(total) for k, v in counts.items()}


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    common = set(vec_a.keys()) & set(vec_b.keys())
    if not common:
        return 0.0
    dot = sum(vec_a[k] * vec_b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class RegulatoryChunkHit:
    chunk_id: str
    norm_id: str
    titulo: str
    ambito: str
    procedimientos: list[str]
    article_ref: str
    section_path: str
    content: str
    fecha_consolidacion: str
    url_oficial: str
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "norm_id": self.norm_id,
            "titulo": self.titulo,
            "ambito": self.ambito,
            "procedimientos": self.procedimientos,
            "article_ref": self.article_ref,
            "section_path": self.section_path,
            "content": self.content,
            "fecha_consolidacion": self.fecha_consolidacion,
            "url_oficial": self.url_oficial,
            "score": round(self.score, 4),
        }

    @property
    def citation(self) -> str:
        return f"{self.norm_id} · {self.article_ref}"


class RegulatoryStore:
    """Almacén local SQLite (FTS5 + scoring híbrido) para la biblioteca normativa oficial."""

    PARAMETRIC_FILES: dict[str, str] = {
        "orpimo": "es-ct/barcelona_orpimo.yaml",
        "habitabilidad": "es-ct/habitabilidad_141_2012.yaml",
        "ite": "es-ct/ite_67_2015.yaml",
        "eficiencia_energetica": "es-ct/eficiencia_energetica_rules.yaml",
    }

    def __init__(
        self,
        db_path: str | Path,
        packs_root: Optional[str | Path] = None,
    ) -> None:
        self.db_path = Path(db_path)
        default_packs = Path(__file__).resolve().parents[2] / "packs" / "regulatory"
        self.packs_root = Path(packs_root) if packs_root else default_packs
        self.corpus_dir = self.packs_root / "corpus"
        self.manifest_path = self.corpus_dir / "manifest.yaml"
        self._parametric_cache: dict[str, dict[str, Any]] = {}
        self._init_tables()
        self.sync_index()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_tables(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS reg_documents (
                    norm_id TEXT PRIMARY KEY,
                    titulo TEXT NOT NULL,
                    ambito TEXT NOT NULL,
                    procedimientos_json TEXT NOT NULL,
                    organismo TEXT NOT NULL,
                    url_oficial TEXT NOT NULL,
                    fecha_consolidacion TEXT NOT NULL,
                    vigente INTEGER NOT NULL DEFAULT 1,
                    file_name TEXT NOT NULL,
                    sha256 TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reg_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    norm_id TEXT NOT NULL,
                    ambito TEXT NOT NULL,
                    procedimientos_json TEXT NOT NULL,
                    section_path TEXT NOT NULL,
                    article_ref TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tf_vector_json TEXT NOT NULL,
                    FOREIGN KEY(norm_id) REFERENCES reg_documents(norm_id)
                );

                CREATE INDEX IF NOT EXISTS idx_reg_chunks_norm ON reg_chunks(norm_id);
                CREATE INDEX IF NOT EXISTS idx_reg_chunks_ambito ON reg_chunks(ambito);

                CREATE VIRTUAL TABLE IF NOT EXISTS reg_chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    norm_id,
                    article_ref,
                    section_path,
                    content,
                    tokenize = 'unicode61 remove_diacritics 2'
                );
                """
            )
            conn.commit()

    def load_manifest(self) -> dict[str, Any]:
        if not self.manifest_path.exists():
            return {"documents": []}
        return yaml.safe_load(self.manifest_path.read_text(encoding="utf-8")) or {"documents": []}

    def load_parametric_rules(self, domain: str) -> dict[str, Any]:
        key = domain.strip().lower()
        if key in self._parametric_cache:
            return self._parametric_cache[key]
        rel = self.PARAMETRIC_FILES.get(key)
        if not rel:
            return {}
        path = self.packs_root / rel
        if not path.exists():
            return {}
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        self._parametric_cache[key] = data
        return data

    @staticmethod
    def parse_markdown_chunks(norm_id: str, md_text: str) -> list[dict[str, str]]:
        """Divide un reglamento Markdown jerárquicamente por Norma (#) -> Sección (##) -> Artículo (###)."""
        h1 = norm_id
        h2 = ""
        current_h3 = ""
        buffer: list[str] = []
        chunks: list[dict[str, str]] = []

        def flush() -> None:
            nonlocal buffer
            body = "\n".join(buffer).strip()
            if not body:
                buffer = []
                return
            art_ref = current_h3 or h2 or "Disposición General"
            sec_path = " > ".join(p for p in (h1, h2, current_h3) if p)
            slug = re.sub(r"[^a-z0-9]+", "_", _normalize_text(art_ref)).strip("_")[:48]
            chunk_id = f"{norm_id}::{len(chunks)+1:03d}_{slug}"
            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "article_ref": art_ref,
                    "section_path": sec_path,
                    "content": body,
                }
            )
            buffer = []

        for raw_line in md_text.splitlines():
            line = raw_line.rstrip()
            if line.startswith("# "):
                flush()
                h1 = line[2:].strip()
                h2 = ""
                current_h3 = ""
            elif line.startswith("## "):
                flush()
                h2 = line[3:].strip()
                current_h3 = ""
            elif line.startswith("### "):
                flush()
                current_h3 = line[4:].strip()
            else:
                buffer.append(line)
        flush()
        return chunks

    def sync_index(self, force: bool = False) -> dict[str, int]:
        """Sincroniza el índice SQLite (reg_documents, reg_chunks, reg_chunks_fts) si cambió algún archivo."""
        manifest = self.load_manifest()
        docs = manifest.get("documents") or []
        if not docs:
            return {"documents": 0, "chunks": 0, "updated_docs": 0}

        updated_docs = 0
        with self._connect() as conn:
            existing_hashes = {
                row["norm_id"]: row["sha256"]
                for row in conn.execute("SELECT norm_id, sha256 FROM reg_documents").fetchall()
            }

            for doc in docs:
                norm_id = doc["norm_id"]
                md_path = self.corpus_dir / doc["file"]
                if not md_path.exists():
                    continue
                file_hash = _sha256_file(md_path)
                if not force and existing_hashes.get(norm_id) == file_hash:
                    continue

                updated_docs += 1
                md_text = md_path.read_text(encoding="utf-8")
                chunks = self.parse_markdown_chunks(norm_id, md_text)
                procs_json = json.dumps(doc.get("procedimientos", []), ensure_ascii=False)

                conn.execute(
                    """
                    INSERT INTO reg_documents (
                        norm_id, titulo, ambito, procedimientos_json, organismo,
                        url_oficial, fecha_consolidacion, vigente, file_name, sha256
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(norm_id) DO UPDATE SET
                        titulo = excluded.titulo,
                        ambito = excluded.ambito,
                        procedimientos_json = excluded.procedimientos_json,
                        organismo = excluded.organismo,
                        url_oficial = excluded.url_oficial,
                        fecha_consolidacion = excluded.fecha_consolidacion,
                        vigente = excluded.vigente,
                        file_name = excluded.file_name,
                        sha256 = excluded.sha256
                    """,
                    (
                        norm_id,
                        doc["titulo"],
                        doc.get("ambito", "ES"),
                        procs_json,
                        doc.get("organismo", ""),
                        doc.get("url_oficial", ""),
                        doc.get("fecha_consolidacion", ""),
                        1 if doc.get("vigente", True) else 0,
                        doc["file"],
                        file_hash,
                    ),
                )

                # Limpiar chunks previos de esta norma
                conn.execute("DELETE FROM reg_chunks WHERE norm_id = ?", (norm_id,))
                conn.execute("DELETE FROM reg_chunks_fts WHERE norm_id = ?", (norm_id,))

                for ch in chunks:
                    full_for_vec = f"{doc['titulo']} {ch['article_ref']} {ch['section_path']} {ch['content']}"
                    tf_vec = _compute_tf_vector(full_for_vec)
                    conn.execute(
                        """
                        INSERT INTO reg_chunks (
                            chunk_id, norm_id, ambito, procedimientos_json,
                            section_path, article_ref, content, tf_vector_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ch["chunk_id"],
                            norm_id,
                            doc.get("ambito", "ES"),
                            procs_json,
                            ch["section_path"],
                            ch["article_ref"],
                            ch["content"],
                            json.dumps(tf_vec, ensure_ascii=False),
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO reg_chunks_fts (chunk_id, norm_id, article_ref, section_path, content)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            ch["chunk_id"],
                            norm_id,
                            ch["article_ref"],
                            ch["section_path"],
                            ch["content"],
                        ),
                    )

            conn.commit()
            doc_cnt = conn.execute("SELECT COUNT(*) FROM reg_documents").fetchone()[0]
            chunk_cnt = conn.execute("SELECT COUNT(*) FROM reg_chunks").fetchone()[0]

        return {"documents": doc_cnt, "chunks": chunk_cnt, "updated_docs": updated_docs}

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            docs = conn.execute(
                "SELECT norm_id, titulo, ambito, fecha_consolidacion, vigente FROM reg_documents ORDER BY norm_id"
            ).fetchall()
            chunk_cnt = conn.execute("SELECT COUNT(*) FROM reg_chunks").fetchone()[0]
        return {
            "documents_count": len(docs),
            "chunks_count": chunk_cnt,
            "documents": [dict(d) for d in docs],
        }

    def get_article(self, norm_id: str, article_ref: str) -> Optional[RegulatoryChunkHit]:
        """Recuperación exacta o por subcadena de un artículo/anexo dentro de una norma."""
        norm_q = norm_id.strip().upper()
        art_q = _normalize_text(article_ref).strip()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.*, d.titulo, d.fecha_consolidacion, d.url_oficial
                FROM reg_chunks c
                JOIN reg_documents d ON d.norm_id = c.norm_id
                WHERE UPPER(c.norm_id) = ?
                """,
                (norm_q,),
            ).fetchall()

        best: Optional[tuple[float, sqlite3.Row]] = None
        for r in rows:
            ref_norm = _normalize_text(r["article_ref"])
            if art_q == ref_norm:
                best = (2.0, r)
                break
            if art_q in ref_norm:
                score = 1.5 - (len(ref_norm) - len(art_q)) * 0.001
                if best is None or score > best[0]:
                    best = (score, r)
            elif all(tok in ref_norm for tok in _tokenize(art_q)):
                score = 1.0
                if best is None or score > best[0]:
                    best = (score, r)

        if best is None:
            return None
        r = best[1]
        return RegulatoryChunkHit(
            chunk_id=r["chunk_id"],
            norm_id=r["norm_id"],
            titulo=r["titulo"],
            ambito=r["ambito"],
            procedimientos=json.loads(r["procedimientos_json"]),
            article_ref=r["article_ref"],
            section_path=r["section_path"],
            content=r["content"],
            fecha_consolidacion=r["fecha_consolidacion"],
            url_oficial=r["url_oficial"],
            score=best[0],
        )

    def search_hybrid(
        self,
        query: str,
        *,
        jurisdiction: Optional[str] = None,
        procedure_type: Optional[str] = None,
        top_k: int = 5,
    ) -> list[RegulatoryChunkHit]:
        """Búsqueda híbrida: combina FTS5 (BM25) + similitud coseno local TF-IDF."""
        tokens = _tokenize(query)
        if not tokens:
            return []

        query_vec = _compute_tf_vector(query)

        # Ámbitos compatibles jerárquicamente (ES-CT-BCN incluye ES-CT y ES)
        allowed_ambitos: Optional[set[str]] = None
        if jurisdiction:
            j = jurisdiction.strip().upper()
            if j == "ES-CT-BCN":
                allowed_ambitos = {"ES", "ES-CT", "ES-CT-BCN"}
            elif j == "ES-CT":
                allowed_ambitos = {"ES", "ES-CT"}
            else:
                allowed_ambitos = {"ES", j}

        fts_scores: dict[str, float] = {}
        fts_query = " OR ".join(f'"{t}"*' for t in tokens[:10])

        with self._connect() as conn:
            try:
                fts_rows = conn.execute(
                    """
                    SELECT chunk_id, bm25(reg_chunks_fts) AS rank
                    FROM reg_chunks_fts
                    WHERE reg_chunks_fts MATCH ?
                    ORDER BY rank
                    LIMIT 30
                    """,
                    (fts_query,),
                ).fetchall()
                for fr in fts_rows:
                    # bm25 en SQLite es negativo (más negativo = mejor relevancia)
                    fts_scores[fr["chunk_id"]] = 1.0 / (1.0 + max(0.0, float(-fr["rank"]) * -1.0 if fr["rank"] > 0 else 0.0)) + min(3.0, abs(float(fr["rank"]))) * 0.25
            except sqlite3.OperationalError:
                fts_scores = {}

            rows = conn.execute(
                """
                SELECT c.*, d.titulo, d.fecha_consolidacion, d.url_oficial
                FROM reg_chunks c
                JOIN reg_documents d ON d.norm_id = c.norm_id
                WHERE d.vigente = 1
                """
            ).fetchall()

        hits: list[RegulatoryChunkHit] = []
        for r in rows:
            if allowed_ambitos and r["ambito"].upper() not in allowed_ambitos:
                continue
            procs = json.loads(r["procedimientos_json"])
            if procedure_type and procedure_type.lower() not in [p.lower() for p in procs]:
                continue

            vec = json.loads(r["tf_vector_json"])
            sem_score = _cosine_similarity(query_vec, vec)
            lex_score = fts_scores.get(r["chunk_id"], 0.0)

            combined = (0.55 * sem_score) + (0.45 * min(1.0, lex_score))
            if combined <= 0.03:
                continue

            hits.append(
                RegulatoryChunkHit(
                    chunk_id=r["chunk_id"],
                    norm_id=r["norm_id"],
                    titulo=r["titulo"],
                    ambito=r["ambito"],
                    procedimientos=procs,
                    article_ref=r["article_ref"],
                    section_path=r["section_path"],
                    content=r["content"],
                    fecha_consolidacion=r["fecha_consolidacion"],
                    url_oficial=r["url_oficial"],
                    score=combined,
                )
            )

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]
