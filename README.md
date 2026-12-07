# Cert_Energetico_IA — MVP v0.1

Plataforma web asistida por un enjambre de 6 agentes de IA (*agent swarm*) para automatizar la agregación documental, auditoría de coherencia, borrador técnico y tramitación guiada (*Human-in-the-Loop*) de **Certificados de Eficiencia Energética (CEE)** en España, arrancando con motor normativo para **Cataluña (ICAEN)** y reglas particularizadas para **Barcelona**, con arquitectura modular extensible a cualquier CC. AA. y municipio.

## Arquitectura

- `docs/PRD.md`: PRD oficial MVP v0.1.
- `schemas/expediente.v1.json`: Esquema JSON canónico del expediente.
- `packs/regulatory/`: Políticas declarativas YAML jerárquicas (`es-state` → `es-ct` → `barcelona`, + `_template` extensible).
- `connectors/filing/`: Interfaz `FilingConnector`, conector `es-ct-icaen` y stub genérico para otras CC. AA.
- `core/models/`: Modelos Pydantic v2 con trazabilidad por campo (*provenance*).
- `core/storage/sqlite_store.py`: Case State Store en SQLite + almacenamiento local de archivos.
- `core/llm/gemini_client.py`: Cliente `google-genai` (Gemini) con modo fallback determinista automático si no hay `GEMINI_API_KEY`.
- `core/swarm/`: Los 6 agentes (`CaseOrchestratorAgent`, `JurisdictionPolicyAgent`, `DocumentIntakeAgent`, `ConsistencyAuditorAgent`, `TechnicalCalcAgent`, `FilingCasuistryAgent`).
- `web/`: Interfaz Split-View (FastAPI + Jinja2 + HTMX + Tailwind CSS).

## Instalación y ejecución local

```bash
source .venv/bin/activate
pip install -e ".[dev]"

# (Opcional) Activar Gemini real copiando .env.example a .env y añadiendo GEMINI_API_KEY
cp .env.example .env

# Arrancar servidor web Split-View
uvicorn web.app:app --reload
```

Abrir en el navegador: http://127.0.0.1:8000

## Ejecutar pruebas E2E

```bash
pytest -v
```

## Motor CE3X v3.2 y Servidor MCP (`ce3x-calc-server`)

1. **Descargar e instalar CE3X v3.2 oficial (MITECO):**
```bash
.venv/bin/python scripts/install_ce3x.py
```
2. **Arrancar el servidor MCP en modo `stdio` (Claude / Cursor / agentes locales):**
```bash
.venv/bin/python -m mcp_servers.ce3x_server --transport stdio
```
3. **Arrancar el servidor MCP en modo `streamable-http` (puerto `8001`):**
```bash
.venv/bin/python -m mcp_servers.ce3x_server --transport streamable-http --host 127.0.0.1 --port 8001
```
Herramientas MCP expuestas: `parse_cadastral_data`, `compile_ce3x_payload`, `run_ce3x_headless` y `validate_miteco_xml`. Configuración cliente de ejemplo en `mcp_servers/ce3x_server/mcp_config.example.json`.
