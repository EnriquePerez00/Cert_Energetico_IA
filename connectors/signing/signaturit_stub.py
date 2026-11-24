"""Stub de proveedor Fase 2: Signaturit (QTSP / Firma Cualificada y Avanzada en la nube).

Ver especificación completa de arquitectura, endpoints, webhooks HMAC y variables
de entorno en `docs/PHASE2_SIGNATURIT.md`.
"""

from __future__ import annotations

import os
from typing import Optional

from connectors.signing.base import SignatureRequestPayload, SigningProvider
from connectors.signing.pades_verifier import verify_pades_pdf
from core.models.expediente import Expediente, SignatureEvidence, utc_now_iso


class SignaturitSigningProvider(SigningProvider):
    provider_id = "signaturit"
    display_name = "Signaturit QTSP (Fase 2 — Firma Cualificada y Avanzada en nube)"

    def __init__(self) -> None:
        self.api_token = os.getenv("SIGNATURIT_API_TOKEN")
        self.env = os.getenv("SIGNATURIT_ENV", "sandbox")

    def request_signature(
        self,
        expediente: Expediente,
        pdf_bytes: bytes,
        filename: str,
        signer_name: Optional[str] = None,
        signer_email: Optional[str] = None,
        signature_level: str = "QES_PAdES",
    ) -> SignatureRequestPayload:
        return SignatureRequestPayload(
            provider_id=self.provider_id,
            status="unsupported",
            instructions=(
                "Integración Signaturit planificada para Fase 2 (consultar docs/PHASE2_SIGNATURIT.md). "
                "Mientras tanto, utiliza el flujo Fase 1 con AutoFirma local y verificación PAdES."
            ),
            metadata={
                "env": self.env,
                "configured": bool(self.api_token),
                "signature_level": signature_level,
                "spec_doc": "docs/PHASE2_SIGNATURIT.md",
            },
        )

    def verify_signed_pdf(
        self,
        pdf_bytes: bytes,
        filename: str = "cee_firmado.pdf",
        expected_signer_name: Optional[str] = None,
    ) -> SignatureEvidence:
        res = verify_pades_pdf(pdf_bytes, filename=filename)
        return SignatureEvidence(
            provider=self.provider_id,
            status="firmada_verificada" if res.valid else "invalida",
            signature_level="QES_PAdES",
            signer_name=res.signer_name or expected_signer_name,
            signer_nif=res.signer_nif,
            issuer=res.issuer,
            signed_at=res.signed_at or (utc_now_iso() if res.valid else None),
            pdf_sha256=res.pdf_sha256,
            pades_valid=res.valid,
            modified_after_signing=res.modified_after_signing,
            verifier_engine=res.verifier_engine,
            verification_notes=res.notes,
        )
