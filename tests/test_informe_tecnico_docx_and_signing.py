"""Pruebas unitarias y E2E del Informe Técnico (.docx Casos A/B/C), editor web y doble firma con Resend + itsdangerous."""

from __future__ import annotations

import io
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from core.models.expediente import (
    Expediente,
    FamiliaEdificacion,
    TipoDocumento,
    TipologiaEdificatoria,
)
from core.reports.docx_generator import (
    render_informe_tecnico_docx,
    resolve_informe_caso,
    sync_informe_tecnico_docx,
)
from web.app import create_app


def _docx_all_text(docx_bytes: bytes) -> str:
    doc = Document(io.BytesIO(docx_bytes))
    parts: list[str] = []
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                if cell.text.strip():
                    parts.append(cell.text.strip())
    return "\n".join(parts)


def test_resolve_and_render_three_cases():
    # Caso A: Piso en bloque
    exp_a = Expediente(titulo="Piso Balmes")
    exp_a.inmueble.direccion = "Carrer Balmes 120, 3º 2ª"
    exp_a.inmueble.referencia_catastral = "1234567DF3813E0001AB"
    exp_a.inmueble.superficie_util_m2 = 85.0
    exp_a.inmueble.motivo_solicitud = "venta"
    assert resolve_informe_caso(exp_a) == "A"
    bytes_a, fname_a, caso_a = render_informe_tecnico_docx(exp_a)
    assert caso_a == "A"
    assert fname_a == f"INF_TEC_CASO_A_{exp_a.id}.docx"
    txt_a = _docx_all_text(bytes_a)
    assert "CASO A:" in txt_a
    assert "Carrer Balmes 120, 3º 2ª" in txt_a
    assert "1234567DF3813E0001AB" in txt_a
    assert "[X] Venta" in txt_a
    # Campos no rellenados conservan sus marcadores originales
    assert "____" in txt_a

    # Caso B: Edificio completo plurifamiliar
    exp_b = Expediente(
        titulo="Bloque Eixample",
        familia=FamiliaEdificacion.F_EDIFICIO_ITE,
        tipologia_edificatoria=TipologiaEdificatoria.BLOQUE_VIVIENDAS_PLURIFAMILIAR,
    )
    exp_b.inmueble.direccion = "Carrer Aragó 250"
    exp_b.inmueble.numero_viviendas = 24
    assert resolve_informe_caso(exp_b) == "B"
    bytes_b, fname_b, caso_b = render_informe_tecnico_docx(exp_b)
    assert caso_b == "B"
    assert fname_b == f"INF_TEC_CASO_B_{exp_b.id}.docx"
    txt_b = _docx_all_text(bytes_b)
    assert "CASO B:" in txt_b
    assert "24 viviendas" in txt_b

    # Caso C: Vivienda unifamiliar
    exp_c = Expediente(
        titulo="Chalet Sant Cugat",
        tipologia_edificatoria=TipologiaEdificatoria.VIVIENDA_UNIFAMILIAR_NUEVA,
    )
    exp_c.inmueble.direccion = "Avinguda Valldoreix 15"
    exp_c.inmueble.edificio_aislado = True
    exp_c.inmueble.superficie_util_m2 = 180.0
    assert resolve_informe_caso(exp_c) == "C"
    bytes_c, fname_c, caso_c = render_informe_tecnico_docx(exp_c)
    assert caso_c == "C"
    assert fname_c == f"INF_TEC_CASO_C_{exp_c.id}.docx"
    txt_c = _docx_all_text(bytes_c)
    assert "CASO C:" in txt_c
    assert "[X] Aislada (4 vientos)" in txt_c


