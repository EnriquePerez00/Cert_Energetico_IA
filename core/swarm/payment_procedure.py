"""Motor de gestión de trámites CON pago (propuesta en chat + validación de comprobante).

Regla de negocio estricta:
- Todo pago ante administraciones públicas o registros lo realiza EXCLUSIVAMENTE el usuario.
- El agente propone el trámite en el chat con importe exacto, enlace oficial y guía,
  espera la confirmación + comprobante del usuario, lo valida y lo archiva con SHA-256.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Optional

from connectors.filing.es_ct_icaen import IcaenFilingConnector
from core.models.expediente import (
    ChatMessage,
    Documento,
    EstadoTramitePago,
    EstadoValidacionDoc,
    Expediente,
    ModoGestionTramite,
    TipoDocumento,
    TramitePago,
    utc_now_iso,
)

PAYMENT_CATALOG: dict[str, dict[str, str | float]] = {
    "TASA_ICAEN": {
        "administracion": "ICAEN / Agència Tributària de Catalunya (Tràmits gencat)",
        "concepto": "Autoliquidación tasa de registro CEE en el ICAEN",
        "portal_pago_url": "https://web.gencat.cat/ca/tramits/tramits-temes/Certificacio-eficiencia-energetica-edificis-de-Catalunya",
        "template_guia_id": "TPL_GUIA_PAGO_TASA_ICAEN",
        "default_amount": 12.90,
        "doc_type": TipoDocumento.JUSTIFICANTE_TASA.value,
    },
    "NOTA_SIMPLE_REGISTRADORES": {
        "administracion": "Colegio de Registradores de España (Registro de la Propiedad)",
        "concepto": "Solicitud de Nota Simple informativa de titularidad",
        "portal_pago_url": "https://sede.registradores.org/site/home",
        "template_guia_id": "TPL_GUIA_PAGO_NOTA_SIMPLE",
        "default_amount": 9.02,
        "doc_type": TipoDocumento.ESCRITURA_NOTA_SIMPLE.value,
    },
    "TASA_CEDULA_AHC": {
        "administracion": "Agència de l'Habitatge de Catalunya (Tràmits gencat)",
        "concepto": "Tasa autonómica Cédula de Habitabilidad (segunda ocupación)",
        "portal_pago_url": "https://habitatge.gencat.cat/ca/ambits/rehabilitacio/certificats-habitabilitat/",
        "template_guia_id": "TPL_GUIA_PAGO_TASA_ICAEN",
        "default_amount": 19.65,
        "doc_type": TipoDocumento.CEDULA_HABITABILIDAD.value,
    },
}

NRC_RE = re.compile(
    r"(?:NRC|AUTOLIQUIDACI[OÓ]N|JUSTIFICANTE|REFERENCIA|CSV|C[OÓ]DIGO)\s*[:#-]?\s*([A-Z0-9-]{6,32})",
    re.IGNORECASE,
)
AMOUNT_RE = re.compile(r"(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:€|EUR)", re.IGNORECASE)


class PaymentProcedureService:
    """Gestiona la propuesta de trámites con pago en chat y la validación de comprobantes."""

    def _find_or_create_tramite(self, expediente: Expediente, codigo: str) -> TramitePago:
        for t in expediente.tramites_pago:
            if t.codigo == codigo:
                return t
        meta = PAYMENT_CATALOG.get(codigo)
        if not meta:
            raise KeyError(f"Código de trámite con pago desconocido: {codigo}")
        tramite = TramitePago(
            codigo=codigo,
            administracion=str(meta["administracion"]),
            concepto=str(meta["concepto"]),
            modo_gestion=ModoGestionTramite.CON_PAGO_USUARIO,
            importe_eur=float(meta["default_amount"]),
            portal_pago_url=str(meta["portal_pago_url"]),
            template_guia_id=str(meta["template_guia_id"]),
        )
        expediente.tramites_pago.append(tramite)
        return tramite

    def propose_payment(
        self,
        expediente: Expediente,
        codigo: str = "TASA_ICAEN",
        *,
        append_to_chat: bool = True,
    ) -> tuple[TramitePago, ChatMessage]:
        """Calcula importe, evalúa exenciones y prepara la propuesta de pago para que el orquestador la comunique."""
        tramite = self._find_or_create_tramite(expediente, codigo)

        if codigo == "TASA_ICAEN":
            base_fee = expediente.paquete_registro.fee_amount_eur or float(
                PAYMENT_CATALOG["TASA_ICAEN"]["default_amount"]
            )
            eff_fee, is_exempt, note = IcaenFilingConnector.compute_effective_fee(
                base_fee, expediente.borrador_tecnico.estimated_rating
            )
            tramite.importe_eur = eff_fee
            tramite.exento = is_exempt
            tramite.motivo_exencion_bonificacion = note
            expediente.paquete_registro.fee_amount_eur = eff_fee

            if is_exempt:
                tramite.modo_gestion = ModoGestionTramite.SIN_PAGO_AGENTE
                tramite.estado = EstadoTramitePago.NO_APLICA_EXENTO
                expediente.paquete_registro.fee_status = "exenta_sin_pago"
                msg = ChatMessage(
                    role="assistant",
                    content=(
                        f"**Trámite SIN pago (Exención aplicada):** {note}\n"
                        f"El importe de la tasa ICAEN es **0,00 €**, por lo que no requiere pago ni comprobante por tu parte."
                    ),
                    agents_invoked=["CaseOrchestratorAgent", "PaymentProcedureService"],
                )
                if append_to_chat:
                    expediente.mensajes.append(msg)
                return tramite, msg

        tramite.modo_gestion = ModoGestionTramite.CON_PAGO_USUARIO
        tramite.estado = EstadoTramitePago.ESPERANDO_COMPROBANTE
        tramite.propuesto_at = utc_now_iso()

        bonus_txt = (
            f"\n- **Bonificación aplicada:** {tramite.motivo_exencion_bonificacion}"
            if tramite.motivo_exencion_bonificacion
            else ""
        )
        msg = ChatMessage(
            role="assistant",
            content=(
                f"**Trámite CON pago requerido (acción del usuario):** `{tramite.concepto}`\n"
                f"- **Organismo:** {tramite.administracion}\n"
                f"- **Importe a abonar:** **{tramite.importe_eur:.2f} €**{bonus_txt}\n"
                f"- **Portal oficial de pago:** {tramite.portal_pago_url}\n"
                f"- **Guía con datos precargados:** `/cases/{expediente.id}/reports/by-template/{tramite.template_guia_id}`\n\n"
                f"Por seguridad, **todo pago debe realizarlo el usuario directamente en la sede oficial**. "
                f"Una vez abonado, confirma el pago y **sube el comprobante** (con NRC / referencia de autoliquidación) "
                f"para archivarlo en el expediente y desbloquear la tramitación."
            ),
            quick_actions=[
                {
                    "label": f"Subir comprobante de pago ({tramite.importe_eur:.2f} €)",
                    "action": f"upload_receipt:{tramite.id}",
                }
            ],
            agents_invoked=["CaseOrchestratorAgent", "PaymentProcedureService"],
        )
        if append_to_chat:
            expediente.mensajes.append(msg)
        return tramite, msg

    def submit_payment_receipt(
        self,
        expediente: Expediente,
        tramite_id: str,
        filename: str,
        file_bytes: bytes,
        saved_path: Optional[Path] = None,
    ) -> tuple[bool, TramitePago, ChatMessage]:
        """Valida el comprobante subido por el usuario, lo archiva con SHA-256 y desbloquea el trámite."""
        tramite = next((t for t in expediente.tramites_pago if t.id == tramite_id), None)
        if tramite is None:
            raise KeyError(f"Trámite de pago no encontrado: {tramite_id}")

        sha256_hex = hashlib.sha256(file_bytes).hexdigest()
        text = file_bytes.decode("utf-8", errors="ignore")

        nrc_match = NRC_RE.search(text)
        extracted_nrc = nrc_match.group(1).upper() if nrc_match else None

        amount_matches = AMOUNT_RE.findall(text)
        extracted_amount: Optional[float] = None
        if amount_matches:
            try:
                extracted_amount = float(amount_matches[-1].replace(",", "."))
            except ValueError:
                extracted_amount = None

        notes: list[str] = []
        valid = True

        if not extracted_nrc:
            valid = False
            notes.append(
                "No se detecta código NRC, número de autoliquidación o referencia de justificante en el comprobante."
            )

        if extracted_amount is not None and tramite.importe_eur > 0:
            if extracted_amount + 0.05 < tramite.importe_eur:
                valid = False
                notes.append(
                    f"Importe acreditado ({extracted_amount:.2f} €) inferior a la tasa requerida ({tramite.importe_eur:.2f} €). "
                    "Si hubo error en la autoliquidación, revisa el trámite de reintegro de pago indebido en Tràmits gencat."
                )
            else:
                notes.append(f"Importe verificado: {extracted_amount:.2f} €.")
        elif valid:
            notes.append("Comprobante con referencia/NRC detectada; importe pendiente de verificación visual.")

        meta = PAYMENT_CATALOG.get(tramite.codigo, {})
        doc_type = TipoDocumento(str(meta.get("doc_type", TipoDocumento.JUSTIFICANTE_TASA.value)))
        doc = Documento(
            filename=filename,
            doc_type=doc_type,
            mime_type="application/pdf" if filename.lower().endswith(".pdf") else "text/plain",
            file_path=str(saved_path) if saved_path else None,
            size_bytes=len(file_bytes),
            sha256=sha256_hex,
            validation_status=(
                EstadoValidacionDoc.VALIDO if valid else EstadoValidacionDoc.INCONSISTENTE
            ),
            confidence=0.95 if valid else 0.4,
            summary=f"Comprobante {tramite.codigo} ({'validado' if valid else 'rechazado'}) — NRC: {extracted_nrc or 'N/D'}",
            extracted_fields={
                "nrc_referencia": extracted_nrc,
                "importe_eur": extracted_amount,
                "tramite_pago_id": tramite.id,
            },
            notes=notes,
        )
        expediente.documentos.append(doc)

        tramite.referencia_pago_nrc = extracted_nrc
        tramite.importe_acreditado_eur = extracted_amount
        tramite.comprobante_doc_id = doc.id
        tramite.comprobante_sha256 = sha256_hex
        tramite.validacion_notas = notes

        if valid:
            tramite.estado = EstadoTramitePago.COMPROBANTE_VALIDADO
            tramite.confirmado_at = utc_now_iso()
            if tramite.codigo == "TASA_ICAEN":
                expediente.paquete_registro.fee_status = "pagada"
            msg = ChatMessage(
                role="assistant",
                content=(
                    f"**Comprobante de pago VALIDADO y archivado** (`{filename}`):\n"
                    f"- **Trámite:** {tramite.concepto}\n"
                    f"- **NRC / Referencia:** `{extracted_nrc}`\n"
                    f"- **SHA-256:** `{sha256_hex[:14]}…`\n"
                    f"El expediente queda desbloqueado respecto a este pago."
                ),
                attachments=[filename],
                agents_invoked=["PaymentProcedureService"],
            )
        else:
            tramite.estado = EstadoTramitePago.COMPROBANTE_RECHAZADO
            msg = ChatMessage(
                role="assistant",
                content=(
                    f"**Comprobante RECHAZADO** (`{filename}`): {' '.join(notes)}\n"
                    f"Por favor, revisa el documento y sube el justificante oficial de pago completo."
                ),
                attachments=[filename],
                agents_invoked=["PaymentProcedureService"],
            )

        expediente.mensajes.append(msg)
        return valid, tramite, msg
