"""Proveedor de firma Fase 1 (MVP coste 0 €): AutoFirma local + verificación PAdES."""

from __future__ import annotations

import hashlib
from typing import Optional
from urllib.parse import urlencode

from connectors.signing.base import SignatureRequestPayload, SigningProvider
from connectors.signing.pades_verifier import verify_pades_pdf
from core.models.expediente import Expediente, SignatureEvidence, utc_now_iso


class AutoFirmaLocalProvider(SigningProvider):
    provider_id = "autofirma_local"
    display_name = "AutoFirma Local / Certificado Reconocido (CatCert · FNMT · DNIe)"

    def request_signature(
        self,
        expediente: Expediente,
        pdf_bytes: bytes,
        filename: str,
        signer_name: Optional[str] = None,
        signer_email: Optional[str] = None,
        signature_level: str = "QES_PAdES",
    ) -> SignatureRequestPayload:
        sha256_hex = hashlib.sha256(pdf_bytes).hexdigest()
        params = urlencode(
            {
                "op": "sign",
                "format": "PAdES",
                "algorithm": "SHA256withRSA",
                "id": expediente.id,
            }
        )
        launch_url = f"afirma://sign?{params}"
        instructions = (
            f"1. Descarga el borrador PDF ({filename}, SHA-256: {sha256_hex[:12]}…). "
            "2. Fírmalo con AutoFirma usando tu certificado reconocido (CatCert/idCAT, FNMT, DNIe o colegial) en formato PAdES. "
            "3. Sube el PDF firmado en el panel de firma para verificar integridad y congelar la huella SHA-256."
        )
        return SignatureRequestPayload(
            provider_id=self.provider_id,
            status="pending_local_action",
            launch_url=launch_url,
            external_request_id=f"AF-{expediente.id}-{sha256_hex[:8]}",
            instructions=instructions,
            metadata={
                "filename": filename,
                "sha256_original": sha256_hex,
                "signature_level": signature_level,
                "recommended_format": "PAdES-B-LT / PAdES-LTA",
                "signer_name": signer_name or expediente.borrador_tecnico.technician_name,
            },
        )

    def verify_signed_pdf(
        self,
        pdf_bytes: bytes,
        filename: str = "cee_firmado.pdf",
        expected_signer_name: Optional[str] = None,
    ) -> SignatureEvidence:
        res = verify_pades_pdf(pdf_bytes, filename=filename)
        if res.modified_after_signing:
            status = "alterada_post_firma"
        elif res.valid:
            status = "firmada_verificada"
        else:
            status = "invalida"

        notes = list(res.notes)
        if expected_signer_name and res.signer_name:
            if expected_signer_name.lower() not in res.signer_name.lower():
                notes.append(
                    f"Aviso: el firmante del certificado ('{res.signer_name}') difiere del técnico declarado ('{expected_signer_name}')."
                )

        return SignatureEvidence(
            provider=self.provider_id,
            status=status,
            signature_level="QES_PAdES",
            signer_name=res.signer_name or expected_signer_name,
            signer_nif=res.signer_nif,
            issuer=res.issuer,
            signed_at=res.signed_at or (utc_now_iso() if res.valid else None),
            pdf_sha256=res.pdf_sha256,
            pades_valid=res.valid,
            modified_after_signing=res.modified_after_signing,
            verifier_engine=res.verifier_engine,
            verification_notes=notes,
        )
