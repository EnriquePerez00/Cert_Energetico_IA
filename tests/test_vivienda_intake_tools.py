"""Tests del pipeline de 4 bloques CEE de vivienda y tools/skills del agente agregador."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from core.llm.gemini_client import GeminiClient
from core.models.expediente import EstadoExpediente, FamiliaEdificacion, TipoDocumento
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from web.app import create_app


def _make_orchestrator(tmp_path: Path) -> CaseOrchestratorAgent:
    store = SQLiteCaseStore(data_dir=tmp_path / "data")
    llm = GeminiClient(enable_llm=False)
    return CaseOrchestratorAgent(store=store, llm_client=llm)


def test_vivienda_four_blocks_guided_capture_and_tools(tmp_path: Path):
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Vivienda Eixample", ccaa="ES-CT", municipio="Barcelona")

    # Turno 1: Entrada inicial con un solo dato (dirección + motivo)
    out1 = orch.handle_turn(
        case.id,
        user_message="Necesito el certificado energético para venta de mi piso en Carrer Provença 210, Esc. A, 3º 2ª, Barcelona.",
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    assert exp.familia == FamiliaEdificacion.A_VIVIENDA_EXISTENTE
    assert exp.inmueble.motivo_solicitud == "venta"
    assert exp.inmueble.escalera_piso_puerta is not None
    # Respuesta única del orquestador sin peticiones duplicadas en paralelo
    assert "Para ir avanzando, puedes facilitarme" in out1.reply_markdown
    assert out1.reply_markdown.lower().count("referencia catastral") == 1
    assert len([m for m in exp.mensajes if m.role == "assistant"]) == 2  # bienvenida + 1 respuesta del turno

    # Turno 2: Carga de documentos comodín (Recibo IBI + Plano) y sesión fotográfica de 2 minutos (4 fotos)
    ibi_bytes = (
        "RECIBO IBI - Impuesto sobre Bienes Inmuebles\n"
        "Referencia Catastral: 5544332DF3813E0001XY\n"
        "Titular: Marta Rovira Soler\n"
        "NIF: 45678912B\n"
        "Año de construcción: 1992\n"
        "Superficie construida: 94 m2\n"
    ).encode("utf-8")

    plano_bytes = (
        "Plano de distribución vivienda\n"
        "Superficie útil habitable: 82 m2\n"
        "Altura libre promedio: 2.65 m\n"
        "Orientación: Sur\n"
        "Planta intermedia\n"
    ).encode("utf-8")

    foto1_caldera = (
        "Placa características caldera\n"
        "Marca: Junkers\n"
        "Modelo: Cerapur ZWBC 24-2C\n"
        "Potencia nominal: 24 kW\n"
        "Combustible: Gas Natural\n"
        "Caldera de condensación\n"
        "Año de instalación: 2021\n"
    ).encode("utf-8")

    foto2_clima = (
        "Pegatina unidad interior aire acondicionado split\n"
        "Marca: Daikin\n"
        "Modelo: FTXM35R Inverter\n"
        "Potencia nominal: 3.5 kW\n"
    ).encode("utf-8")

    foto3_ventana = (
        "Detalle esquina ventana carpintería de aluminio con rotura de puente térmico (RPT), "
        "doble vidrio tipo climalit y cajón de persiana.\n"
    ).encode("utf-8")

    foto4_fachada = (
        "Vista general salón y fachada exterior: doble tabique con cámara de aire aislada y persianas.\n"
    ).encode("utf-8")

    orch.handle_turn(
        case.id,
        user_message="Adjunto el recibo de IBI, el plano de la vivienda y las 4 fotos guiadas.",
        uploads=[
            ("recibo_ibi_2026.txt", ibi_bytes, "text/plain"),
            ("plano_vivienda.txt", plano_bytes, "text/plain"),
            ("foto_caldera_junkers.txt", foto1_caldera, "text/plain"),
            ("foto_split_daikin.txt", foto2_clima, "text/plain"),
            ("foto_ventana_salon.txt", foto3_ventana, "text/plain"),
            ("foto_fachada_balcon.txt", foto4_fachada, "text/plain"),
        ],
    )

    exp = orch.store.get(case.id)
    assert exp is not None

    # Verificar clasificación de documentos y artefacto automático de Catastro (Etapa B)
    doc_types = {d.doc_type for d in exp.documentos}
    assert TipoDocumento.RECIBO_IBI in doc_types
    assert TipoDocumento.PLANO in doc_types
    assert TipoDocumento.FOTO_PLACA_CALDERA_ACS in doc_types
    assert TipoDocumento.FOTO_PLACA_CLIMA in doc_types
    assert TipoDocumento.FOTO_VENTANA_ENVOLVENTE in doc_types
    assert TipoDocumento.FOTO_FACHADA_SALON in doc_types
    assert TipoDocumento.CATASTRO in doc_types  # Generado por CatastroEnrichmentTool

    # Verificar los 4 bloques mínimos del expediente
    blocks = {b["id"]: b for b in exp.vivienda_blocks}
    assert blocks["bloque_1_administrativo"]["pct"] == 100
    assert blocks["bloque_2_geometria"]["pct"] == 100
    assert blocks["bloque_3_envolvente"]["pct"] == 100
    assert blocks["bloque_4_instalaciones"]["pct"] == 100

    # Verificar enriquecimiento Catastro y normativa térmica inferida (1992 -> NBE-CT-79)
    assert exp.inmueble.normativa_termica_aplicable == "NBE-CT-79"
    assert exp.inmueble.coordenadas_geo is not None
    assert exp.inmueble.croquis_catastral_url is not None
    assert exp.inmueble.plantas_sobre_rasante is not None

    # Verificar extracción estructurada de placas de equipos térmicos
    assert len(exp.inmueble.equipos_termicos) == 2
    caldera = next(e for e in exp.inmueble.equipos_termicos if e.tipo_equipo == "caldera")
    assert caldera.marca == "Junkers"
    assert "Cerapur" in (caldera.modelo or "")
    assert caldera.potencia_nominal_kw == 24.0
    assert caldera.combustible == "Gas Natural"
    assert caldera.tecnologia == "condensacion"

    # Verificar acceso al Vault del agente agregador (listar y leer contenido por doc_id)
    vault_docs = orch.document_agent.list_case_documents(exp)
    assert len(vault_docs) >= 7
    assert all(d["exists_on_disk"] for d in vault_docs)
    assert all(d["sha256"] for d in vault_docs)
    ibi_doc_id = next(d["doc_id"] for d in vault_docs if d["doc_type"] == "recibo_ibi")
    ibi_read_back = orch.document_agent.read_case_document_text(exp, ibi_doc_id)
    assert ibi_read_back is not None
    assert "5544332DF3813E0001XY" in ibi_read_back

    # Verificar que las 4 fotos guiadas figuran completadas y el expediente avanza a revisión técnica
    assert all(p["completed"] for p in exp.guided_photo_checklist)
    assert exp.estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA


def test_cross_validation_catastro_vs_plano_marks_needs_confirmation(tmp_path: Path):
    """Escenario Etapa C: Catastro indica 80 m2 construidos pero plano indica 55 m2 útiles."""
    orch = _make_orchestrator(tmp_path)
    case = orch.create_case(titulo="Piso Discordancia Superficie")

    catastro = (
        "Sede Electronica del Catastro\n"
        "Referencia Catastral: 1122334DF3813E0001AB\n"
        "Superficie construida: 80 m2\n"
        "Año de construcción: 1975\n"
    ).encode("utf-8")
    plano = b"Plano vivienda. Superficie util: 55 m2."

    out = orch.handle_turn(
        case.id,
        user_message="Quiero vender mi piso en Carrer Diputació 150, Barcelona.",
        uploads=[
            ("catastro.txt", catastro, "text/plain"),
            ("plano.txt", plano, "text/plain"),
        ],
    )
    exp = orch.store.get(case.id)
    assert exp is not None
    # El agente NO falla: marca el campo como 'requiere confirmación' y pregunta en el chat
    confirm_fields = {c["field"] for c in exp.campos_requieren_confirmacion}
    assert "superficie_util_m2" in confirm_fields
    assert "Requiere tu confirmación" in out.reply_markdown
    assert any(h.id == "AUD-SURF-CONSTR-RATIO" for h in exp.hallazgos_auditoria)


def test_api_aggregator_tools_and_ui_four_blocks(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "web_vivienda", enable_llm=False)
    client = TestClient(app)

    r_tools = client.get("/api/aggregator-tools")
    assert r_tools.status_code == 200
    tool_names = {t["name"] for t in r_tools.json()["tools"]}
    assert {
        "document_vault",
        "document_classifier",
        "multimodal_extractor",
        "catastro_enrichment",
        "case_state_mapper",
    }.issubset(tool_names)

    assert client.get("/").status_code == 200
    cases = client.get("/api/cases").json()
    case_id = cases[0]["id"]

    r_tab = client.get(f"/cases/{case_id}/tab/documentacion")
    assert r_tab.status_code == 200
    assert 'id="document-tree"' in r_tab.text
    assert "Árbol Documental por Fase / Trámite" in r_tab.text

    r_docs = client.get(f"/api/cases/{case_id}/documents")
    assert r_docs.status_code == 200
    assert r_docs.json()["expediente_id"] == case_id
