"""Tool/Skill: DocumentVaultTool — Almacenamiento y acceso seguro a documentos asociados al expediente."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from core.models.expediente import Documento, Expediente
from core.storage.sqlite_store import SQLiteCaseStore


@dataclass
class StoredDocumentHandle:
    file_path: Path
    size_bytes: int
    sha256: str


class DocumentVaultTool:
    """Gestiona el almacenamiento y lectura de archivos adjuntos vinculados a cada expediente."""

    name = "document_vault"
    description = (
        "Almacena archivos (PDF, imágenes, planos, recibos IBI, XML) asociados a un expediente, "
        "calcula su huella SHA-256, lista los documentos del caso y permite al agente leer su contenido."
    )

    def __init__(self, store: Optional[SQLiteCaseStore] = None) -> None:
        self.store = store

    def store_document(
        self,
        expediente_id: str,
        filename: str,
        content_bytes: bytes,
        *,
        existing_path: Optional[str] = None,
    ) -> StoredDocumentHandle:
        """Almacena un documento en el directorio del expediente y devuelve sus metadatos."""
        sha256 = hashlib.sha256(content_bytes).hexdigest()
        size_bytes = len(content_bytes)

        if existing_path:
            path = Path(existing_path)
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content_bytes)
            return StoredDocumentHandle(file_path=path, size_bytes=size_bytes, sha256=sha256)

        if self.store is not None:
            saved_path = self.store.save_upload(expediente_id, filename, content_bytes)
            return StoredDocumentHandle(file_path=saved_path, size_bytes=size_bytes, sha256=sha256)

        fallback_dir = Path("./data/uploads") / expediente_id
        fallback_dir.mkdir(parents=True, exist_ok=True)
        dest = fallback_dir / Path(filename).name.replace(" ", "_")
        dest.write_bytes(content_bytes)
        return StoredDocumentHandle(file_path=dest, size_bytes=size_bytes, sha256=sha256)

    def list_case_documents(self, expediente: Expediente) -> list[dict[str, Any]]:
        """Devuelve el inventario de documentos asociados al expediente."""
        return [
            {
                "doc_id": d.id,
                "filename": d.filename,
                "doc_type": d.doc_type.value,
                "mime_type": d.mime_type,
                "size_bytes": d.size_bytes,
                "sha256": d.sha256,
                "validation_status": d.validation_status.value,
                "extracted_keys": list(d.extracted_fields.keys()),
                "exists_on_disk": bool(d.file_path and Path(d.file_path).exists()),
            }
            for d in expediente.documentos
        ]

    def read_document_bytes(self, expediente: Expediente, doc_id: str) -> Optional[bytes]:
        """Lee el contenido binario de un documento almacenado del expediente."""
        doc = self.get_document_metadata(expediente, doc_id)
        if not doc or not doc.file_path:
            return None
        p = Path(doc.file_path)
        if not p.exists():
            return None
        return p.read_bytes()

    def read_document_text(self, expediente: Expediente, doc_id: str) -> Optional[str]:
        """Lee el contenido textual (UTF-8) de un documento almacenado del expediente."""
        raw = self.read_document_bytes(expediente, doc_id)
        if raw is None:
            return None
        return raw.decode("utf-8", errors="ignore")

    def get_document_metadata(self, expediente: Expediente, doc_id: str) -> Optional[Documento]:
        for d in expediente.documentos:
            if d.id == doc_id:
                return d
        return None