def test_e2e_web_editor_incremental_and_dual_signature(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "mock")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setenv("SIGNING_TOKEN_SECRET", "test-secret-key-123")

    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)
    store = app.state.store
    orch = app.state.orchestrator

    # 1. Crear caso y simular turno de chat con datos iniciales
    exp = orch.create_case(titulo="Piso Diagonal 400", ccaa="ES-CT", municipio="Barcelona")
    orch.handle_turn(
        exp.id,
        user_message="Quiero certificar mi piso en Avinguda Diagonal 400 de 92 m2 para venta, construido en 1985.",
    )

    exp_after_chat = store.get(exp.id)
    assert exp_after_chat is not None
    # El .docx debe haberse generado y codificado automáticamente en el expediente
    assert exp_after_chat.informe_tecnico.docx_doc_id is not None
    assert exp_after_chat.informe_tecnico.docx_sha256 is not None
    assert any(d.doc_type == TipoDocumento.INFORME_TECNICO_DOCX for d in exp_after_chat.documentos)

    # 2. Abrir editor web vía hyperlink
    r_get = client.get(f"/cases/{exp.id}/informe-tecnico")
    assert r_get.status_code == 200
    assert "Informe Técnico de Eficiencia Energética (.docx)" in r_get.text

    # 3. Guardar edición en formulario web (incluyendo email del cliente)
    r_post = client.post(
        f"/cases/{exp.id}/informe-tecnico",
        data={
            "caso": "A",
            "direccion": "Avinguda Diagonal 400, 4º 1ª",
            "referencia_catastral": "9876543DF3813E0002CD",
            "titular_nombre": "Laura Puig",
            "titular_nif": "12345678Z",
            "titular_email": "laura.puig@example.com",
            "tecnico_nombre": "Arq. Marc Soler",
            "tecnico_colegio_num": "COAC-45821",
            "energia_primaria": "142.5",
            "letra_ep": "E",
        },
        follow_redirects=False,
    )
    assert r_post.status_code == 303

    # 4. Descargar el .docx y comprobar los campos editados
    r_dl = client.get(f"/cases/{exp.id}/informe-tecnico/download")
    assert r_dl.status_code == 200
    assert "wordprocessingml.document" in r_dl.headers["content-type"]
    txt_edited = _docx_all_text(r_dl.content)
    assert "Avinguda Diagonal 400, 4º 1ª" in txt_edited
    assert "Laura Puig" in txt_edited
    assert "laura.puig@example.com" in txt_edited
    assert "142.5 kWh/m²·año" in txt_edited

    # 5. Firma del Técnico en la app
    r_sig_tech = client.post(
        f"/cases/{exp.id}/informe-tecnico/sign-technician",
        data={
            "signer_name": "Arq. Marc Soler",
            "signer_id_doc": "COAC-45821",
            "signature_image_b64": "",
        },
        follow_redirects=False,
    )
    assert r_sig_tech.status_code == 303
    exp_tech = store.get(exp.id)
    assert exp_tech is not None
    assert exp_tech.informe_tecnico.firma.status == "firmado_tecnico"
    assert exp_tech.informe_tecnico.firma.technician_signature is not None

    # 6. Enviar correo al cliente (Resend/SMTP/mock) con enlace firmado itsdangerous
    r_mail = client.post(
        f"/cases/{exp.id}/informe-tecnico/send-client-email",
        data={
            "client_email": "laura.puig@example.com",
            "client_name": "Laura Puig",
        },
        follow_redirects=False,
    )
    assert r_mail.status_code == 303
    exp_sent = store.get(exp.id)
    assert exp_sent is not None
    assert exp_sent.informe_tecnico.firma.status == "enviado_cliente"
    sign_url = exp_sent.informe_tecnico.firma.client_sign_url
    assert sign_url is not None and "/sign/" in sign_url
    token = sign_url.split("/sign/")[-1]

    # 7. Token manipulado debe ser rechazado
    r_bad = client.get(f"/sign/{token}TAMPERED")
    assert r_bad.status_code == 400

    # 8. Cliente abre el enlace firmado y firma digitalmente
    r_portal = client.get(f"/sign/{token}")
    assert r_portal.status_code == 200
    assert "Avinguda Diagonal 400, 4º 1ª" in r_portal.text

    r_client_sign = client.post(
        f"/sign/{token}",
        data={
            "signer_name": "Laura Puig",
            "signer_id_doc": "12345678Z",
            "signature_image_b64": "",
            "accept_terms": "1",
        },
    )
    assert r_client_sign.status_code == 200
    assert "firmado digitalmente por ambas partes" in r_client_sign.text

    # 9. Verificar estado final y .docx firmado por ambos
    exp_final = store.get(exp.id)
    assert exp_final is not None
    assert exp_final.informe_tecnico.firma.status == "firmado_ambos"
    assert exp_final.informe_tecnico.firma.client_signature is not None
    assert exp_final.informe_tecnico.firma.signed_docx_sha256 is not None
    assert "_FIRMADO.docx" in (exp_final.informe_tecnico.docx_filename or "")

    r_final_dl = client.get(f"/sign/{token}/download")
    assert r_final_dl.status_code == 200
    txt_final = _docx_all_text(r_final_dl.content)
    assert "FIRMADO DIGITALMENTE POR TÉCNICO COMPETENTE" in txt_final
    assert "FIRMADO DIGITALMENTE POR PROPIEDAD / SOLICITANTE" in txt_final
    assert "Arq. Marc Soler" in txt_final
    assert "Laura Puig" in txt_final
