"""Tests E2E de experiencia de chat interactiva, corpus disjunto y aprobación individual por dato en chat."""

from __future__ import annotations

from pathlib import Path

from core.models.expediente import Documento, EstadoExpediente, TipoDocumento
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent


def test_interactive_multiturn_slot_filling_updates_db_for_all_agents(tmp_path: Path) -> None:
    store = SQLiteCaseStore(data_dir=tmp_path)
    orch = CaseOrchestratorAgent(store=store)
    case = orch.create_case(titulo="Nuevo expediente CEE", ccaa="ES-CT", municipio="Barcelona")

    # Turno 1: el usuario pide un CEE de alquiler sin indicar dirección ni otros datos
    t1 = orch.handle_turn(case.id, user_message="Quiero sacar el certificado energético de un piso en alquiler en Barcelona")
    exp = store.get(case.id)
    assert exp is not None
    assert exp.pending_field_requests
    assert exp.pending_field_requests[0].field_name == "direccion"
    assert "dirección" in t1.reply_markdown.lower()
    # Debe sugerir como máximo 3 datos en un comentario natural (sin preguntas ni volcado de actividad interna)
    assert "Para ir avanzando, puedes facilitarme" in t1.reply_markdown
    assert "?" not in t1.reply_markdown
    assert "Actualizado en la BD" not in t1.reply_markdown
    # Como máximo 3 datos sugeridos (no debe incluir el 4º ni el 5º campo pendiente en el mismo turno)
    assert "año de construcción" not in t1.reply_markdown.lower()

    # Turno 2: el usuario responde SOLO con la dirección (sin etiqueta "dirección:")
    t2 = orch.handle_turn(case.id, user_message="Aragó 312, 3º 2ª")
    exp = store.get(case.id)
    assert exp is not None
    assert exp.inmueble.direccion == "Aragó 312, 3º 2ª"
    assert exp.inmueble.campos_provenance["direccion"].source == "chat_slot_answer"
    assert "Actualizado en la BD del expediente" not in t2.reply_markdown
    assert "disponible para todos los agentes" not in t2.reply_markdown
    assert "Para ir avanzando, puedes facilitarme" in t2.reply_markdown
    assert "?" not in t2.reply_markdown
    assert exp.pending_field_requests[0].field_name == "referencia_catastral"

    # Turno 3: respuesta directa con referencia catastral
    orch.handle_turn(case.id, user_message="1234567DF3813G0001AB")
    exp = store.get(case.id)
    assert exp is not None
    assert exp.inmueble.referencia_catastral == "1234567DF3813G0001AB"
    assert exp.pending_field_requests[0].field_name == "titular_nombre"

    # Turno 4: respuesta directa con el nombre del titular
    orch.handle_turn(case.id, user_message="Laura Martínez García")
    exp = store.get(case.id)
    assert exp is not None
    assert exp.inmueble.titular_nombre == "Laura Martínez García"
    assert exp.pending_field_requests[0].field_name == "superficie_util_m2"

    # Turno 5: respuesta directa con la superficie útil
    orch.handle_turn(case.id, user_message="82")
    exp = store.get(case.id)
    assert exp is not None
    assert exp.inmueble.superficie_util_m2 == 82.0
    assert exp.pending_field_requests[0].field_name == "anio_construccion"

    # Turno 6: respuesta directa con el año de construcción -> BD completa y avanza de fase
    orch.handle_turn(case.id, user_message="1978")
    exp = store.get(case.id)
    assert exp is not None
    assert exp.inmueble.anio_construccion == 1978
    assert exp.inmueble.normativa_termica_aplicable is not None
    assert exp.pending_field_requests == []
    assert exp.borrador_tecnico.ready_for_simulation is True
    assert exp.estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA


