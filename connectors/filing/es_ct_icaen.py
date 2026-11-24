"""Conector de tramitación ICAEN (Cataluña — Tràmits gencat)."""

from __future__ import annotations

from uuid import uuid4

from connectors.filing.base import FilingConnector, FilingValidationResult, SubmissionReceipt
from core.models.expediente import (
    ChecklistItem,
    Expediente,
    FamiliaEdificacion,
    TipoDocumento,
)


class IcaenFilingConnector(FilingConnector):
    connector_id = "es-ct-icaen"
    portal_name = "ICAEN — Tràmits gencat (Catalunya)"

    def _infer_object_type(self, expediente: Expediente) -> str:
        if expediente.familia in (
            FamiliaEdificacion.B_OBRA_NUEVA,
            FamiliaEdificacion.D_EDIFICIO_PUBLICO_250,
            FamiliaEdificacion.F_EDIFICIO_ITE,
        ):
            return "edificio"
        if expediente.familia == FamiliaEdificacion.C_REFORMA_AMPLIACION:
            return "ampliacion"
        return expediente.inmueble.objeto_registral or "unidad"

    def validate_package(self, expediente: Expediente, mandatory_fields: list[str]) -> FilingValidationResult:
        blockers: list[str] = []
        object_type = self._infer_object_type(expediente)

        # 1. Campos obligatorios de la familia
        missing_fields = [
            f for f in mandatory_fields if not getattr(expediente.inmueble, f, None)
        ]
        if missing_fields:
            blockers.append(
                f"Faltan datos obligatorios de la familia {expediente.familia.value}: {', '.join(missing_fields)}"
            )

        # 2. Contradicciones críticas sin resolver
        critical = expediente.hallazgos_criticos_abiertos
        if critical:
            blockers.append(
                f"Existen {len(critical)} contradicciones críticas sin resolver en auditoría."
            )

        # 3. Validación presencial y firma del técnico competente (HITL obligatorio)
        tech = expediente.borrador_tecnico
        pkg = expediente.paquete_registro
        if not tech.technician_validated:
            blockers.append(
                "Falta validación presencial / revisión técnica por técnico competente habilitado (HITL)."
            )
        if not pkg.technician_signed:
            blockers.append(
                "Falta firma electrónica del técnico competente habilitado (no se permite firma automática)."
            )

        # 4. Verificación XML y PDF consistentes
        doc_types = {d.doc_type for d in expediente.documentos}
        xml_present = TipoDocumento.XML_CEE in doc_types or pkg.xml_present
        pdf_present = TipoDocumento.PDF_CEE in doc_types or pkg.pdf_present
        xml_pdf_consistent = xml_present and pdf_present and not any(
            h.category == "xml_pdf" and h.status == "abierto"
            for h in expediente.hallazgos_auditoria
        )
        if not xml_present:
            blockers.append("Falta archivo XML del certificado generado con programa reconocido.")
        if not pdf_present:
            blockers.append("Falta archivo PDF del certificado firmado por el técnico.")
        if xml_present and pdf_present and not xml_pdf_consistent:
            blockers.append("Inconsistencia detectada entre el archivo XML y el PDF del certificado.")

        # 5. Legitimación / titularidad o representación
        representation_verified = bool(
            expediente.inmueble.titular_nombre
            and (
                TipoDocumento.ESCRITURA_NOTA_SIMPLE in doc_types
                or TipoDocumento.REPRESENTACION_TITULARIDAD in doc_types
                or pkg.representation_verified
            )
        )
        if not representation_verified:
            blockers.append(
                "Falta acreditar titularidad o autorización de representación del propietario/promotor."
            )

        # 6. Tasa ICAEN confirmada explícitamente (nunca pago automático sin confirmación)
        fee_ok = pkg.fee_status in ("confirmada_usuario", "pagada") or (
            TipoDocumento.JUSTIFICANTE_TASA in doc_types
        )
        if not fee_ok:
            blockers.append(
                f"Falta confirmación explícita / justificante de tasa autonómica ICAEN ({pkg.fee_amount_eur:.2f} €)."
            )

        checklist = [
            ChecklistItem(
                id="icaen_datos_familia",
                category="casuistica",
                label=f"Datos obligatorios completos (Familia {expediente.familia.value})",
                required=True,
                completed=len(missing_fields) == 0,
                notes=", ".join(missing_fields) if missing_fields else "Completo",
            ),
            ChecklistItem(
                id="icaen_auditoria_limpia",
                category="casuistica",
                label="Sin contradicciones críticas de auditoría",
                required=True,
                completed=len(critical) == 0,
                notes=f"{len(critical)} críticas abiertas" if critical else "Coherente",
            ),
            ChecklistItem(
                id="icaen_objeto",
                category="casuistica",
                label=f"Tipo de objeto registral ICAEN definido ({object_type})",
                required=True,
                completed=bool(object_type),
                notes=f"Objeto: {object_type}",
            ),
            ChecklistItem(
                id="icaen_legitimacion",
                category="casuistica",
                label="Titularidad / representación acreditada",
                required=True,
                completed=representation_verified,
            ),
            ChecklistItem(
                id="icaen_visita_tecnica",
                category="hitl",
                label="Inspección presencial y validación por técnico competente (HITL)",
                required=True,
                completed=tech.technician_validated,
                notes=tech.technician_name or "Pendiente de técnico",
            ),
            ChecklistItem(
                id="icaen_xml_pdf",
                category="casuistica",
                label="Consistencia XML–PDF (programa reconocido)",
                required=True,
                completed=xml_pdf_consistent,
            ),
            ChecklistItem(
                id="icaen_firma_tecnico",
                category="hitl",
                label="Firma electrónica habilitada del técnico competente (HITL)",
                required=True,
                completed=pkg.technician_signed,
            ),
            ChecklistItem(
                id="icaen_tasa",
                category="tasa",
                label=f"Confirmación / justificante de tasa ICAEN ({pkg.fee_amount_eur:.2f} €)",
                required=True,
                completed=fee_ok,
                notes=pkg.fee_status,
            ),
        ]

        return FilingValidationResult(
            ready_to_file=len(blockers) == 0,
            blocking_reasons=blockers,
            checklist=checklist,
            object_type=object_type,
            xml_present=xml_present,
            pdf_present=pdf_present,
            xml_pdf_consistent=xml_pdf_consistent,
            representation_verified=representation_verified,
        )

    def submit(self, expediente: Expediente) -> SubmissionReceipt:
        ref = f"ICAEN-BCN-{uuid4().hex[:8].upper()}"
        label = f"ETQ-CT-{expediente.borrador_tecnico.estimated_rating or 'E'}-{uuid4().hex[:6].upper()}"
        return SubmissionReceipt(
            submitted=True,
            reference_code=ref,
            label_code=label,
            message=(
                f"Expediente tramitado ante {self.portal_name}. "
                f"Justificante de registro: {ref}. Etiqueta emitida: {label}."
            ),
        )

    def register_subsanacion(self, expediente: Expediente, reason: str) -> SubmissionReceipt:
        return SubmissionReceipt(
            submitted=False,
            reference_code=expediente.paquete_registro.submission_reference,
            message=f"Requerimiento de subsanación ICAEN registrado: {reason}",
            subsanacion_required=True,
            subsanacion_reason=reason,
        )
