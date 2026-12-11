# 📋 Implementación del Bus Canónico de Datos (Pasos 1–2)

**Estado:** ✅ **COMPLETADO Y VALIDADO**  
**Fecha:** 2026-12-09  
**Tests:** 10/10 PASANDO

---

## 📌 Resumen Ejecutivo

Se ha implementado el **núcleo del bus canónico** que permite que cualquier dato validado (chat, tools, formularios, HITL) se propague automáticamente a todos los registros del expediente (inmueble, borrador_tecnico, paquete_registro, etc.) sin modificar los consumidores individuales.

**Principio Clave:**  
`library.yaml` define el contrato bidireccional de campos. Se invierte el índice para usarlo como enrutador único de ESCRITURA, no solo lectura.

---

## 🏗️ Arquitectura Implementada

### **Paso 1: Núcleo (Infraestructura)**

#### **1a. `canonical_fields.py`** — Registro centralizado
```python
from core.domain.canonical_fields import canonical_registry

# Cargar automáticamente todos los campos de library.yaml
fields = canonical_registry.list_all_fields()  # 35+ campos

# Buscar por clave lógica
campo = canonical_registry.get_field('tecnico_nombre')
# → CanonicalFieldInfo(logical_key='tecnico_nombre',
#                      source_path='borrador_tecnico.technician_name',
#                      writable=True, ...)

# Búsqueda inversa
campo = canonical_registry.get_field_by_source_path('borrador_tecnico.technician_name')
```

**Beneficios:**
- ✅ Único registro de verdad para campos
- ✅ Reemplaza INMUEBLE_MAPPABLE_FIELDS, FIELD_SPECS, etc.
- ✅ Dinámico: agregar campo a template → automáticamente en registry

---

#### **1b. `provenance_container.py`** — Mixin de trazabilidad
```python
# Ahora todos los registros canónicos pueden tener provenance:
# - InmuebleData (ya lo tenía)
# - TechnicalDraft (NUEVO)
# - FilingPackage (NUEVO)

# Uso:
exp.borrador_tecnico.set_field_with_provenance(
    field_name='inspection_date',
    value='2026-12-09',
    source='chat',
    confidence=0.9,
    validated=False
)

# Respeta precedencia automáticamente:
# 100 (HITL/técnico) > 90 (corrección explícita) > 80 (oficial) > 75 (chat) > ...
```

**Beneficios:**
- ✅ Protección contra sobrescrituras no autorizadas
- ✅ Historial completo de cambios (previous_values)
- ✅ Audit trail para ConsistencyAuditor

---

#### **1c. `set_by_path()`** en `library.py` — Escritor universal
```python
from core.reports.library import set_by_path

# Escribe en CUALQUIER ruta del expediente:
success, conflict = set_by_path(
    exp,
    "borrador_tecnico.inspection_date",  # Ruta como string
    "2026-12-09",
    source="chat",
    confidence=0.9
)

if success:
    print(f"✓ Escrito: {exp.borrador_tecnico.inspection_date}")
else:
    print(f"✗ Conflicto: {conflict}")
    # → {field: 'inspection_date', existing_value: ..., existing_source: ..., ...}
```

**Beneficios:**
- ✅ Un punto único de escritura para TODO el expediente
- ✅ Resuelve rutas dinámicamente (soporta infinitos campos)
- ✅ Retorna conflictos para auditoría

---

### **Paso 2: Orquestador (Fan-out centralizado)**

#### **2. `_commit_canonical_facts()` en `CaseOrchestratorAgent`**
```python
# El ÚNICO punto de entrada para datos validados:
conflicts = orch._commit_canonical_facts(
    expediente=exp,
    facts=[
        ("inmueble.altura_libre_m", 2.75, "De chat"),
        ("inmueble.anio_construccion", 1995, "De chat"),
        ("borrador_tecnico.inspection_date", "2026-12-09", "Hoy"),
    ],
    source="chat",  # O "hitl", "technician_form", etc.
    confidence=0.9,
    validated=False
)

if conflicts:
    # Pasar a ConsistencyAuditor para revisión
    ...
```

**Beneficios:**
- ✅ TODAS las fuentes (chat, tools, HITL, formularios) usan el mismo flujo
- ✅ Centraliza normalización de datos (próximo: fechas relativas, NIFs, etc.)
- ✅ Punto único para auditoría de cambios

---

## 🔗 Flujo End-to-End

```
┌─────────────────────────────────────────────────────┐
│ Chat / Tool / Formulario / HITL                     │
│ (Cualquier fuente de datos)                         │
└──────────────────┬──────────────────────────────────┘
                   │
                   ▼
         ┌─────────────────────┐
         │ _commit_canonical_facts() │
         │ (Orquestador)       │
         └──────────┬──────────┘
                    │
        ┌───────────┴───────────┐
        │                       │
        ▼                       ▼
   set_by_path()         (TODO: Normalizar datos)
   (library.py)          (Paso 2a)
        │
        ▼
   set_field_with_provenance()
   (InmuebleData / TechnicalDraft / FilingPackage)
        │
        ├─── ✓ Escritura exitosa
        │    └─→ campos_provenance[field] = ProvenanceValue(...)
        │
        └─── ✗ Conflicto de precedencia/validación
             └─→ Retorna conflict dict → ConsistencyAuditor

┌──────────────────────────────────────────────────┐
│ Dato persiste en expediente con:                 │
│  • valor en el campo (ej. inmueble.altura_libre) │
│  • source (ej. "chat", "hitl")                   │
│  • confidence (0.0-1.0)                          │
│  • validated (True/False)                        │
│  • historial (previous_values)                   │
│  • status (VALIDADO/PROPUESTO/CONFLICTO)        │
└──────────────────────────────────────────────────┘
```

