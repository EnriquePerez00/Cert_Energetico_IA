"""Fase A y C: Pruebas de separación de trámites CON pago vs SIN pago y validación de comprobantes."""

from __future__ import annotations

from pathlib import Path

from core.models.expediente import EstadoTramitePago, ModoGestionTramite
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from tests.test_reports_and_signing import _build_minimal_pades_pdf, _make_bcn_case


def test_icaen_fee_exempt_rating_a_is_no_payment(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None
    exp.borrador_tecnico.estimated_rating = "A"
    orch.store.save(exp)

    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")
    assert exp.paquete_registro.fee_amount_eur == 0.0
    assert exp.paquete_registro.fee_status == "exenta_sin_pago"
    tasa = exp.tramites_pago[0]
    assert tasa.modo_gestion == ModoGestionTramite.SIN_PAGO_AGENTE
    assert tasa.estado == EstadoTramitePago.NO_APLICA_EXENTO
    assert tasa.exento is True


def test_icaen_fee_bonus_rating_b_is_50_pct(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.store.get(case_id)
    assert exp is not None
    exp.borrador_tecnico.estimated_rating = "B"
    orch.store.save(exp)

    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")
    assert exp.paquete_registro.fee_amount_eur == 6.45
    tasa = exp.tramites_pago[0]
    assert tasa.modo_gestion == ModoGestionTramite.CON_PAGO_USUARIO
    assert tasa.estado == EstadoTramitePago.ESPERANDO_COMPROBANTE
    assert "50%" in (tasa.motivo_exencion_bonificacion or "")


def test_icaen_fee_standard_rating_e_requires_user_receipt(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    orch.hitl_validate_technician(case_id, "Arq. Marc Soler", "COAC-45821", "2026-11-25")
    orch.hitl_sign_acta_visita(case_id)
    orch.hitl_sign_upload_pdf(case_id, "cee_firmado.pdf", _build_minimal_pades_pdf())

    # Sin pago/comprobante -> bloqueado, nunca pago automático
    ok, exp, msg = orch.hitl_submit_filing(case_id)
    assert ok is False
    assert exp.paquete_registro.fee_status == "pendiente"
    assert "tasa" in msg.lower()


def test_propose_payment_posts_chat_guidance_and_blocks_filing(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")
    tasa = exp.tramites_pago[0]
    assert tasa.estado == EstadoTramitePago.ESPERANDO_COMPROBANTE
    last_msg = exp.mensajes[-1].content
    assert "12.90 €" in last_msg
    assert "todo pago debe realizarlo el usuario" in last_msg.lower()
    assert "TPL_GUIA_PAGO_TASA_ICAEN" in last_msg


def test_invalid_receipt_missing_nrc_or_wrong_amount_rejected(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")
    tramite_id = exp.tramites_pago[0].id

    # 1. Comprobante sin NRC -> rechazado
    ok1, exp1 = orch.confirm_payment_with_receipt(
        case_id, tramite_id, "ticket_incompleto.txt", b"Pago generico 12.90 EUR sin codigo"
    )
    assert ok1 is False
    assert exp1.tramites_pago[0].estado == EstadoTramitePago.COMPROBANTE_RECHAZADO
    assert exp1.paquete_registro.fee_status != "pagada"

    # 2. Comprobante con importe inferior -> rechazado
    ok2, exp2 = orch.confirm_payment_with_receipt(
        case_id, tramite_id, "tasa_erronea.txt", b"Autoliquidacion ATC. NRC: NRC2026998877. Importe: 5.00 EUR"
    )
    assert ok2 is False
    assert exp2.tramites_pago[0].estado == EstadoTramitePago.COMPROBANTE_RECHAZADO


def test_valid_receipt_unlocks_filing_and_archives_sha256(tmp_path: Path):
    orch, case_id = _make_bcn_case(tmp_path)
    orch.hitl_validate_technician(case_id, "Arq. Marc Soler", "COAC-45821", "2026-11-25")
    orch.hitl_sign_acta_visita(case_id)
    orch.hitl_sign_upload_pdf(case_id, "cee_firmado.pdf", _build_minimal_pades_pdf())
    exp = orch.propose_payment_procedure(case_id, codigo="TASA_ICAEN")
    tramite_id = exp.tramites_pago[0].id

    receipt = b"Generalitat de Catalunya - ATC\nJustificante tasa ICAEN\nNRC: NRC202699887766\nImporte: 12,90 EUR\n"
    ok, exp_paid = orch.confirm_payment_with_receipt(case_id, tramite_id, "justificante_tasa_icaen.pdf", receipt)
    assert ok is True
    assert exp_paid.tramites_pago[0].estado == EstadoTramitePago.COMPROBANTE_VALIDADO
    assert exp_paid.tramites_pago[0].referencia_pago_nrc == "NRC202699887766"
    assert exp_paid.tramites_pago[0].comprobante_sha256 is not None
    assert exp_paid.paquete_registro.fee_status == "pagada"
    assert exp_paid.paquete_registro.ready_to_file is True
