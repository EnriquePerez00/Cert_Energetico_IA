"""Verificador de firmas electrónicas PAdES en documentos PDF.

Si `pyhanko` está instalado en el entorno, realiza validación criptográfica completa.
En entornos sin `pyhanko`, aplica un verificador estructural PAdES estricto que valida:
- Cabecera PDF válida (`%PDF-`)
- Presencia de diccionario de firma `/Type /Sig` y `/SubFilter` reconocido
  (`ETSI.CAdES.detached`, `adbe.pkcs7.detached`, `adbe.pkcs7.sha1`, `ETSI.RFC3161`)
- Cobertura exacta del `/ByteRange` hasta el final del archivo (detecta alteraciones post-firma)
- Extracción de metadatos `/Name`, `/M`, `/Reason` y cálculo de huella inmutable SHA-256
"""

from __future__ import annotations

import hashlib
import io
import re
from typing import Optional

from connectors.signing.base import SignatureVerificationResult

ALLOWED_SUBFILTERS = (
    b"ETSI.CAdES.detached",
    b"adbe.pkcs7.detached",
    b"adbe.pkcs7.sha1",
    b"ETSI.RFC3161",
)

BYTERANGE_RE = re.compile(
    rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]"
)
SUBFILTER_RE = re.compile(rb"/SubFilter\s*/([A-Za-z0-9._-]+)")
NAME_RE = re.compile(rb"/Name\s*\(([^)]{1,200})\)")
DATE_RE = re.compile(rb"/M\s*\((D:[^)]{4,40})\)")
NIF_RE = re.compile(r"\b([0-9XYZ][0-9]{7}[A-Z])\b", re.IGNORECASE)


def _try_pyhanko_verify(pdf_bytes: bytes, sha256_hex: str) -> Optional[SignatureVerificationResult]:
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
    except ImportError:
        return None

    notes: list[str] = []
    try:
        reader = PdfFileReader(io.BytesIO(pdf_bytes))
        embedded = list(reader.embedded_signatures)
        if not embedded:
            return SignatureVerificationResult(
                valid=False,
                has_signature=False,
                modified_after_signing=False,
                pdf_sha256=sha256_hex,
                verifier_engine="pyhanko",
                notes=["El PDF no contiene ninguna firma electrónica PAdES incrustada."],
            )
        sig = embedded[-1]
        status = validate_pdf_signature(sig)
        intact = bool(getattr(status, "intact", False))
        valid_crypto = bool(getattr(status, "valid", False))
        modified = not intact
        signer_cert = getattr(status, "signing_cert", None)
        signer_name = signer_cert.subject.human_friendly if signer_cert else None
        issuer = signer_cert.issuer.human_friendly if signer_cert else None
        nif_match = NIF_RE.search(signer_name or "")
        notes.append(f"Verificación criptográfica pyHanko: intact={intact}, valid={valid_crypto}.")
        if modified:
            notes.append("ALERTA: el PDF ha sido modificado tras estamparse la firma electrónica.")
        return SignatureVerificationResult(
            valid=intact and valid_crypto,
            has_signature=True,
            modified_after_signing=modified,
            pdf_sha256=sha256_hex,
            verifier_engine="pyhanko",
            signer_name=signer_name,
            signer_nif=nif_match.group(1).upper() if nif_match else None,
            issuer=issuer,
            signed_at=str(getattr(status, "signer_reported_dt", "")) or None,
            subfilter=str(sig.sig_object.get("/SubFilter", "")) or None,
            notes=notes,
        )
    except Exception as exc:  # pragma: no cover - fallback defensivo
        return SignatureVerificationResult(
            valid=False,
            has_signature=False,
            modified_after_signing=False,
            pdf_sha256=sha256_hex,
            verifier_engine="pyhanko",
            notes=[f"Error analizando firma PAdES con pyHanko: {exc}"],
        )


