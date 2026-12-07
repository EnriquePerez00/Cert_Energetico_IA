"""Servidor MCP `ce3x-calc-server` para agentes de Certificación Energética (CE3X v3.2).

Expone 4 herramientas especializadas:
1. `parse_cadastral_data`: consulta Catastro (OVC) y determina año, normativa térmica y zona climática CTE.
2. `compile_ce3x_payload`: fusiona datos catastrales, visión HVAC y defaults de envolvente CE3X -> JSON + `.cex`.
3. `run_ce3x_headless`: ejecuta el motor CE3X (sintético CTE o Wine CLI) -> calificación, CO₂, mejoras y `.xml` MITECO.
4. `validate_miteco_xml`: valida un archivo XML oficial del MITECO contra la estructura DatosEnergeticosDelEdificio v2.1.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Literal, Optional

from mcp.server.mcpserver import MCPServer

from core.ce3x.engine import (
    compile_ce3x_payload_core,
    parse_cadastral_data_core,
)
from core.ce3x.manager import get_default_ce3x_manager
from core.ce3x.xml_generator import validate_miteco_xml_content

DEFAULT_WORK_DIR = Path(
    os.getenv("CE3X_WORK_DIR") or (Path(tempfile.gettempdir()) / "cert_energetico_ce3x")
)


def parse_cadastral_data(
    cadastral_reference: str,
    municipio: str = "",
    provincia: str = "",
    ccaa: str = "ES-CT",
) -> dict[str, Any]:
    """Obtiene año, geometría, m² construidos, normativa térmica y zona climática CTE desde Catastro."""
    model = parse_cadastral_data_core(
        cadastral_reference=cadastral_reference,
        municipio=municipio,
        provincia=provincia,
        ccaa=ccaa,
    )
    return model.model_dump(mode="json")


def compile_ce3x_payload(
    cadastral_data: dict[str, Any],
    hvac_systems: list[dict[str, Any]],
    useful_area: float,
    building_type: Literal["vivienda_bloque", "vivienda_unifamiliar", "terciario"] = "vivienda_bloque",
    cee_phase: Literal["existente", "proyecto", "edificio_terminado"] = "existente",
    envelope_overrides: Optional[dict[str, Any]] = None,
    catalogacion_patrimonial: bool = False,
    output_cex_path: Optional[str] = None,
) -> dict[str, Any]:
    """Fusiona datos catastrales, visión de instalaciones y defaults de envolvente en un schema CE3X validado y genera el .cex."""
    rc = str(cadastral_data.get("cadastral_reference") or "SIN_RC").strip().upper()
    target_cex = Path(output_cex_path) if output_cex_path else (DEFAULT_WORK_DIR / f"{rc}_ce3x.cex")

    payload, cex_path = compile_ce3x_payload_core(
        cadastral_data=cadastral_data,
        hvac_systems=hvac_systems,
        useful_area=useful_area,
        building_type=building_type,
        cee_phase=cee_phase,
        envelope_overrides=envelope_overrides,
        catalogacion_patrimonial=catalogacion_patrimonial,
        output_cex_path=target_cex,
    )
    return {
        "ce3x_project_file": str(cex_path),
        "payload": payload.model_dump(mode="json"),
    }


def run_ce3x_headless(
    ce3x_project_file: str,
    engine_mode: Literal["auto", "synthetic_cte", "wine_cli"] = "auto",
    output_dir: Optional[str] = None,
) -> dict[str, Any]:
    """Ejecuta el motor de cálculo CE3X v3.2 (arranque bajo demanda + búfer + auto-apagado 30s) sobre un archivo .cex."""
    resolved_mode = engine_mode or os.getenv("CE3X_ENGINE_MODE", "auto")
    if resolved_mode not in ("auto", "synthetic_cte", "wine_cli"):
        resolved_mode = "auto"
    result = get_default_ce3x_manager().calculate(
        ce3x_project_file,
        engine_mode=resolved_mode,  # type: ignore[arg-type]
        output_dir=output_dir,
    )
    return result.model_dump(mode="json")


def get_ce3x_engine_status() -> dict[str, Any]:
    """Devuelve el estado en vivo del motor bajo demanda CE3X (estado, workers, búfer y segundos hasta auto-apagado)."""
    return get_default_ce3x_manager().get_status()


def validate_miteco_xml(xml_path: str) -> dict[str, Any]:
    """Valida un archivo XML de intercambio oficial MITECO (DatosEnergeticosDelEdificio v2.1) y devuelve sus métricas."""
    path = Path(xml_path)
    if not path.exists():
        return {
            "valid": False,
            "errors": [f"Archivo XML no encontrado: {xml_path}"],
            "metrics": {},
        }
    content = path.read_text(encoding="utf-8")
    valid, errors, metrics = validate_miteco_xml_content(content)
    return {
        "valid": valid,
        "errors": errors,
        "metrics": metrics,
        "xml_path": str(path),
    }


def create_ce3x_mcp_server() -> MCPServer:
    """Construye y registra las herramientas en una instancia de MCPServer."""
    server = MCPServer(
        name="ce3x-calc-server",
        title="CE3X v3.2 Energy Certification MCP Server",
        description=(
            "Servidor MCP para orquestar el cálculo energético CE3X v3.2, "
            "enriquecimiento catastral, compilación de proyectos .cex y generación "
            "del archivo XML oficial MITECO para Certificados de Eficiencia Energética (CEE)."
        ),
        version="3.2.0",
    )
    server.add_tool(parse_cadastral_data)
    server.add_tool(compile_ce3x_payload)
    server.add_tool(run_ce3x_headless)
    server.add_tool(validate_miteco_xml)
    server.add_tool(get_ce3x_engine_status)
    return server
