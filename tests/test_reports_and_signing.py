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
    orch.hitl_sign_acta_visita(case_id)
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


def test_template_library_catalog_mapping_and_endpoints(tmp_path: Path):
    from core.reports import default_template_library
    from core.reports.library import TEMPLATES_DIR

    # 1. Integridad del catálogo declarativo: 6 actuaciones (A-F) y todos los archivos existen
    actuaciones = {a.codigo for a in default_template_library.list_actuaciones()}
    assert actuaciones == {"A", "B", "C", "D", "E", "F"}
    templates = default_template_library.list_templates()
    assert len(templates) == 7
    for t in templates:
        assert (TEMPLATES_DIR / t.template_file).exists()
        assert len(t.data_mapping) > 0

    # 2. Evaluación condicional (tramita_tercero=False vs True) y ZIP dinámico
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None
    eval_direct = {r.template_id: r for r in default_template_library.evaluate_for_case(exp)}
    assert eval_direct["TPL_DOSSIER_ICAEN"].applies is True
    assert eval_direct["TPL_INFORME_CLIENTE"].applies is True
    assert eval_direct["TPL_DECLARACION_REPRESENTACION"].applies is False

    zip_direct = build_icaen_zip_package(exp)
    with zipfile.ZipFile(io.BytesIO(zip_direct), "r") as zf:
        assert not any(n.startswith("04_declaracion_representacion_") for n in zf.namelist())

    exp.inmueble.tramita_tercero = True
    exp.inmueble.titular_nif = "12345678A"
    exp.inmueble.representante_autorizado = "Gestoría BCN S.L."
    exp.inmueble.representante_nif = "B12345678"
    orch.store.save(exp)

    eval_third = {r.template_id: r for r in default_template_library.evaluate_for_case(exp)}
    rep_eval = eval_third["TPL_DECLARACION_REPRESENTACION"]
    assert rep_eval.applies is True
    assert rep_eval.ready_to_render is True
    assert rep_eval.readiness_pct == 100

    zip_third = build_icaen_zip_package(exp)
    with zipfile.ZipFile(io.BytesIO(zip_third), "r") as zf:
        assert any(n.startswith("04_declaracion_representacion_") for n in zf.namelist())
        manifest = json.loads(zf.read("03_manifest_expediente.json").decode("utf-8"))
        assert len(manifest["biblioteca_templates"]) == 7

    # 3. Endpoints API de biblioteca y renderizado por template_id
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    r_cat = client.get("/api/templates")
    assert r_cat.status_code == 200
    assert len(r_cat.json()["templates"]) == 7

    r_case_tpls = client.get(f"/api/cases/{case_id}/templates")
    assert r_case_tpls.status_code == 200
    assert r_case_tpls.json()["expediente_id"] == case_id

    r_rep = client.get(f"/cases/{case_id}/reports/by-template/TPL_DECLARACION_REPRESENTACION")
    assert r_rep.status_code == 200
    assert "Autorización y Declaración Responsable de Representación" in r_rep.text
    assert "Gestoría BCN S.L." in r_rep.text


