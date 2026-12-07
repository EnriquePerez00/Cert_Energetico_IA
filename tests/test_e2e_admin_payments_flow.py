"""Fase D: Tests E2E completos del proceso administrativo con separación pago / sin pago."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from connectors.admins import BcnPatrimoniClient, CatastroApiClient, IcaenOpenDataClient
from core.models.expediente import EstadoExpediente, EstadoTramitePago
from core.reports import build_icaen_zip_package
from tests.test_reports_and_signing import _build_minimal_pades_pdf, _make_bcn_case
from web.app import create_app


def test_full_e2e_barcelona_alquiler_with_payment_separation(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None

    # 1. Trámites SIN PAGO ejecutados por el agente (Catastro + ICAEN Open Data + Patrimonio BCN)
    cat_client = CatastroApiClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "consulta_dnprcResult": {
                        "bico": {
                            "bi": {
                                "idbi": {"rc": {"pc1": "1234567", "pc2": "DF3813D", "car": "0008", "cc1": "W", "cc2": "P"}},
                                "debi": {"luso": "Residencial", "sfc": "83.3", "ant": "1974"},
                            }
                        }
                    }
                },
            )
        )
    )
    assert cat_client.enrich_expediente(exp).ok is True

    icaen_od = IcaenOpenDataClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[])))
    assert icaen_od.lookup_by_referencia_catastral("1234567DF3813D0008WP").data["found"] is False

    pat_client = BcnPatrimoniClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"success": True, "result": {"name": "patrimoni-arquitectonic-protegit", "resources": []}})
        )
    )
    assert pat_client.check_patrimoni(exp).ok is True
    orch.store.save(exp)

    # 2. HITL visita + Acta de Visita firmada + firma PAdES verificada
    orch.hitl_validate_technician(case_id, "Arq. Marc Soler", "COAC-45821", "2026-11-25")
    orch.hitl_sign_acta_visita(case_id)
    orch.hitl_sign_upload_pdf(case_id, "cee_firmado.pdf", _build_minimal_pades_pdf())

    # 3. Trámite CON PAGO propuesto por el agente en chat -> bloqueo hasta comprobante usuario
    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")
    tramite_id = exp.tramites_pago[0].id
    ok_blocked, _, _ = orch.hitl_submit_filing(case_id)
    assert ok_blocked is False

    # 4. Usuario paga fuera y sube comprobante con NRC -> validado y archivado
    receipt = b"ATC Catalunya\nAutoliquidacion Tasa ICAEN\nNRC: NRC-2026-99887766\nImporte: 12.90 EUR"
    ok_pay, exp_paid = orch.confirm_payment_with_receipt(case_id, tramite_id, "comprobante_icaen.pdf", receipt)
    assert ok_pay is True
    assert exp_paid.tramites_pago[0].estado == EstadoTramitePago.COMPROBANTE_VALIDADO

    # 5. Tramitación final y paquete ZIP con todos los templates de la biblioteca
    ok_submit, exp_final, _ = orch.hitl_submit_filing(case_id)
    assert ok_submit is True
    assert exp_final.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA
    assert exp_final.paquete_registro.submission_reference is not None
    assert exp_final.paquete_registro.label_code is not None

    zip_bytes = build_icaen_zip_package(exp_final)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        assert any(n.startswith("00_ficha_catastral_") for n in names)
        assert any(n.startswith("01_dossier_presentacion_ICAEN_") for n in names)
        assert any(n.startswith("02_informe_cliente_final_") for n in names)
        assert "03_manifest_expediente.json" in names
        manifest = json.loads(zf.read("03_manifest_expediente.json").decode("utf-8"))
        assert manifest["registro"]["fee_status"] == "pagada"

    # 6. Verificar endpoints web de pagos
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)
    r_pay = client.get(f"/api/cases/{case_id}/payments")
    assert r_pay.status_code == 200
    assert r_pay.json()["fee_status"] == "pagada"


def test_full_e2e_rating_a_exempt_bypasses_payment_flow(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None
    exp.borrador_tecnico.estimated_rating = "A"
    orch.store.save(exp)

    orch.hitl_validate_technician(case_id, "Arq. Marc Soler", "COAC-45821", "2026-11-25")
    orch.hitl_sign_acta_visita(case_id)
    orch.hitl_sign_upload_pdf(case_id, "cee_letra_a.pdf", _build_minimal_pades_pdf())
    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")

    # Exento: sin bloqueo de pago, puede tramitarse directamente sin pedir comprobante al usuario
    assert exp.paquete_registro.fee_amount_eur == 0.0
    assert exp.paquete_registro.ready_to_file is True
    ok, exp_done, _ = orch.hitl_submit_filing(case_id)
    assert ok is True
    assert exp_done.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA
