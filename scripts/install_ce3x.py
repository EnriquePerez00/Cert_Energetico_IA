#!/usr/bin/env python3
"""Descarga e instala CE3X v3.2 oficial del MITECO en tools/ce3x/bin/."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CE3X_DIR = REPO_ROOT / "tools" / "ce3x"
CE3X_BIN_DIR = CE3X_DIR / "bin"
CE3X_MANIFEST_PATH = CE3X_DIR / "manifest.json"

CE3X_VERSION = "3.2"
CE3X_OFFICIAL_ZIP_URL = (
    "https://www.miteco.gob.es/content/dam/miteco/es/energia/eficiencia/"
    "certificacionenergetica/documentosreconocidos/procedimientoscertificacion/"
    "ce3x/CE3Xv3.2.zip"
)
MITECO_DOCS_URL = (
    "https://www.miteco.gob.es/es/energia/eficiencia/certificacion-energetica/"
    "documentos-reconocidos/procedimientos-certificacion-proyecto-terminados.html"
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_runtime_capabilities() -> dict[str, object]:
    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "docker_available": shutil.which("docker") is not None,
        "wine_available": (shutil.which("wine") or shutil.which("wine64")) is not None,
        "recommended_engine_mode": (
            "wine_cli"
            if (shutil.which("wine") or shutil.which("wine64") or shutil.which("docker"))
            else "synthetic_cte"
        ),
    }


def download_and_install_ce3x(force: bool = False) -> dict[str, object]:
    CE3X_BIN_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = CE3X_BIN_DIR / f"CE3Xv{CE3X_VERSION}.zip"

    if force or not zip_path.exists():
        print(f"[CE3X] Descargando CE3X v{CE3X_VERSION} desde MITECO...")
        req = urllib.request.Request(
            CE3X_OFFICIAL_ZIP_URL,
            headers={"User-Agent": "CertEnergeticoIA/0.1 (MITECO CE3X Installer)"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp, zip_path.open("wb") as out:
            shutil.copyfileobj(resp, out)
        print(f"[CE3X] Descargado: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} MB)")
    else:
        print(f"[CE3X] Archivo ZIP ya existe: {zip_path}")

    extract_dir = CE3X_BIN_DIR / f"CE3Xv{CE3X_VERSION}"
    extract_dir.mkdir(parents=True, exist_ok=True)

    extracted_files: list[dict[str, object]] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extract_dir)
        for member in zf.namelist():
            target = extract_dir / member
            if target.is_file():
                extracted_files.append(
                    {
                        "name": member,
                        "relative_path": str(target.relative_to(REPO_ROOT)),
                        "size_bytes": target.stat().st_size,
                        "sha256": sha256_file(target),
                    }
                )

    installer_exe = next(
        (f["relative_path"] for f in extracted_files if str(f["name"]).lower().endswith(".exe")),
        None,
    )
    runtime = detect_runtime_capabilities()
    manifest = {
        "tool": "CE3X",
        "version": CE3X_VERSION,
        "status": "vigente_miteco",
        "source_url": CE3X_OFFICIAL_ZIP_URL,
        "docs_url": MITECO_DOCS_URL,
        "installed_at": datetime.now(timezone.utc).isoformat(),
        "zip_path": str(zip_path.relative_to(REPO_ROOT)),
        "zip_size_bytes": zip_path.stat().st_size,
        "zip_sha256": sha256_file(zip_path),
        "installer_exe": installer_exe,
        "extracted_files": extracted_files,
        "xsd_schema": "tools/ce3x/schemas/DatosEnergeticosDelEdificio_v2.1.xsd",
        "runtime": runtime,
    }
    CE3X_MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[CE3X] Manifiesto guardado en {CE3X_MANIFEST_PATH}")
    print(f"[CE3X] Modo de motor recomendado en este host: {runtime['recommended_engine_mode']}")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Descarga e instala CE3X v3.2 oficial del MITECO.")
    parser.add_argument("--force", action="store_true", help="Re-descargar el ZIP aunque ya exista.")
    args = parser.parse_args()
    download_and_install_ce3x(force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