def test_disjoint_corpus_and_per_field_chat_approval_flow(tmp_path: Path) -> None:
    store = SQLiteCaseStore(data_dir=tmp_path)
    orch = CaseOrchestratorAgent(store=store)

    # Expediente A (ajeno) con datos completos — NUNCA deben cruzarse con Expediente B
    case_a = orch.create_case(titulo="Expediente A", ccaa="ES-CT", municipio="Barcelona")
    orch.handle_turn(
        case_a.id,
        user_message=(
            "Alquiler piso en Carrer de Balmes 999, Barcelona, 95 m², año 1990, "
            "referencia catastral 5555555DF3813G0005XX, titular Persona Ajena."
        ),
    )

    # Expediente B (corpus disjunto) con un documento propio asociado que contiene 3 datos aún no en `inmueble`
    case_b = orch.create_case(titulo="Expediente B", ccaa="ES-CT", municipio="Barcelona")
    case_b.documentos.append(
        Documento(
            filename="ibi_barcelona.pdf",
            doc_type=TipoDocumento.RECIBO_IBI,
            extracted_fields={
                "direccion": "Carrer de Provença 180, 2º 1ª",
                "referencia_catastral": "9876543DF3813G0002CD",
                "titular_nombre": "Jordi Soler Vila",
            },
        )
    )
    store.save(case_b)

    # Turno 1 en B: detecta los 3 datos SOLO del documento de B y el orquestador los consolida en UN ÚNICO mensaje de chat
    msgs_before = len([m for m in case_b.mensajes if m.role == "assistant"])
    orch.handle_turn(case_b.id, user_message="Necesito el CEE para vender este piso.")
    exp_b = store.get(case_b.id)
    assert exp_b is not None

    # NO debe haberse incorporado silenciosamente a `inmueble` todavía (espera aprobación)
    assert exp_b.inmueble.direccion is None
    assert exp_b.inmueble.referencia_catastral is None
    assert exp_b.inmueble.titular_nombre is None

    # Nunca debe proponer datos del Expediente A
    all_chat_text = "\n".join(m.content for m in exp_b.mensajes)
    assert "Balmes 999" not in all_chat_text
    assert "Persona Ajena" not in all_chat_text

    # Canal único de chat: exactamente 1 mensaje del asistente en este turno (sin mensajes paralelos por agente)
    assistant_msgs = [m for m in exp_b.mensajes if m.role == "assistant"]
    assert len(assistant_msgs) == msgs_before + 1
    consolidated = assistant_msgs[-1].content
    assert "Carrer de Provença 180, 2º 1ª" in consolidated and "ibi_barcelona.pdf" in consolidated
    assert "9876543DF3813G0002CD" in consolidated
    assert "Jordi Soler Vila" in consolidated
    assert "CaseOrchestratorAgent" in assistant_msgs[-1].agents_invoked

    # Turno 2: el usuario confirma el primer dato ("Sí, confirmo") -> solo se incorpora dirección
    orch.handle_turn(case_b.id, user_message="Sí, confirmo")
    exp_b = store.get(case_b.id)
    assert exp_b is not None
    assert exp_b.inmueble.direccion == "Carrer de Provença 180, 2º 1ª"
    assert exp_b.inmueble.campos_provenance["direccion"].source == "doc_approved:ibi_barcelona.pdf"
    assert exp_b.inmueble.campos_provenance["direccion"].validated is True
    assert exp_b.inmueble.referencia_catastral is None  # aún pendiente de aprobación

    # Turno 3: el usuario rechaza la referencia catastral propuesta y da la correcta
    orch.handle_turn(case_b.id, user_message="No, es 1111111DF3813G0009ZZ")
    exp_b = store.get(case_b.id)
    assert exp_b is not None
    assert exp_b.inmueble.referencia_catastral == "1111111DF3813G0009ZZ"
    assert any("9876543DF3813G0002CD" in r for r in exp_b.rejected_field_proposals)

    # Turno 4: el usuario aprueba el titular restante ("Sí, incorpóralo")
    orch.handle_turn(case_b.id, user_message="Sí, incorpóralo")
    exp_b = store.get(case_b.id)
    assert exp_b is not None
    assert exp_b.inmueble.titular_nombre == "Jordi Soler Vila"
    assert exp_b.inmueble.campos_provenance["titular_nombre"].validated is True
    # Siguiente dato faltante pasa a superficie_util_m2 (sin aprobaciones pendientes)
    assert exp_b.pending_field_requests[0].field_name == "superficie_util_m2"
    assert exp_b.pending_field_requests[0].awaiting_approval is False
