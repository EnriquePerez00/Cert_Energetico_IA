"""Test E2E integrado: Cert_Energetico_IA <-> Jano.IA MCP Server (ICAEN ENE001SOLC).

Valida el ciclo completo de un expediente energético en Catalunya contra el servidor MCP
real de Jano.IA (`jano-public-admin-gateway`) en modo SIMULACIÓN (sin ejecutar pago real
ni registro vinculante):
1. Enriquecimiento administrativo (Catastro + ICAEN OpenData + Patrimonio BCN).
2. Validación HITL, Acta de Visita firmada, PDF PAdES verificado y XML CEE.
3. Cálculo de tasa ICAEN, freno pre-pago (`Payment Firewall` -> `awaiting_payment`).
4. Simulación de justificante NRC, confirmación Pre-Commit, registro simulado en ICAEN,
   verificación del CSV vía `verify_official_csv` y obtención de la etiqueta energética.
5. Ingesta Fase 5 en Cert_Energetico_IA y empaquetado ZIP final.
"""

from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Iterator

import httpx
import pytest

from connectors.admins import BcnPatrimoniClient, CatastroApiClient, IcaenOpenDataClient
from connectors.filing.mcp_jano_adapter import JanoMcpFilingAdapter
from core.models.expediente import (
    Documento,
    EstadoExpediente,
    EstadoTramitePago,
    EstadoValidacionDoc,
    TipoDocumento,
)
from core.models.mcp_filing import JanoMcpServerConfig
from core.reports import build_icaen_zip_package
from tests.test_reports_and_signing import _build_minimal_pades_pdf, _make_bcn_case

JANO_REPO_DIR = Path("/Users/I764690/Code_personal/Jano.IA")
JANO_UVICORN_BIN = JANO_REPO_DIR / ".venv" / "bin" / "uvicorn"
ICAEN_PROCEDURE_ID = (
    "proc:icaen-institut-catala-energia:"
    "sol-licitar-registre-certificat-eficiencia-energetica-edificis"
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _server_supports_icaen_spec(mcp_url: str) -> bool:
    """Comprueba si un servidor Jano.IA ya levantado soporta el spec ejecutable ICAEN."""
    url = mcp_url.rstrip("/") + "/"
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    try:
        resp = httpx.post(
            url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "inspect_procedure_execution_spec",
                    "arguments": {"procedure_id": ICAEN_PROCEDURE_ID},
                },
            },
            timeout=3.0,
        )
        if resp.status_code != 200:
            return False
        data = resp.json()
        result = data.get("result") or {}
        if result.get("isError"):
            return False
        text = (result.get("content") or [{}])[0].get("text", "")
        parsed = json.loads(text)
        return bool((parsed.get("spec") or {}).get("has_payment_gate"))
    except Exception:
        return False


@pytest.fixture(scope="module")
def jano_mcp_url() -> Iterator[str]:
    """Usa el servidor Jano.IA local si ya tiene el spec ICAEN, o levanta uno efímero."""
    default_url = os.getenv("JANO_MCP_URL", "http://127.0.0.1:8000/mcp/")
    if _server_supports_icaen_spec(default_url):
        yield default_url
        return

    if not JANO_UVICORN_BIN.exists():
        pytest.skip(f"No se encontró Jano.IA local en {JANO_REPO_DIR}")

    port = _find_free_port()
    ephemeral_url = f"http://127.0.0.1:{port}/mcp/"
    env = os.environ.copy()
    env.setdefault("JANO_HOST", "127.0.0.1")
    env["JANO_PORT"] = str(port)
    proc = subprocess.Popen(
        [
            str(JANO_UVICORN_BIN),
            "jano_server.cli:create_default_asgi_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(JANO_REPO_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 25.0
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.0)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.3)
        if not ready:
            pytest.fail("No arrancó el servidor efímero de Jano.IA para el E2E.")
        yield ephemeral_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()


