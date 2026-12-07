# Implementación Completada: Catálogo Central de Certificados CEE

## ✅ Estado Final

**16/16 tests PASANDO** | **0 breaking changes** | **E2E CEE_EXISTENTE validado**

## Arquitectura Implementada

### 1. Catálogo Central (packs/certificates/catalog.yaml)

4 tipos de certificado por ciclo de vida:
- **CEE_PROYECTO**: Fase Ex-Ante (Familia B, C)
- **CEE_OBRA_TERMINADA**: Fase Ex-Post (Familia B, C)
- **CEE_EXISTENTE**: Fase Única ⭐ PRODUCCIÓN (Familia A/D/E/F)
- **CEE_ACTUALIZACION**: Renovación (Familia A/D/E/F)

Cada tipo define:
- Fases operativas con inputs/outputs requeridos
- 5 Puertas de Bloqueo (gates) que gobiernan avance
- Alias de usuario para resolución automática
- Normativa de referencia

### 2. Módulo Domain (core/domain/certificate_catalog.py)

**Enums:**
- `TipoCertificado`: 4 tipos
- `PuertaBloqueoCEE`: 5 puertas

**Modelos Pydantic:**
- `GateSpec`, `PhaseSpec`, `CertificateType`

**Clases:**
- `CertificateCatalog`: Interfaz de consulta (get_certificate_type, resolve_by_alias, etc.)
- `CertificateCatalogLoader`: Carga YAML desde disco
- `CertificateCatalogEvaluator`: Evalúa predicados de gates

### 3. Integración en Context Router

**Nueva función:**
```python
def resolve_certificate_type(expediente: Expediente) -> Optional[str]:
    """Resuelve tipo desde familia + disparador + cee_phase"""
```

**Flujo:**
1. `build_case_context()` llama a `resolve_certificate_type()`
2. Persiste en `expediente.tipo_certificado`
3. Expone en `CaseContextSummary.tipo_certificado`

### 4. Extensiones en Modelos

**TipoDocumento (nuevo):**
- `ARCHIVO_FUENTE_MOTOR`
- `PDF_CEE_PROYECTO`
- `ANEXO_VARIACIONES_PROYECTO`
- `JUSTIFICANTE_BAJA_REGISTRO_ANTERIOR`

**Expediente (nuevo field):**
- `tipo_certificado: Optional[str]`

## Tests Validados

### Integridad Referencial (9/9 ✅)
Verifica que catálogo YAML es válido y coherente.

### Integración (4/4 ✅)
Verifica que catálogo se integra en contexto y casos.

### E2E CEE_EXISTENTE (3/3 ✅)
Scenarios:
- ✅ Ciclo completo: Creación → Puerta 3 (visita presencial)
- ✅ Gate bloqueado sin inspección
- ✅ Gate bloqueado si visita >90 días

### Regresión (5/5 ✅)
Todos los tests existentes continúan pasando.

## Gobernanza

### 4 Puertas Principales

| Puerta | Condición | Bloquea |
|--------|-----------|----------|
| 1 | CTE DB-HE mínimos | Visado colegial |
| 2 | CFO sin desviaciones | Licencia 1ª Ocupación |
| 3 | Visita ≤90d + XML válido | Validez jurídica (venta/alquiler) |
| 4 | Expediente nuevo inscrito | Cierre de anterior |
| 5 | Etiqueta oficial | Fin de trámite |

### Normativa Mapeo

- **RD 390/2021 Art. 2.1**: CEE_EXISTENTE supuestos
- **RD 390/2021 Art. 4**: CEE_PROYECTO y CEE_OBRA_TERMINADA
- **RD 390/2021 Art. 6.5**: Visita presencial ≤90d (Puerta 3)
- **RD 390/2021 Art. 10**: Exhibición en anuncios públicos
- **RD 390/2021 Art. 11**: Vigencia 10/5 años
- **CTE DB-HE**: Límites de transmitancia y energía primaria

## Próximos Pasos

1. **Data Resolver**: Alimentar mandatory_fields desde catalog.required_fields
2. **Orchestrator Gates**: Integrar evaluador en state_machine
3. **Beta → Producción**: Validar CEE_PROYECTO, CEE_OBRA_TERMINADA
4. **Overrides Regionales**: Cargar es-ct/overrides.yaml

