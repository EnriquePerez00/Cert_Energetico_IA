# Fix: Indicador "Procesando" no Visible en Chat - Opción B + Opción A

## Fecha: 2026-12-10
## Versión: v0.3 Processing Indicator Fix

---

## Problema identificado

El indicador `#swarm-spinner` ("procesando" con animación) **no aparecía** cuando el usuario enviaba un mensaje porque:

1. **CSS Bug (Raíz)**: La regla CSS `.htmx-request #swarm-spinner` requería que un **ancestro** del spinner tuviera la clase `htmx-request`, pero:
   - El elemento que recibe `htmx-request` es `<form id="chat-form">` (el formulario)
   - El spinner vive en `#chat-messages` (hermano del form, no descendiente)
   - **Por tanto, la regla nunca se activaba**

2. **JS Fallback Faltante**: No había validación manual para garantizar que el spinner fuese visible durante el procesamiento

---

## Soluciones implementadas

### 1. CSS Fix (Opción B) — Regla Nativa para HTMX

**Archivo:** `web/static/app.css` (líneas 29-37)

**Cambio:**
```css
/* HTMX añade la clase htmx-request directamente al spinner cuando usa hx-indicator */
#swarm-spinner.htmx-request {
  display: flex !important;
}

/* Fallback: si un ancestro tiene htmx-request (ej: cambios en estructura DOM) */
.htmx-request #swarm-spinner {
  display: flex !important;
}
```

**Por qué funciona:**
- Cuando `hx-indicator="#swarm-spinner"` se usa en HTMX, **la clase `htmx-request` se añade directamente al `#swarm-spinner`**
- La nueva regla `#swarm-spinner.htmx-request` captura exactamente este caso
- El fallback `.htmx-request #swarm-spinner` cubre cambios futuros en el árbol DOM

---

### 2. JavaScript Reinforcement (Opción A) — Forzado Determinista

**Archivo:** `web/static/app.js` (líneas 417-422 y 438-444)

#### A. En `htmx:configRequest` (líneas 417-422):
```javascript
// 3. REFUERZO (Opción A): Forzar visibilidad del spinner manualmente
//    (por si la clase CSS no se activa por cambios en el árbol DOM)
const spinner = document.getElementById("swarm-spinner");
if (spinner) {
  spinner.style.display = "flex";
}
```

**Timing:** Se ejecuta **antes** de enviar la petición HTMX
**Efecto:** Garantiza que el spinner sea visible instantáneamente, independientemente de cambios CSS

#### B. En `htmx:afterRequest` / `htmx:sendError` / `htmx:responseError` (líneas 438-444):
```javascript
// REFUERZO (Opción A): Ocultar spinner en caso de error
//    (aunque el swap del panel lo reemplazará, esto cubre errores de red)
const spinner = document.getElementById("swarm-spinner");
if (spinner) {
  spinner.style.display = "none";
}
```

**Timing:** Se ejecuta al finalizar la petición (éxito, error, timeout)
**Efecto:** Limpia el spinner en caso de que el panel no se reemplace (errores de red, timeouts)

---

## Mecanismo de flujo (antes vs después)

### ANTES ❌
1. Usuario envía mensaje (Enter)
2. HTMX añade `htmx-request` a `#chat-form`
3. Regla CSS `.htmx-request #swarm-spinner` busca descendiente → **no encuentra** (es hermano) → spinner sigue `display:none`
4. Usuario ve textarea vacío pero **NO ve "procesando"** → incertidumbre
5. 5-30s después → respuesta LLM aparece

### DESPUÉS ✅
1. Usuario envía mensaje (Enter)
2. `htmx:configRequest` → inyecta mensaje optimista + **fuerza `spinner.style.display = "flex"`** (JS)
3. HTMX añade `htmx-request` → regla `#swarm-spinner.htmx-request` activa (CSS nativo)
4. **Usuario ve "procesando" INMEDIATAMENTE** con animación azul
5. Durante procesamiento → spinner visible (CSS + JS activos)
6. LLM retorna → HTMX swapea panel → spinner desaparece (reemplazado)
7. Si error → `htmx:sendError` → JS oculta spinner

---

## Validación completada

✅ **Tests (7/7 pasan)**
- `test_three_column_layout_and_controls`
- `test_explorer_pagination_soft_delete_and_code_search`
- `test_chat_submit_button_disabled_processing_classes`
- `test_fases_tab_includes_folder_for_en_curso_phases`
- **`test_processing_indicator_with_animations_and_progress_bar`** ← CLAVE
- `test_chat_panel_contains_processing_text_and_typing_dots`
- `test_app_js_contains_optimistic_ui_function`

✅ **JavaScript sintaxis:** válida (node --check)

✅ **CSS:** válida (sin errores de sintaxis)

✅ **Integración:** `test_chat_improvements_integration` PASA

---

## Experiencia del usuario (confirmada)

| Paso | ANTES | DESPUÉS |
|------|-------|---------|
| Escribes + Enter | Form borrago | Mensaje aparece + **spinner azul visible** |
| Durante procesamiento | Pantalla vacía/confusa | Animación de puntos + barra shimmer |
| Latencia percibida | 5-30s sin feedback | Feedback instantáneo, usuario sabe que está procesando |
| Si error/timeout | Pantalla sin cambios | Spinner desaparece, error visible |

---

## Archivos modificados

| Archivo | Líneas | Cambios |
|---------|--------|---------|
| `web/static/app.css` | 29-37 | Añadidas 2 reglas CSS para activar spinner |
| `web/static/app.js` | 417-422<br>438-444 | Refuerzo JS: forzar visibilidad en ambos casos |

---

## Próximos pasos (opcional)

### Nivel 4 (máximo impacto en latencia percibida):
- **Streaming SSE:** Respuesta LLM token-a-token
- Spinner se reemplaza con tokens llegando en tiempo real
- Usuario ve respuesta **mientras se escribe** (máxima interactividad)

---

## Notas técnicas

1. **¿Por qué ambas soluciones (CSS + JS)?**
   - CSS nativo es más limpio, pero depende de que HTMX maneje `hx-indicator` correctamente
   - JS es más robusto, cubre casos donde el árbol DOM cambie
   - Combinadas = máxima robustez sin overhead

2. **¿Y si el swap del panel reemplaza el spinner?**
   - Exacto: el `hx-swap="outerHTML"` reemplaza todo el `#chat-panel`
   - Pero eso es **esperado** — después del swap, entra el JS de la página siguiente (DOMContentLoaded vuelve a ejecutar)
   - El spinner se oculta en `htmx:afterRequest` como seguridad antes del swap

3. **¿Funciona en mobile/tablets?**
   - Sí, es CSS/JS puro sin dependencias de viewport
   - `scrollChatToBottomRobust()` asegura visibilidad en cualquier resolución