def _prepare_bcn_expediente_ready_for_payment(tmp_path: Path, *, rating: str = "E"):
    """Prepara un expediente completo en Barcelona hasta el punto previo al pago de tasa ICAEN."""
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None
    exp.borrador_tecnico.estimated_rating = rating

    # Enriquecimiento administrativo sin pago (mocks deterministas)
    cat_client = CatastroApiClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "consulta_dnprcResult": {
                        "bico": {
                            "bi": {
                                "idbi": {
                                    "rc": {
                                        "pc1": "1234567",
                                        "pc2": "DF3813D",
                                        "car": "0008",
                                        "cc1": "W",
                                        "cc2": "P",
                                    }
                                },
                                "debi": {"luso": "Residencial", "sfc": "83.3", "ant": "1974"},
                            }
                        }
                    }
                },
            )
        )
    )
    assert cat_client.enrich_expediente(exp).ok is True

    icaen_od = IcaenOpenDataClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[]))
    )
    assert icaen_od.lookup_by_referencia_catastral("1234567DF3813D0008WP").data["found"] is False

    pat_client = BcnPatrimoniClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "success": True,
                    "result": {"name": "patrimoni-arquitectonic-protegit", "resources": []},
                },
            )
        )
    )
    assert pat_client.check_patrimoni(exp).ok is True
    orch.store.save(exp)

    # HITL visita presencial + Acta firmada + PDF PAdES verificado + Representación PDF
    orch.hitl_validate_technician(case_id, "Arq. Marc Soler", "COAC-45821", "2026-11-25")
    orch.hitl_sign_acta_visita(case_id)
    orch.hitl_sign_upload_pdf(case_id, "cee_firmado.pdf", _build_minimal_pades_pdf())
    exp_doc = orch.store.get(case_id)
    assert exp_doc is not None
    rep_bytes = b"%PDF-1.4\n% Autorizacion de representacion ICAEN\n%%EOF\n"
    rep_path = orch.store.save_upload(case_id, "declaracion_representacion.pdf", rep_bytes)
    exp_doc.documentos.append(
        Documento(
            filename="declaracion_representacion.pdf",
            doc_type=TipoDocumento.DECLARACION_REPRESENTACION,
            mime_type="application/pdf",
            size_bytes=len(rep_bytes),
            file_path=str(rep_path),
            sha256="b" * 64,
            validation_status=EstadoValidacionDoc.VALIDO,
        )
    )
    orch.store.save(exp_doc)
    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")
    return orch, case_id, exp


def test_e2e_icaen_stops_at_payment_gate_before_real_payment(tmp_path: Path, jano_mcp_url: str):
    """Simula todo hasta el Payment Firewall de Jano.IA y se detiene ANTES del pago real."""
    orch, case_id, exp = _prepare_bcn_expediente_ready_for_payment(tmp_path, rating="E")

    # Localmente, Cert_Energetico_IA bloquea el envío mientras no haya comprobante
    ok_blocked, _, _ = orch.hitl_submit_filing(case_id)
    assert ok_blocked is False

    # Contra Jano.IA MCP real: llega hasta `awaiting_payment` y se detiene antes del cobro
    adapter = JanoMcpFilingAdapter(
        JanoMcpServerConfig(mcp_url=jano_mcp_url, client_user="cert-energetico-ia-e2e")
    )
    sim = adapter.execute_simulated_icaen_filing(exp, stop_before_payment=True)

    assert sim.procedure_id == ICAEN_PROCEDURE_ID
    assert sim.sia_code == "ENE001SOLC"
    assert sim.preflight_ready is True
    assert sim.payment_gate_reached is True
    assert sim.stopped_before_payment is True
    assert sim.final_status == "awaiting_payment"
    assert sim.calculated_fee_eur > 0.0
    assert sim.payment_simulated is False
    assert sim.submission_reference is None
    assert sim.label_code is None
    assert exp.paquete_registro.mcp_submission_status == "awaiting_payment_gate"

    called_tools = [s["tool"] for s in sim.steps_executed]
    assert called_tools == [
        "search_procedures",
        "inspect_procedure_execution_spec",
        "validate_procedure_dossier",
        "start_procedure_session",
        "advance_procedure_session",
    ]


