"""Pruebas Fase 1: plantillas de informe (ICAEN + Cliente), paquete ZIP y firma PAdES."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from connectors.signing import AutoFirmaLocalProvider, get_signing_provider, verify_pades_pdf
from core.models.expediente import (
    Documento,
    EstadoValidacionDoc,
    FamiliaEdificacion,
    TipoDocumento,
)
from core.reports import (
    build_icaen_zip_package,
    render_client_report_html,
    render_icaen_dossier_html,
)
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from web.app import create_app


def _build_minimal_pades_pdf(
    signer_name: str = "MARC SOLER PUIG - 12345678A",
    tamper_after_signing: bool = False,
) -> bytes:
    """Construye un PDF sintético con diccionario PAdES (/Type /Sig, /SubFilter, /ByteRange) exacto."""
    prefix = (
        f"%PDF-1.7\n1 0 obj\n<< /Type /Sig /Filter /Adobe.PPKLite "
        f"/SubFilter /ETSI.CAdES.detached /Name ({signer_name}) "
        f"/M (D:20261124143000+01'00') /ByteRange ["
    ).encode("latin-1")
    sig_hex = b"<" + b"0" * 64 + b">"
    suffix = b" >>\nendobj\n%%EOF\n"

    # Calcular ByteRange exacto: [0 len_before_sig offset_after_sig len_after_sig]
    # Reservamos espacio fijo para el array ByteRange
    placeholder = b"0 00000 00000 00000] /Contents "
    raw = prefix + placeholder + sig_hex + suffix
    sig_start = raw.index(sig_hex)
    sig_end = sig_start + len(sig_hex)
    after_len = len(raw) - sig_end

    br_str = f"0 {sig_start:05d} {sig_end:05d} {after_len:05d}] /Contents ".encode("latin-1")
    assert len(br_str) == len(placeholder)
    pdf = prefix + br_str + sig_hex + suffix

    if tamper_after_signing:
        pdf += b"\n% bytes modificados tras la firma\n"
    return pdf


def _make_bcn_case(tmp_path: Path) -> tuple[CaseOrchestratorAgent, str]:
    store = SQLiteCaseStore(data_dir=tmp_path)
    orch = CaseOrchestratorAgent(store=store)
    case = orch.create_case(
        titulo="C/ de Mallorca, 184, 3º 2ª · Barcelona",
        ccaa="ES-CT",
        municipio="Barcelona",
    )
    orch.handle_turn(
        case.id,
        user_message=(
            "Certificado energético para alquiler de vivienda existente en C/ de Mallorca, 184, 3º 2ª, "
            "08015 Barcelona, construido en 1974, superficie útil 72.4 m2, caldera individual de gas natural "
            "y split de aire acondicionado. Referencia catastral 1234567DF3813D0008WP. "
            "Titular: Enrique Pérez Torrecillas."
        ),
        uploads=[
            (
                "nota_simple.txt",
                b"Escritura de propiedad. Titular: Enrique Perez Torrecillas. Ref: 1234567DF3813D0008WP",
                "text/plain",
            ),
            (
                "cee_ce3x.xml",
                b"<DatosEnergeticosDelEdificio><ReferenciaCatastral>1234567DF3813D0008WP</ReferenciaCatastral><Calificacion>E</Calificacion></DatosEnergeticosDelEdificio>",
                "application/xml",
            ),
        ],
    )
    return orch, case.id


def test_pades_verifier_valid_unsigned_and_tampered():
    valid_pdf = _build_minimal_pades_pdf()
    res_ok = verify_pades_pdf(valid_pdf, filename="cee_ok.pdf")
    assert res_ok.valid is True
    assert res_ok.has_signature is True
    assert res_ok.modified_after_signing is False
    assert res_ok.signer_nif == "12345678A"
    assert len(res_ok.pdf_sha256) == 64

    unsigned_pdf = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
    res_unsigned = verify_pades_pdf(unsigned_pdf, filename="sin_firma.pdf")
    assert res_unsigned.valid is False
    assert res_unsigned.has_signature is False

    tampered_pdf = _build_minimal_pades_pdf(tamper_after_signing=True)
    res_tampered = verify_pades_pdf(tampered_pdf, filename="alterado.pdf")
    assert res_tampered.valid is False
    assert res_tampered.modified_after_signing is True


def test_autofirma_provider_and_signaturit_stub(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None

    af = AutoFirmaLocalProvider()
    req = af.request_signature(exp, b"%PDF-1.7\n%%EOF\n", filename="CEE_test.pdf")
    assert req.provider_id == "autofirma_local"
    assert req.launch_url and req.launch_url.startswith("afirma://sign?")

    sig_stub = get_signing_provider("signaturit")
    stub_req = sig_stub.request_signature(exp, b"%PDF-1.7\n%%EOF\n", filename="CEE_test.pdf")
    assert stub_req.status == "unsupported"
    assert "PHASE2_SIGNATURIT.md" in stub_req.instructions


def test_hitl_sign_upload_and_post_signature_tamper_guardrail(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    orch.hitl_validate_technician(
        case_id,
        technician_name="Arq. Marc Soler",
        collegiate_no="COAC-45821",
        inspection_date="2026-11-24",
    )
    orch.hitl_confirm_fee(case_id)

    # 1. Subir PDF alterado post-firma -> bloqueado
    tampered_pdf = _build_minimal_pades_pdf(tamper_after_signing=True)
    exp_bad = orch.hitl_sign_upload_pdf(case_id, "cee_alterado.pdf", tampered_pdf)
    assert exp_bad.paquete_registro.technician_signed is False
    assert exp_bad.paquete_registro.signature_evidence is not None
    assert exp_bad.paquete_registro.signature_evidence.status == "alterada_post_firma"
    assert exp_bad.paquete_registro.ready_to_file is False

    # 2. Subir PDF PAdES íntegro -> verificado y listo para registro
    valid_pdf = _build_minimal_pades_pdf()
    exp_ok = orch.hitl_sign_upload_pdf(case_id, "cee_firmado.pdf", valid_pdf)
    assert exp_ok.paquete_registro.technician_signed is True
    assert exp_ok.paquete_registro.signature_evidence is not None
    assert exp_ok.paquete_registro.signature_evidence.pades_valid is True
    assert exp_ok.paquete_registro.ready_to_file is True

    # 3. Simular alteración del documento PDF tras la firma (hash distinto) -> bloquea envío
    exp_ok.documentos[-1].sha256 = "0" * 64
    orch.store.save(exp_ok)
    ok, _, msg = orch.hitl_submit_filing(case_id)
    assert ok is False
    assert "SHA-256" in msg or "alteración" in msg.lower()


def test_third_party_representation_and_reports_generation(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None
    exp.inmueble.tramita_tercero = True
    exp.inmueble.representante_autorizado = "Gestoría Energética BCN S.L."
    exp.inmueble.representante_nif = "B12345678"
    exp.borrador_tecnico.estimated_rating = "G"
    orch.store.save(exp)

    # Con tramita_tercero=True sin declaración de representación debe bloquearse
    eval_out = orch.filing_agent.evaluate(exp)
    assert any("tercero" in r.lower() for r in eval_out.blocking_reasons)

    # Vigencia letra G debe ser 5 años (RD 390/2021)
    assert exp.vigencia_max_anos == 5

    # Render Dossier ICAEN (incluye bloque de representación y controles críticos)
    icaen_html = render_icaen_dossier_html(exp)
    assert "Dossier de Presentación Telemática" in icaen_html
    assert "Declaración Responsable de Representación" in icaen_html
    assert "1234567DF3813D0008WP" in icaen_html

    # Render Informe Cliente Final (incluye escala A-G, 5 años letra G y cédula Cataluña)
    client_html = render_client_report_html(exp)
    assert "Entrega al Cliente" in client_html
    assert "5 años" in client_html
    assert "cédula de habitabilidad" in client_html.lower()

    # Paquete ZIP completo
    zip_bytes = build_icaen_zip_package(exp)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        assert any(n.startswith("01_dossier_presentacion_ICAEN_") for n in names)
        assert any(n.startswith("02_informe_cliente_final_") for n in names)
        assert "03_manifest_expediente.json" in names
        manifest = json.loads(zf.read("03_manifest_expediente.json").decode("utf-8"))
        assert manifest["expediente_id"] == exp.id
        assert manifest["clasificacion"]["vigencia_max_anos"] == 5


def test_web_endpoints_reports_and_pades_upload(tmp_path: Path):
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    # Crear caso
    r_index = client.get("/")
    assert r_index.status_code == 200
    cases = client.get("/api/cases").json()
    case_id = cases[0]["id"]

    # Endpoints de informes y ZIP
    r_icaen = client.get(f"/cases/{case_id}/reports/icaen")
    assert r_icaen.status_code == 200
    assert "Dossier de Presentación" in r_icaen.text

    r_cli = client.get(f"/cases/{case_id}/reports/cliente")
    assert r_cli.status_code == 200
    assert "Entrega al Cliente" in r_cli.text

    r_zip = client.get(f"/cases/{case_id}/reports/package.zip")
    assert r_zip.status_code == 200
    assert r_zip.headers["content-type"] == "application/zip"

    # Intent AutoFirma
    r_af = client.get(f"/api/cases/{case_id}/signing/autofirma-intent")
    assert r_af.status_code == 200
    assert r_af.json()["launch_url"].startswith("afirma://sign?")

    # Subida de PDF firmado PAdES
    valid_pdf = _build_minimal_pades_pdf()
    r_sig = client.post(
        f"/cases/{case_id}/hitl/sign-upload",
        files={"signed_pdf": ("cee_firmado.pdf", valid_pdf, "application/pdf")},
        data={"technician_name": "Arq. Marc Soler"},
    )
    assert r_sig.status_code == 200
    updated = client.get(f"/api/cases/{case_id}").json()
    assert updated["paquete_registro"]["technician_signed"] is True
    assert updated["paquete_registro"]["signature_evidence"]["pades_valid"] is True
