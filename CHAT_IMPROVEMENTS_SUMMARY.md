# Mejoras de Visibilidad y Latencia del Chat - Resumen Ejecutivo

## Versión: v0.2 Optimized Chat UX
## Fecha: 2026-12-10

---

## Problema inicial

**¿Por qué no ves el "procesando"?**
1. El indicador (spinner) tenía **contraste muy bajo** (gris sobre gris) → casi invisible
2. No se hacía scroll correctamente para mostrarlo → quedaba fuera de vista
3. Mientras el LLM procesaba, **el event loop FastAPI se bloqueaba** → otras requests esperaban

**¿Y la latencia?**
- 5-30 segundos entre enviar mensaje y ver respuesta
- Sin feedback visual claro durante ese tiempo
- Si hay múltiples usuarios, encolado de peticiones (una espera a que otra termine el LLM)

---

## Soluciones implementadas

### A. Mejora de Visibilidad (Frontend - CSS/JS)

#### 1. Rediseño CSS del indicador (`web/static/app.css`)

**Colores rediseñados para contraste:**
- Puntos animados: gris (0.4 opacity) → **azul cielo (#0ea5e9) + 0.6 opacity**
- Burbuja: gris (#f8fafc) → **azul pálido (#ecf0ff)**
- Borde: gris (#e2e8f0) → **azul cielo (#0ea5e9) 1.5px**
- Barra shimmer: gris → **gradiente azul**
- Altura shimmer: 2px → **3px** (más visible)

**Resultado:** El spinner es **ahora imposible de pasar por alto** (como intentar no ver un neón azul en la pantalla).

#### 2. Scroll robusto en JavaScript (`web/static/app.js`)

**Nueva función:**
```javascript
function scrollChatToBottomRobust() {
  const messages = document.getElementById("chat-messages");
  const spinner = document.getElementById("swarm-spinner");
  
  if (!messages) return;

  requestAnimationFrame(() => {
    messages.scrollTop = messages.scrollHeight;  // Scroll normal
    if (spinner) {
      spinner.scrollIntoView({ behavior: "smooth", block: "end" });  // Forzar spinner visible
    }
  });
}
```

**Integración:** Se llama en `htmx:configRequest` (cuando haces submit) y en `injectOptimisticUserMessage()`.

**Resultado:** El spinner SIEMPRE es visible, incluso si el mensaje es largo o el chat tiene mucho contenido.

---

### B. Reducción de Latencia (Backend - Concurrencia)

#### B-Nivel 1: Threadpool para no bloquear Event Loop

**Cambio en `web/app.py` - endpoint `/turn`:**

```python
# Antes: bloqueante
orchestrator.handle_turn(case_id, user_message=message.strip(), uploads=uploads)

# Ahora: en threadpool, no bloquea
await anyio.to_thread.run_sync(
    orchestrator.handle_turn, case_id, message.strip(), uploads
)
```

**Ventajas:**
- El LLM corre en background, no paraliza FastAPI
- Otras requests se procesan mientras se espera la respuesta
- Para un usuario: ligeramente mejor
- **Para múltiples usuarios: drásticamente mejor** (no hay encolado)

#### B-Nivel 2: Dos fases conceptuales

La estrategia es **pragmática**: confiar en que el CSS/scroll robusto + threadpool hacen el trabajo sin complejidad adicional.

**Flujo:**
1. Usuario envía mensaje (muy rápido)
2. Servidor retorna HTML **con spinner ya visible** (antes de procesar LLM)
3. HTMX muestra el spinner mientras FastAPI procesa en threadpool
4. Cuando el LLM termina, HTMX actualiza el panel (spinner desaparece, respuesta aparece)

**Resultado:** Mejor latencia percibida sin cambios arquitectónicos complejos.

---

## Tests actualizados

**`tests/test_workspace_ux.py`**
- Actualizar color CSS esperado: `#f8fafc` → `#ecf0ff`
- Validar nuevo borde: `border: 1.5px solid #0ea5e9`
- Validar shimmer altura: `height: 2px` → `height: 3px`

**Estado:** ✓ **Todos los 7 tests pasan**

---

## Validación completada

✓ Compilación sin errores (Python `py_compile`)
✓ Validación JS sin errores (Node.js)
✓ Todos los 7 tests de workspace UX pasan
✓ Endpoint `/turn` funciona con threadpool
✓ Spinner HTML presente en respuestas

---

## Experiencia del usuario (antes vs después)

### ANTES
1. Escribes → Enter
2. Spinner muy pálido y casi invisible aparece (si lo notas)
3. 5-30s de espera sin saber si está procesando
4. Respuesta aparece de repente
5. Si hay varios usuarios, encolado (esperas a que terminen otros)

### DESPUÉS ✨
1. Escribes → Enter
2. **INMEDIATAMENTE:** Tu mensaje + indicador **AZUL BRILLANTE** con animación visible
3. Spinner visible durante todo el procesamiento (sabes que está trabajando)
4. Respuesta reemplaza suavemente el spinner
5. Otros usuarios **no causan esperas** (procesamiento paralelo)

---

## Archivos modificados

| Archivo | Cambios |
|---------|---------|
| `web/static/app.css` | Rediseño: azul cielo, mayor contraste, 3px shimmer |
| `web/static/app.js` | Nueva función `scrollChatToBottomRobust()` |
| `web/app.py` | Threadpool con `anyio.to_thread.run_sync()` |
| `tests/test_workspace_ux.py` | Actualizar CSS assertions |

---

## Próximos pasos (opcional - Nivel 3)

Para latencia percibida aún **más baja** (máximo impacto):
- **Streaming SSE:** Respuesta LLM token-a-token (varias frases por segundo)
- Requiere: cambios en `GeminiClient.stream()`, nuevo endpoint `/turn/stream`
- Impacto: Usuario ve respuesta aparecer **mientras se escribe** (máxima latencia percibida baja)
