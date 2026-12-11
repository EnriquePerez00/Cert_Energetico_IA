"""Case State Store sobre SQLite + almacenamiento local de adjuntos."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Optional

from core.models.expediente import Expediente, utc_now_iso
from core.models.user_profile import PerfilUsuario
from core.storage.knowledge_graph import KnowledgeGraphStore
from core.storage.regulatory_store import RegulatoryStore


class SQLiteCaseStore:
    """Persistencia local del expediente canónico, Knowledge Graph, Biblioteca Normativa y archivos adjuntos."""

    def __init__(self, data_dir: Optional[str | Path] = None) -> None:
        default_dir = "/tmp/cert_energetico_ia_data" if os.getenv("VERCEL") else "./data"
        base_dir = Path(data_dir or os.getenv("CEE_DATA_DIR", default_dir))
        self.data_dir = base_dir
        self.uploads_dir = self.data_dir / "uploads"
        self.db_path = self.data_dir / "cases.db"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self.kg = KnowledgeGraphStore(db_path=self.db_path)
        self.regulatory = RegulatoryStore(db_path=self.db_path)
        # Nuevos stores de telemetría y autenticación
        from core.storage.telemetry_store import TelemetryStore
        from core.storage.auth_store import AuthStore
        self.telemetry = TelemetryStore(db_path=self.db_path)
        self.auth = AuthStore(db_path=self.db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS expedientes (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT,
                    titulo TEXT NOT NULL,
                    familia TEXT NOT NULL,
                    ccaa TEXT NOT NULL,
                    municipio TEXT NOT NULL,
                    estado TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    deleted_at TEXT DEFAULT NULL
                )
                """
            )
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(expedientes)").fetchall()
            }
            if "deleted_at" not in cols:
                conn.execute("ALTER TABLE expedientes ADD COLUMN deleted_at TEXT DEFAULT NULL")
            if "owner_id" not in cols:
                conn.execute("ALTER TABLE expedientes ADD COLUMN owner_id TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_expedientes_owner_id ON expedientes(owner_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_profile (
                    id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save(self, expediente: Expediente) -> Expediente:
        expediente.updated_at = utc_now_iso()
        payload = expediente.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO expedientes (
                    id, owner_id, titulo, familia, ccaa, municipio, estado, created_at, updated_at, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner_id = excluded.owner_id,
                    titulo = excluded.titulo,
                    familia = excluded.familia,
                    ccaa = excluded.ccaa,
                    municipio = excluded.municipio,
                    estado = excluded.estado,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (
                    expediente.id,
                    expediente.owner_id,
                    expediente.titulo,
                    expediente.familia.value,
                    expediente.inmueble.ccaa,
                    expediente.inmueble.municipio,
                    expediente.estado.value,
                    expediente.created_at,
                    expediente.updated_at,
                    payload,
                ),
            )
            conn.commit()
        return expediente

    def get(self, expediente_id: str) -> Optional[Expediente]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM expedientes WHERE id = ?",
                (expediente_id,),
            ).fetchone()
        if not row:
            return None
        return Expediente.model_validate_json(row["payload_json"])

    def list_all(self, include_deleted: bool = False) -> list[Expediente]:
        with self._connect() as conn:
            if include_deleted:
                rows = conn.execute(
                    "SELECT payload_json FROM expedientes ORDER BY updated_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT payload_json FROM expedientes WHERE deleted_at IS NULL ORDER BY updated_at DESC"
                ).fetchall()
        return [Expediente.model_validate_json(r["payload_json"]) for r in rows]

    def list_active_page(self, limit: int = 10, offset: int = 0) -> tuple[list[Expediente], int]:
        safe_limit = max(1, min(limit, 100))
        safe_offset = max(0, offset)
        with self._connect() as conn:
            total_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM expedientes WHERE deleted_at IS NULL"
            ).fetchone()
            total = int(total_row["cnt"]) if total_row else 0
            rows = conn.execute(
                """
                SELECT payload_json FROM expedientes
                WHERE deleted_at IS NULL
                ORDER BY updated_at DESC
                LIMIT ? OFFSET ?
                """,
                (safe_limit, safe_offset),
            ).fetchall()
        return [Expediente.model_validate_json(r["payload_json"]) for r in rows], total

    def soft_delete(self, expediente_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE expedientes SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
                (utc_now_iso(), expediente_id),
            )
            conn.commit()
        return cur.rowcount > 0

    def find_by_code(self, code: str) -> Optional[Expediente]:
        normalized = code.strip().upper()
        if not normalized:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM expedientes WHERE UPPER(id) = ? LIMIT 1",
                (normalized,),
            ).fetchone()
            if not row:
                row = conn.execute(
                    """
                    SELECT payload_json FROM expedientes
                    WHERE UPPER(id) LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (f"%{normalized}%",),
                ).fetchone()
        if not row:
            return None
        return Expediente.model_validate_json(row["payload_json"])

    def delete(self, expediente_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM expedientes WHERE id = ?", (expediente_id,))
            conn.execute("DELETE FROM expediente_actuaciones WHERE expediente_id = ?", (expediente_id,))
            conn.commit()
        return cur.rowcount > 0

    def get_user_profile(self, user_id: str = "default") -> PerfilUsuario:
        """Obtiene el perfil de un usuario. Por defecto usa 'default' para compatibilidad."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM user_profile WHERE id = ?",
                (user_id,),
            ).fetchone()
        if not row:
            return PerfilUsuario()
        try:
            return PerfilUsuario.model_validate_json(row["payload_json"])
        except Exception:
            return PerfilUsuario()

    def save_user_profile(self, profile: PerfilUsuario, user_id: str = "default") -> PerfilUsuario:
        """Guarda el perfil de un usuario. Por defecto usa 'default' para compatibilidad."""
        profile.updated_at = utc_now_iso()
        payload = profile.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_profile (id, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (user_id, payload, profile.updated_at),
            )
            conn.commit()
        return profile

    def save_upload(self, expediente_id: str, filename: str, content: bytes) -> Path:
        safe_name = Path(filename).name.replace(" ", "_")
        case_dir = self.uploads_dir / expediente_id
        case_dir.mkdir(parents=True, exist_ok=True)
        dest = case_dir / safe_name
        # Avoid overwriting identically named files by suffixing if needed
        if dest.exists():
            stem = dest.stem
            suffix = dest.suffix
            idx = 1
            while (case_dir / f"{stem}_{idx}{suffix}").exists():
                idx += 1
            dest = case_dir / f"{stem}_{idx}{suffix}"
        dest.write_bytes(content)
        return dest

    def export_canonical_schema(self, output_path: str | Path) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        schema = Expediente.model_json_schema()
        out.write_text(json.dumps(schema, indent=2, ensure_ascii=False), encoding="utf-8")
        return out