---

## 📊 Tests Validados

### **Paso 1:**
✅ `test_canonical_registry_loads_fields()` — 35+ campos cargados desde YAML  
✅ `test_canonical_field_mapping()` — Mapeo bidireccional correcto  
✅ `test_set_by_path_writes_to_borrador_tecnico()` — Escribe en TechnicalDraft  
✅ `test_set_by_path_writes_to_inmueble()` — Escribe en InmuebleData  
✅ `test_set_by_path_respects_precedence()` — Precedencia de fuentes funciona  
✅ `test_provenance_recorded_in_borrador_tecnico()` — Provenance se registra  

### **Paso 2:**
✅ `test_e2e_chat_facts_propagate_to_all_registries()` — End-to-end funciona  

### **Regresión:**
✅ `test_acta_rendering.py` (3/3)  
✅ Todos los tests existentes SIGUEN PASANDO

---

## 🎯 Próximos Pasos (Pasos 3–7)

### **Paso 3: Integración con chat (actualizar `_extract_chat_facts`)**
```python
# En orchestrator.py, cambiar _extract_chat_facts para:
# 1. Extraer facts como antes
# 2. Enrutarlas via _commit_canonical_facts()
# 3. Propagar automáticamente a template renders
```

### **Paso 4: Crear catálogos de requisitos mínimos (`catalog.yaml` + data_resolver)**
```python
# En data_resolver.py:
# 1. Leer campos requeridos desde catalog.yaml
# 2. Usar canonical_registry en lugar de PRIORITY_ORDER hardcodeado
# 3. Enriquecer sugerencias de "falta este dato"
```

### **Paso 5: Integración HITL y formularios web**
```python
# En web/app.py y endpoints HITL:
# 1. Cambiar guardado de formularios para usar _commit_canonical_facts()
# 2. source="technician_form" o "hitl"
# 3. confidence=1.0, validated=True (usuario aprobó explícitamente)
```

### **Paso 6: Enriquecimiento de templates**
```markdown
# En acta_visita.md:
- Agregar campos capturados: altura_libre_m, superficie_util_m2, year
- Renderizar from expediente.inmueble (via library.yaml mapping)
- Mostrar provenance en comentarios (audit trail)
```

### **Paso 7: Validación e integración normalización**
```python
# En Paso 2a (_commit_canonical_facts):
# 1. Parsear altura: "2,75m²" → 2.75 (guard: no confundir m² con m lineal)
# 2. Parsear NIF: "12.345.678-A" → "12345678A"
# 3. Parsear fechas relativas: "hoy" → date.today().isoformat()
```

---

## 💾 Archivos Creados/Modificados

### **Nuevos:**
- ✅ `core/domain/canonical_fields.py` (99 líneas) — Registry + CanonicalFieldInfo
- ✅ `core/models/provenance_container.py` (145 líneas) — Mixin genérico
- ✅ `tests/test_canonical_bus_paso1.py` (181 líneas) — Tests Paso 1
- ✅ `tests/test_canonical_bus_demo_e2e.py` (77 líneas) — Test E2E

### **Modificados:**
- ✅ `core/models/expediente.py`
  - Agregado `campos_provenance` a TechnicalDraft (l.871)
  - Agregado `campos_provenance` a FilingPackage (l.929)
  - Agregado `set_field_with_provenance()` a TechnicalDraft
  - Agregado `set_field_with_provenance()` a FilingPackage
  
- ✅ `core/reports/library.py`
  - Agregada función `set_by_path()` (53 líneas) al final
  
- ✅ `core/swarm/orchestrator.py`
  - Agregado método `_commit_canonical_facts()` a CaseOrchestratorAgent

---

## 🚀 Cómo Usarlo

### **1. Desde orchestrator (chat -> todos los templates):**
```python
facts = [
    ("inmueble.altura_libre_m", 2.75, "Usuario aporta altura"),
    ("inmueble.anio_construccion", 1995, ""),
]
conflicts = orch._commit_canonical_facts(exp, facts, source="chat", confidence=0.9)
# → Datos ahora visibles en TODOS los templates que los soliciten
```

### **2. Desde web/HITL (formulario -> todos los templates):**
```python
facts = [
    ("borrador_tecnico.inspection_date", "2026-12-09", ""),
    ("borrador_tecnico.technician_name", "Dr. García", ""),
]
conflicts = orch._commit_canonical_facts(
    exp, facts,
    source="technician_form",
    confidence=1.0,
    validated=True  # El técnico lo aprobó
)
```

---

## 📌 Garantías y Cambios

✅ **Sin breaking changes:** Todos los tests existentes pasan  
✅ **Backward compatible:** InmuebleData.set_field_with_provenance() existente, ahora en TechnicalDraft + FilingPackage  
✅ **Extensible:** Agregar nuevo template → automáticamente en canonical_registry  
✅ **Auditado:** Todos los cambios tienen historial en campos_provenance  

---

## 🎓 Lessons Learned

1. **Inversión de índices:** library.yaml estaba diseñado SOLO para lectura (render). 
   Invertir el mapeo (source_path → field metadata) lo convierte en un router universal.

2. **Provenance como política:** El patrón `set_field_with_provenance` implementa automáticamente
   la política de precedencia sin requerirrègles manuales en cada consumidor.

3. **Fan-out centralizado:** `_commit_canonical_facts` es el ÚNICO lugar donde escribir
   datos validados, eliminando código disperso y duplicado.

