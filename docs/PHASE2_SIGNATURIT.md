# Fase 2 — Integración de Firma Digital en la Nube con Signaturit (QTSP)

> **Estado:** Especificación técnica lista para desarrollo futuro.  
> **Prerrequisito completado en Fase 1:** Interfaz abstracta [`connectors/signing/base.py`](../connectors/signing/base.py), verificador criptográfico/estructural [`connectors/signing/pades_verifier.py`](../connectors/signing/pades_verifier.py), modelo `SignatureEvidence` en [`core/models/expediente.py`](../core/models/expediente.py) y stub [`connectors/signing/signaturit_stub.py`](../connectors/signing/signaturit_stub.py).

---

## 1. Objetivo y encaje legal (eIDAS · Ley 39/2015 · RD 390/2021 · ICAEN)

Signaturit actúa como **Prestador Cualificado de Servicios de Confianza (QTSP)** supervisado en España/UE. En `Cert_Energetico_IA` cubrirá **dos flujos diferenciados** dentro del mismo expediente:

| Flujo | Firmante | Documento | Nivel eIDAS requerido | Formato de salida |
| :--- | :--- | :--- | :--- | :--- |
| **A. Firma Técnica del CEE** | Técnico competente habilitado (Arquitecto / Aparejador / Ingeniero) | Informe CEE PDF (CE3X / HULC / CYPETHERM) + Anexos técnicos | **Firma Electrónica Cualificada (QES)** mediante certificado cualificado en la nube (HSM cualificado / IvSign) o certificado local | **PAdES-B-LT / PAdES-LTA** (con sello de tiempo cualificado TSA y validación a largo plazo LTV para los 10 años de vigencia) |
| **B. Autorización de Representación** | Propietario / Promotor (solo cuando `inmueble.tramita_tercero = true`) | Declaración responsable / autorización de presentación ante ICAEN | **Firma Electrónica Avanzada (AES)** (biométrica + SMS OTP + documento probatorio) | PDF firmado + **Audit Trail** certificado |

---

## 2. Arquitectura de integración

```mermaid
sequenceDiagram
    participant UI as Panel HITL (FastAPI/HTMX)
    participant Orch as CaseOrchestratorAgent
    participant Sig as SignaturitSigningProvider
    participant API as Signaturit REST API v3
    participant User as Técnico / Propietario
    participant Ver as pades_verifier (pyHanko)

    UI->>Orch: 1. Solicitar firma (POST /cases/{id}/hitl/sign-signaturit)
    Orch->>Sig: 2. request_signature(expediente, pdf_bytes, level)
    Sig->>API: 3. POST /v3/signatures.json (multipart PDF + recipients + callback_url)
    API-->>Sig: 4. 201 Created {id, documents[].id, sign_url}
    Sig-->>Orch: 5. SignatureEvidence(status="solicitada", external_request_id)
    Orch-->>UI: 6. Muestra enlace/iframe de firma y estado "Pendiente de firma"

    User->>API: 7. Autoriza firma (2FA PIN+OTP / certificado cualificado HSM)
    API->>UI: 8. Webhook POST /webhooks/signaturit (HMAC-SHA256)
    UI->>Sig: 9. Verifica firma HMAC + GET /v3/signatures/{id}/documents/{doc_id}/download/signed
    Sig->>Ver: 10. verify_pades_pdf(signed_pdf_bytes) + congela SHA-256
    Ver-->>Orch: 11. SignatureEvidence(status="firmada_verificada", pades_valid=True)
    Orch->>Orch: 12. Re-evalúa FilingCasuistryAgent -> desbloquea botón "Tramitar en ICAEN"
```

---

## 3. Variables de entorno y configuración

Añadir al `.env` (nunca en repositorio):

```env
# Proveedor activo: "autofirma_local" (Fase 1) | "signaturit" (Fase 2)
CEE_SIGNING_PROVIDER=signaturit

# Entorno Signaturit: "sandbox" | "production"
SIGNATURIT_ENV=sandbox
SIGNATURIT_API_BASE_SANDBOX=https://api.sandbox.signaturit.com
SIGNATURIT_API_BASE_PROD=https://api.signaturit.com

# Credenciales y seguridad de Webhook
SIGNATURIT_API_TOKEN=sgn_live_xxxxxxxxxxxxxxxxxxxxxxxxx
SIGNATURIT_WEBHOOK_SECRET=whsec_xxxxxxxxxxxxxxxxxxxxxxxxx
SIGNATURIT_CALLBACK_URL=https://tu-dominio.es/webhooks/signaturit

# Opciones de firma por defecto
SIGNATURIT_TECH_DELIVERY_TYPE=url     # "email" | "url" (embebible en iframe HITL)
SIGNATURIT_ENABLE_LTV=true            # PAdES-LTA / sello de tiempo cualificado
```

---

## 4. Contrato de endpoints Signaturit API v3 a implementar

