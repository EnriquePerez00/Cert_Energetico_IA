"""Registro de proveedores de firma electrónica (Fase 1 AutoFirma/PAdES y Fase 2 Signaturit)."""

from __future__ import annotations

from connectors.signing.autofirma_local import AutoFirmaLocalProvider
from connectors.signing.base import SigningProvider
from connectors.signing.pades_verifier import verify_pades_pdf
from connectors.signing.signaturit_stub import SignaturitSigningProvider


def get_signing_provider(provider_id: str = "autofirma_local") -> SigningProvider:
    if provider_id == "signaturit":
        return SignaturitSigningProvider()
    return AutoFirmaLocalProvider()


__all__ = [
    "SigningProvider",
    "AutoFirmaLocalProvider",
    "SignaturitSigningProvider",
    "get_signing_provider",
    "verify_pades_pdf",
]