def test_e2e_icaen_full_simulation_payment_registration_csv_and_label(
    tmp_path: Path, jano_mcp_url: str
):
    """Simula el ciclo completo contra Jano.IA MCP: tasa -> Payment Gate -> registro -> CSV -> etiqueta."""
    orch, case_id, exp = _prepare_bcn_expediente_ready_for_payment(tmp_path, rating="E")

    # 1. Usuario simula pago externo aportando comprobante con NRC en Cert_Energetico_IA
    tramite_id = exp.tramites_pago[0].id
    fee_eur = exp.paquete_registro.fee_amount_eur
    receipt_bytes = (
        f"ATC Catalunya\nAutoliquidacion Tasa ICAEN (SIMULACION)\n"
        f"NRC: NRC-2026-99887766\nImporte: {fee_eur:.2f} EUR"
    ).encode("utf-8")
    ok_pay, exp_paid = orch.confirm_payment_with_receipt(
        case_id, tramite_id, "comprobante_icaen_simulado.pdf", receipt_bytes
    )
    assert ok_pay is True
    assert exp_paid.tramites_pago[0].estado == EstadoTramitePago.COMPROBANTE_VALIDADO

    # 2. Ensamblar McpFilingBundle verificado (Fase 3 -> Fase 4)
    bundle = orch.prepare_mcp_filing_bundle(case_id)
    assert bundle.ready_for_mcp is True
    assert bundle.nrc_code == "NRC-2026-99887766"

    # 3. Ejecutar flujo completo simulado contra Jano.IA MCP (sin pago ni envío real)
    exp_ready = orch.store.get(case_id)
    assert exp_ready is not None
    adapter = JanoMcpFilingAdapter(
        JanoMcpServerConfig(mcp_url=jano_mcp_url, client_user="cert-energetico-ia-e2e")
    )
    sim = adapter.execute_simulated_icaen_filing(
        exp_ready,
        stop_before_payment=False,
        simulated_nrc="NRC-2026-99887766",
    )
    orch.store.save(exp_ready)

    assert sim.procedure_id == ICAEN_PROCEDURE_ID
    assert sim.preflight_ready is True
    assert sim.payment_gate_reached is True
    assert sim.stopped_before_payment is False
    assert sim.payment_simulated is True
    assert sim.nrc_code == "NRC-2026-99887766"
    assert sim.commit_challenge_token is not None
    assert sim.final_status == "completed"
    assert sim.submission_reference is not None and sim.submission_reference.startswith("ICAEN-2026-")
    assert sim.csv_code is not None and sim.csv_code.startswith("CSV-ICAEN-")
    assert sim.csv_verified is True
    assert sim.verification_url == "https://web.gencat.cat/ca/seu-electronica/verificacio-csv"
    assert sim.label_code is not None and sim.label_code.startswith("ETQ-CT-E-")
    assert sim.fecha_caducidad_cee is not None

    # 4. Verificar Fase 5 persistida en Cert_Energetico_IA y ZIP final
    assert exp_ready.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA
    assert exp_ready.paquete_registro.submission_reference == sim.submission_reference
    assert exp_ready.paquete_registro.label_code == sim.label_code
    assert exp_ready.paquete_registro.mcp_submission_status == "completed"

    zip_bytes = build_icaen_zip_package(exp_ready)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        assert "03_manifest_expediente.json" in names
        manifest = json.loads(zf.read("03_manifest_expediente.json").decode("utf-8"))
        assert manifest["registro"]["submission_reference"] == sim.submission_reference
        assert manifest["registro"]["label_code"] == sim.label_code


def test_e2e_icaen_rating_a_exempt_bypasses_payment_gate_in_jano_mcp(
    tmp_path: Path, jano_mcp_url: str
):
    """Calificación A (exenta 0 €): omite Payment Gate en Jano.IA y completa registro + etiqueta."""
    orch, case_id, exp = _prepare_bcn_expediente_ready_for_payment(tmp_path, rating="A")
    assert exp.paquete_registro.fee_amount_eur == 0.0

    adapter = JanoMcpFilingAdapter(
        JanoMcpServerConfig(mcp_url=jano_mcp_url, client_user="cert-energetico-ia-e2e")
    )
    sim = adapter.execute_simulated_icaen_filing(exp, stop_before_payment=True)

    # Al ser exenta (0 €), NO se queda bloqueada en Payment Gate: completa la simulación
    assert sim.calculated_fee_eur == 0.0
    assert sim.payment_gate_reached is False
    assert sim.stopped_before_payment is False
    assert sim.final_status == "completed"
    assert sim.csv_verified is True
    assert sim.label_code is not None and sim.label_code.startswith("ETQ-CT-A-")
    assert exp.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA
