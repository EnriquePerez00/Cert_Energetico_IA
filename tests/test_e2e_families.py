"""Suite E2E para las 6 familias de edificación (A-F), contradicciones, HITL, subsanación y UI Split-View."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from core.llm.gemini_client import GeminiClient
from core.models.expediente import EstadoExpediente, FamiliaEdificacion, SeveridadHallazgo
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from web.app import create_app


def _make_orchestrator(tmp_path: Path) -> CaseOrchestratorAgent:
    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    llm = GeminiClient(enable_llm=False)
    return CaseOrchestratorAgent(store=store, llm_client=llm)


def test_family_a_vivienda_alquiler_barcelona_full_hitl_lifecycle(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Piso Balmes", ccaa="ES-CT", municipio="Barcelona")

    # Turno 1: datos básicos en lenguaje natural
    out = orch.handle_turn(
        case.id,
        user_message=(
            "Quiero un CEE para alquilar un piso en Carrer Balmes 120, Barcelona. "
            "Superficie útil: 85 m2, construido en 1978, titular: Laura Puig, NIF 12345678A."
        ),
    )
    assert out.estado_actual == EstadoExpediente.RECOPILACION_DOCUMENTAL
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    assert any("AMIANTO" in a for a in exp.alertas_municipales)
    assert any("CT-CEDULA-HABITABILIDAD" == r.id for r in exp.reglas_activas)

    # Turno 2: subida de Catastro, Escritura, XML y PDF coherentes
    catastro = b"Sede Electronica del Catastro\nReferencia: 1234567DF3813E0001AB\nSuperficie util: 85 m2\nAno construccion: 1978"
    escritura = b"Escritura de compraventa. Titular: Laura Puig. Direccion: Carrer Balmes 120."
    xml_cee = b"<Certificado><ReferenciaCatastral>1234567DF3813E0001AB</ReferenciaCatastral><SuperficieUtil>85</SuperficieUtil><Calificacion>E</Calificacion></Certificado>"
    pdf_cee = b"Certificado Energetico PDF. Calificacion: E."

    orch.handle_turn(
        case.id,
        user_message="Adjunto catastro, escritura y archivos XML/PDF del certificado.",
        uploads=[
            ("catastro_balmes.txt", catastro, "text/plain"),
            ("escritura_titularidad.txt", escritura, "text/plain"),
            ("certificado.xml", xml_cee, "application/xml"),
            ("certificado_energetico.pdf", pdf_cee, "application/pdf"),
        ],
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA
    assert exp.paquete_registro.ready_to_file is False

    # Guardarraíl legal: no debe permitir tramitar antes del HITL técnico y confirmación de tasa
    ok, exp, msg = orch.hitl_submit_filing(case.id)
    assert ok is False
    assert "Bloqueos activos" in msg

    # Checkpoints HITL obligatorios
    orch.hitl_validate_technician(case.id, "Arq. Marc Soler", "COAC-45821", "2026-11-24")
    orch.hitl_sign_acta_visita(case.id)
    orch.hitl_sign_technician(case.id, "Arq. Marc Soler")
    exp = orch.hitl_confirm_fee(case.id)
    assert exp.estado == EstadoExpediente.LISTO_PARA_REGISTRO
    assert exp.paquete_registro.ready_to_file is True

    # Envío a ICAEN
    ok, exp, msg = orch.hitl_submit_filing(case.id)
    assert ok is True
    assert exp.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA
    assert exp.paquete_registro.submission_reference is not None
    assert exp.paquete_registro.label_code is not None


def test_family_b_obra_nueva_barcelona(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Promoción Poblenou")
    orch.handle_turn(
        case.id,
        user_message="Necesitamos CEE de obra nueva en Carrer Pujades 110, Barcelona, 1400 m2, titular Promotora Poblenou SL.",
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.B_OBRA_NUEVA
    assert exp.paquete_registro.object_type == "edificio"
    assert exp.borrador_tecnico.estimated_rating == "A"
    assert any(r.id == "BCN-LICENCIAS-OBRAS" for r in exp.reglas_activas)


def test_family_c_reforma_mayor_patrimonio_barcelona(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Reforma Eixample Modernista")
    orch.handle_turn(
        case.id,
        user_message=(
            "Reforma integral y ampliación mayor en edificio catalogado modernista con fachada protegida "
            "en Passeig de Gràcia 55, Barcelona, 320 m2, construido en 1912, titular Patrimoni BCN SL."
        ),
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.C_REFORMA_AMPLIACION
    assert exp.inmueble.catalogacion_patrimonial is True
    assert exp.paquete_registro.object_type == "ampliacion"
    # Verifica que las medidas de mejora respetan la catalogación patrimonial (trasdosado interior, no SATE)
    assert any("interior" in m.title.lower() for m in exp.borrador_tecnico.recommended_measures)


def test_family_d_edificio_publico_250(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Biblioteca Municipal")
    orch.handle_turn(
        case.id,
        user_message="Certificado para edificio público biblioteca municipal en Carrer Sants 80, Barcelona, 420 m2, año 1998, titular Ajuntament.",
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.D_EDIFICIO_PUBLICO_250
    assert exp.paquete_registro.fee_amount_eur == 50.80
    assert any(r.id == "ES-RD390-EXHIBICION" for r in exp.reglas_activas)


def test_family_e_publica_concurrencia_500(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Local Diagonal")
    orch.handle_turn(
        case.id,
        user_message="Local comercial privado de pública concurrencia de 680 m2 en Avinguda Diagonal 410, Barcelona, año 1995, titular Retail BCN SL.",
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500
    assert any(r.id == "ES-RD390-EXHIBICION" for r in exp.reglas_activas)


def test_family_f_edificio_ite_barcelona(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Finca Mallorca ITE")
    orch.handle_turn(
        case.id,
        user_message="Edificio de viviendas sujeto a ITE en Carrer Mallorca 240, Barcelona, 950 m2, construido en 1965, titular Comunidad Mallorca 240.",
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.F_EDIFICIO_ITE
    assert exp.paquete_registro.object_type == "edificio"
    assert any(r.id == "BCN-ITE-45" for r in exp.reglas_activas)


def test_contradicciones_documentales_y_subsanacion(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Caso Contradicciones")

    # 1. Contradicción de año (1968) vs sistema constructivo (SATE) + superficie (85 vs 110 m2) + XML vs PDF rating
    orch.handle_turn(
        case.id,
        user_message=(
            "Piso en venta en Carrer Aragó 300, Barcelona, 85 m2, construido en 1968, "
            "fachada con aislamiento SATE, titular Joan Vila."
        ),
        uploads=[
            ("catastro.txt", b"Catastro Referencia: 9876543DF3813E0002CD Superficie util: 85 m2", "text/plain"),
            ("plano_vivienda.txt", b"Plano acotado. Superficie util: 110 m2", "text/plain"),
            ("escritura.txt", b"Escritura. Titular: Joan Vila.", "text/plain"),
            ("cee.xml", b"<Certificado><ReferenciaCatastral>9876543DF3813E0002CD</ReferenciaCatastral><Calificacion>D</Calificacion></Certificado>", "application/xml"),
            ("certificado_energetico.pdf", b"PDF Certificado. Calificacion: B.", "application/pdf"),
        ],
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    crit_ids = {h.id for h in exp.hallazgos_criticos_abiertos}
    assert "AUD-SURF-MISMATCH" in crit_ids
    assert "AUD-YEAR-ENVELOPE" in crit_ids
    assert "AUD-XML-PDF-RATING" in crit_ids

    # Resolver todas las contradicciones críticas
    for cid in list(crit_ids):
        orch.resolve_finding(case.id, cid, "Verificado por técnico en inspección.")

    orch.hitl_validate_technician(case.id, "Arq. Marc Soler", "COAC-45821", "2026-11-24")
    orch.hitl_sign_acta_visita(case.id)
    orch.hitl_sign_technician(case.id, "Arq. Marc Soler")
    orch.hitl_confirm_fee(case.id)
    ok, exp, _ = orch.hitl_submit_filing(case.id)
    assert ok is True
    assert exp.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA

    # Flujo de subsanación post-envío ICAEN
    exp = orch.trigger_subsanacion(case.id, "ICAEN solicita aclaración sobre orientación de huecos en fachada sur.")
    assert exp.estado == EstadoExpediente.REQUIERE_SUBSANACION
    assert exp.paquete_registro.subsanacion_required is True

    # Re-envío tras subsanación
    ok, exp, _ = orch.hitl_submit_filing(case.id)
    assert ok is True
    assert exp.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA


def test_extensibilidad_otra_ccaa_stub(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Piso Madrid", ccaa="ES-MD", municipio="Madrid")
    orch.handle_turn(case.id, user_message="Alquiler de piso en Calle Serrano 40, Madrid, 90 m2.")
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.paquete_registro.connector_id == "stub-generic"
    assert any(r.id == "TEMPLATE-CCAA-STUB" for r in exp.reglas_activas)


def test_web_split_view_htmx_endpoints(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "web_data", enable_llm=False)
    client = TestClient(app)

    r = client.get("/")
    assert r.status_code == 200
    assert "Cert_Energetico_IA" in r.text
    assert "Explorador de Expedientes" in r.text

    # Crear expediente por HTMX
    r_create = client.post(
        "/cases",
        data={"titulo": "Carrer Muntaner 90", "ccaa": "ES-CT", "municipio": "Barcelona", "persona_rol": "gestor"},
        headers={"HX-Request": "true"},
    )
    assert r_create.status_code == 200
    assert "Carrer Muntaner 90" in r_create.text

    cases = client.get("/api/cases").json()
    assert len(cases) >= 2
    case_id = cases[0]["id"]

    # Turno multimodal con archivo
    r_turn = client.post(
        f"/cases/{case_id}/turn",
        data={"message": "Piso en alquiler 75 m2 año 1985 titular Ana Bosch", "active_tab": "documentacion"},
        files={"files": ("catastro.txt", b"Catastro 1234567DF3813E0001AB Superficie util: 75 m2", "text/plain")},
    )
    assert r_turn.status_code == 200
    assert "catastro.txt" in r_turn.text

    # Cambio de pestaña
    r_tab = client.get(f"/cases/{case_id}/tab/normativa")
    assert r_tab.status_code == 200
    assert "Checklist de Casuística" in r_tab.text


def test_ux_splitter_clean_chat_and_vercel_entrypoint(tmp_path: Path):
    from api.index import app as vercel_app

    assert vercel_app is not None

    app = create_app(data_dir=tmp_path / "web_ux_data", enable_llm=False)
    client = TestClient(app)

    r = client.get("/")
    assert r.status_code == 200
    # Divisores móviles entre las 3 columnas verticales y toggle dinámico del panel derecho
    assert 'id="resizer-left"' in r.text
    assert 'id="resizer-right"' in r.text
    assert 'id="toggle-right-panel-btn"' in r.text
    assert 'aria-orientation="vertical"' in r.text
    # Mensaje inicial limpio sin etiquetas de orquestador ni botones al pie
    assert "Hola, ¿por dónde empezamos?" in r.text
    assert "Orquestador Swarm" not in r.text
    assert "CaseOrchestrator" not in r.text
    assert "Piso en alquiler (Barcelona)" not in r.text
    # Icono clip dentro del compositor de chat sin el botón antiguo
    assert 'id="chat-file-input"' in r.text
    assert "📎 Adjuntar archivos" not in r.text
