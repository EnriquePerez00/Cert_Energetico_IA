"""Case State Store sobre SQLite + almacenamiento local de adjuntos."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Optional

from core.models.expediente import Expediente, utc_now_iso


class SQLiteCaseStore:
    """Persistencia local del expediente canónico y sus archivos adjuntos."""

    def __init__(self, data_dir: Optional[str | Path] = None) -> None:
        base_dir = Path(data_dir or os.getenv("CEE_DATA_DIR", "./data"))
        self.data_dir = base_dir
        self.uploads_dir = self.data_dir / "uploads"
        self.db_path = self.data_dir / "cases.db"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS expedientes (
                    id TEXT PRIMARY KEY,
                    titulo TEXT NOT NULL,
                    familia TEXT NOT NULL,
                    ccaa TEXT NOT NULL,
                    municipio TEXT NOT NULL,
                    estado TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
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
                    id, titulo, familia, ccaa, municipio, estado, created_at, updated_at, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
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

    def list_all(self) -> list[Expediente]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM expedientes ORDER BY updated_at DESC"
            ).fetchall()
        return [Expediente.model_validate_json(r["payload_json"]) for r in rows]

    def delete(self, expediente_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM expedientes WHERE id = ?", (expediente_id,))
            conn.commit()
        return cur.rowcount > 0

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