Implementar dentro de [`connectors/signing/signaturit_stub.py`](../connectors/signing/signaturit_stub.py) (renombrando o ampliando `SignaturitSigningProvider`) usando `httpx.Client` (ya incluido en dependencias de desarrollo; mover `httpx` a `dependencies` en `pyproject.toml`):

### 4.1 Crear solicitud de firma (`POST /v3/signatures.json`)
* **Headers**: `Authorization: Bearer ${SIGNATURIT_API_TOKEN}`
* **Multipart form-data**:
  * `files[0]`: binario del PDF del CEE (o declaración de representación)
  * `recipients[0][name]`: nombre completo del técnico competente o propietario
  * `recipients[0][email]`: correo del firmante
  * `recipients[0][phone]`: teléfono móvil (si `require_sms_otp=true`)
  * `delivery_type`: `"url"` (para abrir en el panel HITL) o `"email"`
  * `subject`: `"Firma CEE — Expediente {expediente.id} ({inmueble.direccion})"`
  * `data[expediente_id]`: `{expediente.id}` (metadato devuelto en el webhook)
  * `data[signature_level]`: `"QES_PAdES"` o `"AES_REPRESENTACION"`
  * `callback_url`: `${SIGNATURIT_CALLBACK_URL}`
  * **Para QES (Técnico)**: activar perfil de certificado cualificado en nube / IvSign HSM contratado en la cuenta de Signaturit (`signature_type=qualified` / `certificate_id` según plan Signaturit/Ivnosys).

### 4.2 Consultar estado (`GET /v3/signatures/{signature_id}.json`)
* Mapeo de estados Signaturit → `SignatureEvidence.status`:
  * `ready`, `in_queue`, `sent`, `opened` → `"solicitada"`
  * `completed`, `signed` → descargar PDF y pasar `verify_pades_pdf()` → `"firmada_verificada"` (o `"invalida"` / `"alterada_post_firma"`)
  * `declined`, `expired`, `error`, `canceled` → `"invalida"`

### 4.3 Descargar PDF firmado y Audit Trail
* **PDF firmado**: `GET /v3/signatures/{signature_id}/documents/{document_id}/download/signed`
* **Documento probatorio (Audit Trail)**: `GET /v3/signatures/{signature_id}/documents/{document_id}/download/audit_trail`
* Ambos archivos se guardan en el almacén local (`SQLiteCaseStore.save_upload`) y el PDF firmado pasa obligatoriamente por [`verify_pades_pdf`](../connectors/signing/pades_verifier.py) antes de activar `technician_signed = True`.

---

## 5. Endpoint de Webhook en FastAPI (`web/app.py`)

Añadir `POST /webhooks/signaturit`:

1. **Verificación de autenticidad**: comprobar firma HMAC-SHA256 del cuerpo usando `SIGNATURIT_WEBHOOK_SECRET` (comparación en tiempo constante con `hmac.compare_digest`). Rechazar con `401 Unauthorized` si falla.
2. **Idempotencia**: comprobar si `external_request_id` ya figura como `"firmada_verificada"` para evitar reprocesados duplicados.
3. **Procesamiento de eventos**:
   * `document_signed` / `signature_completed`:
     1. Descargar el PDF firmado y el Audit Trail desde Signaturit.
     2. Invocar `orchestrator.hitl_sign_upload_pdf(expediente_id, filename, signed_bytes, provider_id="signaturit")`.
     3. Registrar `AgentTraceEvent` con `external_request_id` y `sha256`.
   * `document_declined` / `document_expired`:
     1. Actualizar `SignatureEvidence.status = "invalida"` y añadir nota en el chat del expediente para que el técnico reintente.
4. Responder `200 OK` rápido (si la descarga tarda, delegar en `BackgroundTasks` de FastAPI).

---

## 6. Seguridad, cumplimiento y pruebas antes de producción

* **Zero-trust post-firma**: incluso cuando el PDF provenga de Signaturit, `pades_verifier.py` (con `pyhanko` instalado en producción) debe validar siempre integridad PAdES y congelar el `sha256` en `FilingPackage.signature_evidence`.
* **Validación contra AOC / VALIDe**: opcionalmente añadir comprobación contra el **Validador de l'AOC** (Cataluña) antes del envío a Tràmits gencat para confirmar que el certificado cualificado es reconocido en la TSL española/europea.
* **RGPD y retención**:
  * Activar purga automática de documentos en Signaturit tras descarga confirmada y verificación `sha256` (minimización de datos).
  * Conservar el PDF firmado + Audit Trail en bóveda cifrada durante al menos los **10 años de vigencia** del CEE.
* **Plan de pruebas en Sandbox**:
  1. Test unitario con `respx`/`httpx.MockTransport` para `request_signature`, webhook HMAC válido/inválido y descarga de PDF firmado.
  2. Test E2E en `api.sandbox.signaturit.com` con técnico simulado (QES) + propietario simulado (`tramita_tercero=True`, AES).
  3. Verificación de que cualquier modificación de 1 byte en el PDF descargado dispara `alterada_post_firma` y bloquea `IcaenFilingConnector.validate_package()`.
