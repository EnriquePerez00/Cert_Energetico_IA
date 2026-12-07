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

    @staticmethod
    def compute_effective_fee(
        base_fee_eur: float, rating: str | None
    ) -> tuple[float, bool, str | None]:
        """Calcula la tasa efectiva del ICAEN según calificación energética:
        - Letra A: EXENTA (0,00 €) -> pasa a trámite SIN_PAGO_AGENTE.
        - Letra B: Bonificación 50% -> sigue siendo CON_PAGO_USUARIO.
        - Letras C–G o sin estimar: tarifa completa -> CON_PAGO_USUARIO.
        """
        letter = (rating or "").strip().upper()
        if letter == "A":
            return 0.0, True, "Exención 100% tasa ICAEN por calificación energética A."
        if letter == "B":
            return round(base_fee_eur * 0.5, 2), False, "Bonificación 50% tasa ICAEN por calificación energética B."
        return round(base_fee_eur, 2), False, None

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

        # 3. Validación presencial, Acta de Visita firmada (art. 6.5 RD 390/2021) y firma del técnico (HITL)
        tech = expediente.borrador_tecnico
        pkg = expediente.paquete_registro
        doc_types = {d.doc_type for d in expediente.documentos}

        if not tech.technician_validated:
            blockers.append(
                "Falta validación presencial / revisión técnica por técnico competente habilitado (HITL)."
            )

        acta_visita_firmada = bool(pkg.acta_visita_firmada or TipoDocumento.ACTA_VISITA in doc_types)
        if not acta_visita_firmada:
            blockers.append(
                "Falta Acta de Visita Presencial firmada por el cliente/representante y el técnico (art. 6.5 RD 390/2021)."
            )

        sig_ev = pkg.signature_evidence
        pdf_docs = [d for d in expediente.documentos if d.doc_type == TipoDocumento.PDF_CEE]
        latest_pdf_sha = pdf_docs[-1].sha256 if pdf_docs else None
        signature_integrity_ok = pkg.technician_signed
        if sig_ev is not None:
            if sig_ev.modified_after_signing or not sig_ev.pades_valid:
                signature_integrity_ok = False
                blockers.append(
                    "Firma electrónica PAdES inválida o documento PDF modificado tras la firma."
                )
            elif latest_pdf_sha and sig_ev.pdf_sha256 and latest_pdf_sha != sig_ev.pdf_sha256:
                signature_integrity_ok = False
                blockers.append(
                    "El PDF del CEE actual no coincide con la huella SHA-256 del PDF firmado (alteración post-firma)."
                )
        if not pkg.technician_signed:
            blockers.append(
                "Falta firma electrónica del técnico competente habilitado (no se permite firma automática)."
            )

        # 4. Verificación XML y PDF consistentes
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
        has_rep_doc = (
            TipoDocumento.REPRESENTACION_TITULARIDAD in doc_types
            or TipoDocumento.DECLARACION_REPRESENTACION in doc_types
        )
        if expediente.inmueble.tramita_tercero:
            representation_verified = bool(
                expediente.inmueble.titular_nombre and has_rep_doc
            )
            if not representation_verified:
                blockers.append(
                    "Tramita un tercero: falta autorización o declaración responsable de representación del titular."
                )
        else:
            representation_verified = bool(
                expediente.inmueble.titular_nombre
                and (
                    TipoDocumento.ESCRITURA_NOTA_SIMPLE in doc_types
                    or has_rep_doc
                    or pkg.representation_verified
                )
            )
            if not representation_verified:
                blockers.append(
                    "Falta acreditar titularidad o autorización de representación del propietario/promotor."
                )

        # 6. Tasa ICAEN (exenta si letra A -> SIN_PAGO_AGENTE; si > 0 € requiere pago/comprobante usuario)
        fee_exempt = pkg.fee_amount_eur <= 0.0 or (
            (tech.estimated_rating or "").strip().upper() == "A"
        )
        has_validated_receipt = any(
            t.codigo == "TASA_ICAEN" and t.estado.value == "COMPROBANTE_VALIDADO"
            for t in expediente.tramites_pago
        )
        fee_ok = (
            fee_exempt
            or has_validated_receipt
            or pkg.fee_status in ("confirmada_usuario", "pagada", "exenta_sin_pago")
            or (TipoDocumento.JUSTIFICANTE_TASA in doc_types)
        )
        if not fee_ok:
            blockers.append(
                f"Trámite con pago pendiente por el usuario: falta abonar la tasa autonómica ICAEN "
                f"({pkg.fee_amount_eur:.2f} €) y adjuntar el comprobante en el chat."
            )

        # 7. Límites de formato y tamaño de adjuntos para Tràmits gencat (máx. 15 MB por archivo)
        #    Los archivos auxiliares de inventario/cálculo (.xlsx, .xls, .csv, .docx) se usan para
        #    extracción interna y no se suben directamente a la sede ICAEN.
        max_bytes = 15 * 1024 * 1024
        allowed_exts = {".pdf", ".xml", ".cex", ".jpg", ".jpeg", ".png", ".txt", ".json", ".zip", ".dwg", ".dxf", ".gml"}
        auxiliary_exts = {".xlsx", ".xls", ".csv", ".docx", ".ifc", ".bc3"}
        oversized = [d.filename for d in expediente.documentos if d.size_bytes and d.size_bytes > max_bytes]
        bad_ext = [
            d.filename
            for d in expediente.documentos
            if "." in d.filename
            and f".{d.filename.rsplit('.', 1)[-1].lower()}" not in allowed_exts
            and f".{d.filename.rsplit('.', 1)[-1].lower()}" not in auxiliary_exts
        ]
        attachments_valid = not oversized and not bad_ext
        if oversized:
            blockers.append(f"Adjuntos superan el límite de 15 MB de la sede ICAEN: {', '.join(oversized)}")
        if bad_ext:
            blockers.append(f"Adjuntos con formato no admitido por la sede ICAEN: {', '.join(bad_ext)}")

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
                id="icaen_acta_visita",
                category="hitl",
                label="Acta de visita presencial firmada por cliente y técnico (RD 390/2021, art. 6.5)",
                required=True,
                completed=acta_visita_firmada,
                notes=(
                    "Firmada y acreditada"
                    if acta_visita_firmada
                    else "Pendiente firma del cliente y técnico (template TPL_ACTA_VISITA)"
                ),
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
                label="Firma electrónica habilitada e integridad PAdES del técnico (HITL)",
                required=True,
                completed=signature_integrity_ok,
                notes=(
                    f"PAdES verificado ({sig_ev.verifier_engine}, SHA-256 {sig_ev.pdf_sha256[:10]}…)"
                    if sig_ev and sig_ev.pades_valid and sig_ev.pdf_sha256
                    else (sig_ev.status if sig_ev else ("Confirmada" if pkg.technician_signed else "Pendiente"))
                ),
            ),
            ChecklistItem(
                id="icaen_tasa",
                category="tasa",
                label=f"Confirmación / justificante de tasa ICAEN ({pkg.fee_amount_eur:.2f} €)",
                required=True,
                completed=fee_ok,
                notes=pkg.fee_status,
            ),
            ChecklistItem(
                id="icaen_adjuntos_limites",
                category="casuistica",
                label="Formatos y límites de tamaño de adjuntos (≤ 15 MB)",
                required=True,
                completed=attachments_valid,
                notes="OK" if attachments_valid else "Revisar tamaño/formato",
            ),
            ChecklistItem(
                id="icaen_fase_cee_vinculo",
                category="normativa",
                label=f"Fase CEE ({tech.cee_phase}) y vigencia legal ({tech.validity_years} años · RD 390/2021)",
                required=False,
                completed=True,
                notes=(
                    "CEE de Proyecto (Ex-Ante, Art. 8) vinculado a Licencia de Obras"
                    if tech.cee_phase == "proyecto"
                    else (
                        "CEE de Edificio Terminado (Ex-Post, Art. 8) vinculado a CFO y Cédula"
                        if tech.cee_phase == "edificio_terminado"
                        else f"CEE Existente · registro <= 1 mes desde firma · vigencia {tech.validity_years} años"
                    )
                ),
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
            acta_visita_firmada=acta_visita_firmada,
            attachments_valid=attachments_valid,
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
