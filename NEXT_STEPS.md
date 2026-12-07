# 🚀 Próximos Pasos: Hoja de Ruta

## Fase 2: Data Resolver Integration

### Objetivo
Alimentar las solicitudes de datos faltantes directamente desde el catálogo, en lugar de tener
listas hardcoded de campos obligatorios.

### Tareas

1. **Extender `data_resolver.compute_pending_field_requests()`**
   - Pasar `tipo_certificado` desde contexto
   - Cargar catálogo y obtener `required_fields` para la fase actual
   - Usar catálogo como fuente de verdad en lugar de políticas hardcoded

2. **Test**
   ```python
   def test_data_resolver_uses_catalog_required_fields():
       exp = Expediente(tipo_certificado="CEE_EXISTENTE")
       required = catalog.get_required_fields_for_phase(
           "CEE_EXISTENTE", "FU_DIAGNOSTICO_EXPLOTACION"
       )
       # Verificar que data_resolver usa estos campos
   ```

---

## Fase 3: Orchestrator Gates Integration

### Objetivo
Mostrar en la UX cuáles Puertas de Bloqueo están activas y por qué.

### Tareas

1. **En `orchestrator._sync_state_machine()`**
   - Cargar catálogo y obtener gates de tipo_certificado
   - Por cada gate, llamar `evaluator.evaluate_gate()`
   - Si gate FALLA, agregar a `exp.hallazgos_criticos` o nuevo field `blocked_by_gates`
   - Incluir razonamiento: "Bloqueado por Puerta 3: Falta acta de visita presencial"

2. **Exponer en contexto**
   - Agregar a `CaseContextSummary.blocked_by_gates` lista de Puertas
   - UX puede mostrar: "Avance bloqueado por: Visita presencial (≤90 días)"

3. **Test E2E**
   ```python
   def test_orchestrator_shows_gate_blocker_in_context():
       exp = crear_expediente_sin_visita()
       context = build_case_context(exp)
       assert "PUERTA_3" in context.blocked_by_gates
   ```

---

## Fase 4: Implementar Otros Tipos (Beta → Producción)

### CEE_PROYECTO (Fase Ex-Ante)

1. **E2E Completo**
   - Crear expediente familia B, disparador "obra_nueva", cee_phase "proyecto"
   - Verificar campos requeridos
   - Crear proyecto técnico
   - Evaluar Puerta 1 (CTE)

2. **Test**
   ```python
   def test_cee_proyecto_e2e():
       exp = crear_proyecto_nueva_planta()
       assert resolve_certificate_type(exp) == "CEE_PROYECTO"
       evaluator.evaluate_gate("PUERTA_1_CONFORMIDAD_CTE", exp)  # True
   ```

### CEE_OBRA_TERMINADA (Fase Ex-Post)

1. **E2E Completo**
   - Crear expediente familia B, disparador "obra_nueva", cee_phase "edificio_terminado"
   - Verificar CFO suscrito
   - Evaluar Puerta 2

2. **Test**
   ```python
   def test_cee_obra_terminada_e2e():
       exp = crear_obra_terminada()
       assert resolve_certificate_type(exp) == "CEE_OBRA_TERMINADA"
       evaluator.evaluate_gate("PUERTA_2_AS_BUILT_VS_PROYECTO", exp)  # True
   ```

### CEE_ACTUALIZACION (Renovación)

1. **E2E Completo**
   - Crear expediente con tipo_tramite_cee="actualizacion_renovacion"
   - Verificar código de registro previo
   - Evaluar Puerta 4

2. **Test**
   ```python
   def test_cee_actualizacion_e2e():
       exp = crear_actualizacion(codigo_registro_previo="CEE-2024-001")
       assert resolve_certificate_type(exp) == "CEE_ACTUALIZACION"
       evaluator.evaluate_gate("PUERTA_4_CANCELACION_REGISTRO_ANTERIOR", exp)  # True
   ```

---

## Fase 5: Overrides por Región

### Objetivo
Permitir variaciones regionales (tasas, plazo, campos) sin duplicar el catálogo.

### Tareas

1. **Crear `packs/certificates/es-ct/overrides.yaml`**
   ```yaml
   es-ct:
     portal_name: "ICAEN"
     plazo_revision_dias: 10
     tasa_cee_existente: 150.00  # EUR
     documentos_adicionales:
       - declaracio_responsabilidad_tecnico
   ```

2. **Extender `CertificateCatalogLoader.load_catalog(ccaa)`**
   - Si ccaa != "ES-STATE", cargar overrides desde `packs/certificates/{ccaa}/overrides.yaml`
   - Merge con catlogo estatal (overrides no eliminan, solo extienden)

3. **Test**
   ```python
   def test_load_catalog_with_es_ct_overrides():
       loader = CertificateCatalogLoader()
       catalog = loader.load_catalog(ccaa="ES-CT")
       assert catalog.regional_overrides["ES-CT"]["plazo_revision_dias"] == 10
   ```

---

## Fase 6: Documentación de Usuario

### Contenido

1. **Guía de 4 Tipos de Certificado**
   - Cuándo usar cada uno
   - Datos requeridos
   - Tiempo estimado
   - Coste

2. **Explicación de 5 Puertas**
   - Por qué existen
   - Cómo desbloquearlas
   - Normativa detrás

3. **Troubleshooting**
   - "Mi certificado está bloqueado por Puerta 3: qué hago?"
   - "Cómo actualizar mi certificado expirado?"

---

## Tabla de Implementación

| Fase | Componente | Estado | Tests | Priority |
|------|-----------|--------|-------|----------|
| 1 | Catálogo Central | ✅ COMPLETO | 21/21 | DONE |
| 2 | Data Resolver | ❌ TODO | 0/? | HIGH |
| 3 | Orchestrator Gates | ❌ TODO | 0/? | HIGH |
| 4a | CEE_PROYECTO E2E | ❌ TODO | 0/1 | MEDIUM |
| 4b | CEE_OBRA_TERMINADA E2E | ❌ TODO | 0/1 | MEDIUM |
| 4c | CEE_ACTUALIZACION E2E | ❌ TODO | 0/1 | MEDIUM |
| 5 | Overrides Regionales | ❌ TODO | 0/? | LOW |
| 6 | Documentación Usuario | ❌ TODO | - | LOW |

---

## Comandos Útel para Validación

### Ejecutar todos los tests (actual + nuevos)
```bash
source .venv/bin/activate
python -m pytest tests/test_certificate_catalog*.py tests/test_cee_existente_e2e.py -v
```

### Ejecutar solo tests del catálogo
```bash
python -m pytest tests/test_certificate_catalog.py -v
```

### Ejecutar E2E CEE_EXISTENTE
```bash
python -m pytest tests/test_cee_existente_e2e.py::test_cee_existente_full_lifecycle -xvs
```

### Ver cobertura de tests
```bash
python -m pytest --cov=core/domain --cov=core/swarm/context_router tests/
```

---

## Referencias Internas

- `core/domain/certificate_catalog.py` - Modelos y evaluador
- `packs/certificates/catalog.yaml` - Declaración de tipos
- `tests/test_certificate_catalog.py` - Integridad referencial
- `tests/test_certificate_catalog_integration.py` - Integración contexto
- `tests/test_cee_existente_e2e.py` - E2E CEE_EXISTENTE