def test_acta_visita_markdown_template_and_registration_precondition(tmp_path: Path):
    from core.reports import (
        default_template_library,
        render_acta_visita_markdown,
        render_template_output,
    )

    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None
    exp.inmueble.titular_nombre = "Enrique Pérez Torrecillas"
    exp.inmueble.titular_nif = "46781234Z"
    exp.inmueble.interviniente_calidad = "Propietario"
    exp.inmueble.codigo_postal = "08008"
    exp.inmueble.sistema_acs = "caldera de gas"
    exp.inmueble.sistema_climatizacion = "bomba de calor aire-aire"
    orch.store.save(exp)

    # Validar visita técnica con todos los datos del técnico certificador
    orch.hitl_validate_technician(
        case_id,
        technician_name="Marc Soler Puig",
        collegiate_no="45821",
        inspection_date="2026-11-25",
        technician_nif="12345678A",
        technician_qualification="Arquitecto Técnico",
        technician_college="COAATTB",
        inspection_time="10:30",
    )
    orch.hitl_sign_upload_pdf(case_id, "cee_firmado.pdf", _build_minimal_pades_pdf())
    orch.hitl_confirm_fee(case_id)

    # 1. SIN Acta de Visita firmada -> registro BLOQUEADO (art. 6.5 RD 390/2021)
    ok_blocked, exp_blocked, msg_blocked = orch.hitl_submit_filing(case_id)
    assert ok_blocked is False
    assert exp_blocked.paquete_registro.acta_visita_firmada is False
    assert exp_blocked.paquete_registro.ready_to_file is False
    assert "acta de visita" in msg_blocked.lower()
    assert any(
        item.id == "icaen_acta_visita" and item.completed is False
        for item in exp_blocked.paquete_registro.checklist
    )

    # 2. Verificar readiness y renderizado Markdown del template TPL_ACTA_VISITA con datos de BD
    readiness = default_template_library.evaluate_template_for_case(exp_blocked, "TPL_ACTA_VISITA")
    assert readiness.applies is True
    assert readiness.ready_to_render is True
    assert readiness.readiness_pct == 100
    assert readiness.template_file == "acta_visita.md"

    md = render_acta_visita_markdown(exp_blocked)
    assert "# ACTA DE VISITA PREVIA A LA CERTIFICACIÓN ENERGÉTICA" in md
    assert "art. 6.5 del Real Decreto 390/2021" in md
    assert "1234567DF3813D0008WP" in md
    assert "Marc Soler Puig" in md
    assert "12345678A" in md
    assert "Arquitecto Técnico" in md
    assert "COAATTB" in md
    assert "Enrique Pérez Torrecillas" in md
    assert "46781234Z" in md
    assert "2026-11-25" in md
    assert "10:30" in md
    assert "caldera de gas" in md
    assert "bomba de calor aire-aire" in md
    assert "Institut Català d'Energia (ICAEN)" in md

    # 3. Conversión Markdown -> HTML/PDF y presencia en ZIP
    md_bytes, md_mime, md_ext, _ = render_template_output(exp_blocked, "TPL_ACTA_VISITA", "md")
    assert md_ext == ".md"
    assert "text/markdown" in md_mime
    assert b"ACTA DE VISITA PREVIA" in md_bytes

    html_bytes, html_mime, html_ext, _ = render_template_output(exp_blocked, "TPL_ACTA_VISITA", "html")
    assert html_ext == ".html"
    assert "text/html" in html_mime
    assert b"<h1>ACTA DE VISITA PREVIA" in html_bytes

    zip_bytes = build_icaen_zip_package(exp_blocked)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        assert any(n.startswith("00b_acta_visita_presencial_") and n.endswith(".md") for n in names)

    # 4. Acreditar Acta firmada (subida de PDF firmado) -> desbloquea registro
    exp_signed = orch.hitl_sign_acta_visita(
        case_id,
        filename="acta_visita_firmada.pdf",
        file_bytes=b"%PDF-1.7\nActa de visita firmada por cliente y tecnico\n%%EOF\n",
    )
    assert exp_signed.paquete_registro.acta_visita_firmada is True
    assert exp_signed.paquete_registro.acta_visita_doc_id is not None
    assert exp_signed.paquete_registro.ready_to_file is True

    ok_submit, exp_final, _ = orch.hitl_submit_filing(case_id)
    assert ok_submit is True
    assert exp_final.paquete_registro.submission_reference is not None

    # 5. Endpoints web para Acta de Visita (MD + HTML + POST HITL)
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    r_md = client.get(f"/cases/{case_id}/reports/acta-visita?format=md")
    assert r_md.status_code == 200
    assert "text/markdown" in r_md.headers["content-type"]
    assert "ACTA DE VISITA PREVIA" in r_md.text

    r_html = client.get(f"/cases/{case_id}/reports/by-template/TPL_ACTA_VISITA?format=html")
    assert r_html.status_code == 200
    assert "<h1>ACTA DE VISITA PREVIA" in r_html.text