def verify_pades_pdf(
    pdf_bytes: bytes,
    filename: str = "cee_firmado.pdf",
) -> SignatureVerificationResult:
    """Verifica la presencia e integridad de firma PAdES en un PDF y devuelve su SHA-256."""
    sha256_hex = hashlib.sha256(pdf_bytes).hexdigest()

    if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF-"):
        return SignatureVerificationResult(
            valid=False,
            has_signature=False,
            modified_after_signing=False,
            pdf_sha256=sha256_hex,
            verifier_engine="structural_pades",
            notes=[f"El archivo '{filename}' no tiene cabecera PDF válida (%PDF-)."],
        )

    pyhanko_res = _try_pyhanko_verify(pdf_bytes, sha256_hex)
    if pyhanko_res is not None:
        return pyhanko_res

    notes: list[str] = []
    has_sig_dict = b"/Type /Sig" in pdf_bytes or b"/Type/Sig" in pdf_bytes
    subfilters = SUBFILTER_RE.findall(pdf_bytes)
    byteranges = BYTERANGE_RE.findall(pdf_bytes)

    if not has_sig_dict and not subfilters and not byteranges:
        return SignatureVerificationResult(
            valid=False,
            has_signature=False,
            modified_after_signing=False,
            pdf_sha256=sha256_hex,
            verifier_engine="structural_pades",
            notes=[
                "El PDF no contiene diccionario de firma electrónica PAdES (/Type /Sig, /SubFilter, /ByteRange). "
                "Debe firmarse con certificado reconocido (CatCert / FNMT / colegial) mediante AutoFirma o CE3X."
            ],
        )

    subfilter_str = subfilters[-1].decode("latin-1", errors="ignore") if subfilters else None
    subfilter_ok = any(sf in ALLOWED_SUBFILTERS for sf in subfilters)
    if not subfilter_ok:
        notes.append(
            f"SubFilter de firma no estándar o ausente ({subfilter_str or 'ninguno'}). "
            "Se recomienda PAdES (ETSI.CAdES.detached o adbe.pkcs7.detached)."
        )

    modified_after_signing = False
    byterange_ok = False
    if byteranges:
        b0, b1, b2, b3 = (int(x) for x in byteranges[-1])
        covered_end = b2 + b3
        total_len = len(pdf_bytes)
        if b0 == 0 and b1 > 0 and b2 > b1 and covered_end == total_len:
            byterange_ok = True
            notes.append(
                f"Integridad ByteRange verificada: la firma cubre exactamente los {total_len} bytes del PDF."
            )
        elif covered_end < total_len:
            modified_after_signing = True
            notes.append(
                f"ALERTA DE INTEGRIDAD: se detectan {total_len - covered_end} bytes añadidos tras la firma "
                f"(ByteRange cubre hasta {covered_end}, tamaño actual {total_len}). El ICAEN rechazará PDFs alterados."
            )
        else:
            modified_after_signing = True
            notes.append(
                f"ByteRange incoherente (cubre {covered_end} bytes pero el archivo tiene {total_len} bytes)."
            )
    else:
        notes.append("No se encontró campo /ByteRange en la firma PDF; no se puede certificar integridad post-firma.")

    signer_name: Optional[str] = None
    signer_nif: Optional[str] = None
    names = NAME_RE.findall(pdf_bytes)
    if names:
        signer_name = names[-1].decode("latin-1", errors="ignore").strip()
        nif_match = NIF_RE.search(signer_name)
        if nif_match:
            signer_nif = nif_match.group(1).upper()

    signed_at: Optional[str] = None
    dates = DATE_RE.findall(pdf_bytes)
    if dates:
        signed_at = dates[-1].decode("latin-1", errors="ignore").strip()

    is_valid = bool(subfilter_ok and byterange_ok and not modified_after_signing)
    if is_valid:
        notes.append(
            "Validación estructural PAdES superada (instalar 'pyhanko' para validación criptográfica completa de cadena OCSP/TSL)."
        )

    return SignatureVerificationResult(
        valid=is_valid,
        has_signature=True,
        modified_after_signing=modified_after_signing,
        pdf_sha256=sha256_hex,
        verifier_engine="structural_pades",
        signer_name=signer_name,
        signer_nif=signer_nif,
        issuer=None,
        signed_at=signed_at,
        subfilter=subfilter_str,
        notes=notes,
    )
