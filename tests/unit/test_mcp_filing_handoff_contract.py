"""Tests unitarios del contrato de hand-off MCP hacia Jano.IA (Fase 4 pendiente) y recepción Fase 5."""

from __future__ import annotations

from pathlib import Path

from core.llm.gemini_client import GeminiClient
from core.models.expediente import EstadoExpediente
from core.models.mcp_filing import JanoMcpServerConfig
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from tests.test_reports_and_signing import _build_minimal_pades_pdf, _make_bcn_case


def test_jano_mcp_config_reads_dedicated_user_secret_and_masks_public_dict(monkeypatch):
    monkeypatch.setenv("JANO_MCP_USER", "cert-energetico-ia-swarm")
    monkeypatch.setenv("JANO_MCP_SECRET", "jano_live_demo_secret_999")
    monkeypatch.setenv("JANO_MCP_URL", "http://127.0.0.1:8000/mcp")
    monkeypatch.setenv("JANO_MCP_TRANSPORT", "streamable_http")

    cfg = JanoMcpServerConfig.from_env()
    assert cfg.client_user == "cert-energetico-ia-swarm"
    assert cfg.has_credentials is True
    assert cfg.phase4_execution_enabled is False

    headers = cfg.build_auth_headers()
    assert headers["Authorization"] == "Bearer jano_live_demo_secret_999"
    assert headers["X-Jano-Client-User"] == "cert-energetico-ia-swarm"

    pub = cfg.to_public_dict()
    assert pub["credentials_configured"] is True
    assert "jano_live_demo_secret_999" not in str(pub)
    assert cfg.build_stdio_descriptor()["env"]["JANO_API_KEY"] == "***"


def test_mcp_handoff_bundle_blocked_until_hitl_then_ready_and_phase5_callback(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("JANO_MCP_USER", "cert-energetico-ia-swarm")
    monkeypatch.setenv("JANO_MCP_SECRET", "jano_live_test_secret")

    orch, case_id = _make_bcn_case(tmp_path)

    # 1. Antes de HITL/firma/tasa -> bundle bloqueado y NO listo para MCP
    bundle_blocked = orch.prepare_mcp_filing_bundle(case_id)
    assert bundle_blocked.ready_for_mcp is False
    assert bundle_blocked.execution_status == "pending_external_mcp"
    assert len(bundle_blocked.blocking_reasons) >= 1

    # 2. Completar HITL + Acta de Visita + PDF PAdES + Tasa
    orch.hitl_validate_technician(case_id, "Arq. Marc Soler", "COAC-45821", "2026-11-25")
    orch.hitl_sign_acta_visita(case_id)
    orch.hitl_sign_upload_pdf(case_id, "cee_firmado.pdf", _build_minimal_pades_pdf())
    orch.hitl_confirm_fee(case_id)

    # 3. Preparar hand-off MCP (sin ejecutar Fase 4)
    bundle_ready = orch.prepare_mcp_filing_bundle(case_id)
    exp = orch.store.get(case_id)
    assert exp is not None
    assert bundle_ready.ready_for_mcp is True
    assert bundle_ready.execution_status == "ready_for_mcp"
    assert exp.estado == EstadoExpediente.LISTO_PARA_PRESENTACION_MCP
    assert bundle_ready.mcp_server["server_name"] == "jano-public-admin-gateway"
    assert bundle_ready.mcp_server["client_user"] == "cert-energetico-ia-swarm"
    assert bundle_ready.portal_url is not None
    assert any(a.doc_type == "xml_cee" for a in bundle_ready.artifacts)
    assert any(a.doc_type == "pdf_cee" for a in bundle_ready.artifacts)
    tool_names = [step["mcp_tool"] for step in bundle_ready.jano_tool_plan]
    assert tool_names == [
        "search_procedures",
        "validate_procedure_dossier",
        "start_procedure_session",
        "advance_procedure_session",
        "verify_official_csv",
    ]

    # 4. Simular callback de Fase 5 (etiqueta emitida + fecha caducidad +10 años para letra E)
    exp_done = orch.receive_mcp_phase5_deliverables(
        case_id,
        submission_reference="ICAEN-2026-MCP-001",
        label_code="ETQ-CT-2026-001",
        issued_date="2026-12-07",
    )
    assert exp_done.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA
    assert exp_done.paquete_registro.submission_reference == "ICAEN-2026-MCP-001"
    assert exp_done.paquete_registro.label_code == "ETQ-CT-2026-001"
    assert exp_done.paquete_registro.fecha_caducidad_cee == "2036-12-07"
    assert exp_done.paquete_registro.mcp_submission_status == "completed"
