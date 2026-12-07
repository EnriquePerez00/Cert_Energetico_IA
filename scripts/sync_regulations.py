#!/usr/bin/env python3
"""Capa 3 — Pipeline offline de verificación y reindexación de la Biblioteca Normativa Oficial.

Uso:
  python scripts/sync_regulations.py --verify --reindex
  python scripts/sync_regulations.py --check-remote --reindex
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import httpx
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.storage.regulatory_store import RegulatoryStore
from core.storage.sqlite_store import SQLiteCaseStore


def verify_local_corpus(manifest_path: Path, write_hashes: bool = False) -> list[dict[str, str]]:
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    corpus_dir = manifest_path.parent
    report: list[dict[str, str]] = []
    changed = False

    for doc in manifest.get("documents", []):
        f_path = corpus_dir / doc["file"]
        if not f_path.exists():
            report.append({"norm_id": doc["norm_id"], "status": "MISSING_FILE", "sha256": ""})
            continue
        actual_hash = hashlib.sha256(f_path.read_bytes()).hexdigest()
        recorded_hash = doc.get("sha256")
        if recorded_hash and recorded_hash != actual_hash:
            status = "HASH_CHANGED"
        elif not recorded_hash:
            status = "HASH_RECORDED"
        else:
            status = "OK"

        if write_hashes and recorded_hash != actual_hash:
            doc["sha256"] = actual_hash
            changed = True

        report.append({"norm_id": doc["norm_id"], "status": status, "sha256": actual_hash[:12]})

    if write_hashes and changed:
        manifest_path.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
    return report


def check_remote_urls(manifest_path: Path, timeout_s: float = 8.0) -> list[dict[str, str]]:
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    results: list[dict[str, str]] = []
    with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
        for doc in manifest.get("documents", []):
            url = doc.get("url_oficial", "")
            if not url:
                continue
            try:
                resp = client.head(url)
                if resp.status_code >= 400:
                    resp = client.get(url)
                results.append(
                    {
                        "norm_id": doc["norm_id"],
                        "http_status": str(resp.status_code),
                        "last_modified": resp.headers.get("last-modified", "N/D"),
                        "etag": resp.headers.get("etag", "N/D"),
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "norm_id": doc["norm_id"],
                        "http_status": f"ERROR ({type(exc).__name__})",
                        "last_modified": "N/D",
                        "etag": "N/D",
                    }
                )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Verificación y reindexación offline del corpus normativo.")
    parser.add_argument("--verify", action="store_true", help="Verifica integridad SHA-256 del corpus local.")
    parser.add_argument("--write-hashes", action="store_true", help="Actualiza sha256 en manifest.yaml.")
    parser.add_argument("--check-remote", action="store_true", help="Comprueba cabeceras HTTP de URLs oficiales.")
    parser.add_argument("--reindex", action="store_true", help="Reconstruye el índice SQLite FTS5 + híbrido.")
    parser.add_argument("--data-dir", default=None, help="Directorio de datos SQLite (por defecto ./data).")
    args = parser.parse_args()

    manifest_path = REPO_ROOT / "packs" / "regulatory" / "corpus" / "manifest.yaml"

    if args.verify or args.write_hashes or not (args.check_remote or args.reindex):
        print("== Verificación del corpus local ==")
        for row in verify_local_corpus(manifest_path, write_hashes=args.write_hashes):
            print(f"  - {row['norm_id']}: {row['status']} (sha256={row['sha256']}...)")

    if args.check_remote:
        print("\n== Comprobación de URLs oficiales ==")
        for row in check_remote_urls(manifest_path):
            print(
                f"  - {row['norm_id']}: HTTP={row['http_status']} | "
                f"Last-Modified={row['last_modified']} | ETag={row['etag']}"
            )

    if args.reindex:
        store = SQLiteCaseStore(data_dir=args.data_dir)
        reg = RegulatoryStore(db_path=store.db_path)
        stats = reg.sync_index(force=True)
        print(
            f"\n== Reindexación SQLite completada ==\n"
            f"  DB: {store.db_path}\n"
            f"  Documentos: {stats['documents']} | Chunks indexados: {stats['chunks']}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
