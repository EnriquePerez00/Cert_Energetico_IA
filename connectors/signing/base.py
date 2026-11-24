"""Interfaz base para proveedores de firma electrónica (Fase 1 AutoFirma/PAdES y Fase 2 Signaturit)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from core.models.expediente import Expediente, SignatureEvidence


@dataclass
class SignatureRequestPayload:
    """Respuesta al iniciar un flujo de firma electrónica."""

    provider_id: str
    status: str  # "pending_local_action" | "pending_remote_signature" | "unsupported"
    launch_url: Optional[str] = None
    external_request_id: Optional[str] = None
    instructions: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SignatureVerificationResult:
    """Resultado de la verificación criptográfica / estructural de un PDF firmado (PAdES)."""

    valid: bool
    has_signature: bool
    modified_after_signing: bool
    pdf_sha256: str
    verifier_engine: str
    signer_name: Optional[str] = None
    signer_nif: Optional[str] = None
    issuer: Optional[str] = None
    signed_at: Optional[str] = None
    subfilter: Optional[str] = None
    notes: list[str] = field(default_factory=list)


class SigningProvider(ABC):
    provider_id: str
    display_name: str

    @abstractmethod
    def request_signature(
        self,
        expediente: Expediente,
        pdf_bytes: bytes,
        filename: str,
        signer_name: Optional[str] = None,
        signer_email: Optional[str] = None,
        signature_level: str = "QES_PAdES",
    ) -> SignatureRequestPayload:
        """Inicia una solicitud de firma electrónica sobre el PDF del CEE o autorización."""

    @abstractmethod
    def verify_signed_pdf(
        self,
        pdf_bytes: bytes,
        filename: str = "cee_firmado.pdf",
        expected_signer_name: Optional[str] = None,
    ) -> SignatureEvidence:
        """Valida la integridad PAdES del PDF firmado y devuelve SignatureEvidence."""
