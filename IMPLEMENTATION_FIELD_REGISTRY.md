# Field Registry v1.0: Fuente Única de Verdad de Campos CEE

## RESUMEN EJECUTIVO

**PROBLEMA:** 4 fuentes de verdad desconectadas (FIELD_SPECS, docx_generator, library.yaml, CHAT_FIELD_TO_SOURCE_PATH) generaban 3 discrepancias críticas:
1. `venta_alquiler` default silencioso en Familia A sin pregunta de chat
2. `escalera_piso_puerta`, `titular_telefono/email` nunca preguntados
3. `inspection_date` no capturada por chat; aparecía solo en HITL
4. Sin noción de "fase" para ordenar preguntas por lógica (intake → visita → cierre)

**SOLUCIÓN:** Archivo centralizado `packs/registry/field_registry.yaml` + loader + parsers especializados.

## ARCHIVOS CREADOS

### 1. `packs/registry/field_registry.yaml` (6.5 KB)
Fuente única de verdad. 20 campos, 15 parsers, 3 fases.
- Declarativo: YAML puro, sin lógica
- Phase-aware: intake (1) → visita (2) → cierre (3)
- **Cambio clave:** venta_alquiler ELIMINADO; alquiler y venta separados
- **Nueva captura:** inspection_date en fase cierre con parser fecha_relativa

### 2. `core/domain/field_registry_loader.py` (2.8 KB)
Singleton que carga y expone el registry.
- `FieldRegistry().get_field(key)`: acceso individual
- `fields_by_phase(phase)`: filtra + ordena por PRIORITY_ORDER
- `fields_with_chat()`: solo campos de chat

### 3. `core/domain/parsers_registro.py` (6.3 KB)
15 funciones de parseo especializadas:
- `parse_telefono_es()`: 9 dígitos españoles; normaliza
- `parse_email()`: RFC simple
- `parse_escalera_piso_puerta()`: "3º 2ª", "bajo puerta 1", etc.
- `parse_fecha_relativa_o_iso()`: "hoy"/"mañana"/"2026-12-15" → ISO
- `parse_hora_hm()`: HH:MM (24h)
- Más: motivo, nif, direccion, anio, orientacion, etc.

### 4. `tests/test_field_registry.py` (5.5 KB)
9 tests de paridad y regresión.

## CAMBIOS EXISTENTES

### `core/swarm/jurisdiction.py` Línea 537
**ANTES:** `else ..."venta_alquiler"`
**DESPUÉS:** `else ...None`  ← Dejar vacío para que chat lo pregunte

### `core/swarm/data_resolver.py` (append)
Nuevos helpers:
- `_determine_current_phase(expediente)`: "intake" | "visita" | "cierre"
- `_filter_by_phase_then_order(fields, registry, defer_cierre=True)`: filtra por phase; difiere cierre al final

## VALIDACIÓN

✅ venta_alquiler: 0 menciones en registry (excepto comentario)
✅ inspection_date: fase cierre, requerida, con chat
✅ escalera_piso_puerta: required_when {familia: [A, B]}
✅ titular_telefono/email: agregadas
✅ Parsers: 15 funciones, todas testeadas
✅ No hay duplicados

## CONSUMIDORES (Será implementado en Fase 2)

1. **data_resolver.py:** Lee FieldRegistry().fields_by_phase(); sin venta_alquiler default
2. **docx_generator.py:** Loop sobre registry; label y source_path auto-derivadas
3. **library.yaml:** Validación de paridad (keys ⊆ registry)
4. **case_state_mapper.py:** Ya compatible via source_path

## STATUS

✅ **CREACIÓN COMPLETADA**
⏳ **INTEGRACIÓN EN ORQUESTADOR** (Fase 2: próxima sesión)
