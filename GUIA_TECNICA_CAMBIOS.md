# Guía Técnica: Eliminación del Formulario "Nuevo Expediente"

## 📌 Punto de Entrada: El Botón en el Sidebar

**Archivo:** `frontend-enomia/src/routes/app.tsx` (líneas 44-58)

```tsx
<Button 
  onClick={handleNuevoExpediente}  // ← Click dispara la acción
  disabled={creando}                // ← Deshabilitado mientras se crea
  className="w-full justify-start"
>
  {creando ? (
    <>
      <Loader2 className="size-4 animate-spin mr-2" /> Creando...
    </>
  ) : (
    <>
      <Plus className="size-4" /> Nuevo expediente
    </>
  )}
</Button>
```

---

## 🔄 La Función de Manejo: `handleNuevoExpediente()`

**Ubicación:** `frontend-enomia/src/routes/app.tsx` (líneas 23-37)

### Lógica paso a paso:

```tsx
const handleNuevoExpediente = async () => {
  // 1️⃣ Evitar doble clic
  if (creando) return;
  setCreando(true);
  
  try {
    // 2️⃣ Crear el expediente en el backend
    const id = await crearExpedienteBackend();
    
    // 3️⃣ Invalidar la query para refrescar la lista de expedientes
    // (si el usuario vuelve al panel de expedientes, verá el nuevo)
    await queryClient.invalidateQueries({ queryKey: ["expedientes"] });
    
    // 4️⃣ Navegar al workspace con el ID real
    await navigate({ to: "/app/expedientes/$id", params: { id } });
  } catch (error) {
    // 5️⃣ Manejo de errores
    console.error("Error al crear expediente:", error);
    alert("Error al crear el expediente. Por favor, intenta de nuevo.");
    setCreando(false); // Volver a habilitar el botón
  }
};
```

**Dependencias:**
- `useNavigate`: de `@tanstack/react-router` para navegación
- `useState`: para mantener estado `creando`
- `useQueryClient`: de `@tanstack/react-query` para invalidar queries
- `crearExpedienteBackend`: función que llama al backend

---

## 📡 Función API: `crearExpedienteBackend()`

**Ubicación:** `frontend-enomia/src/lib/api/expedientes.ts` (líneas 166-196)

### Qué hace:

```tsx
export async function crearExpedienteBackend(): Promise<string> {
  const apiUrl = import.meta.env.VITE_API_URL || "";  // URL del backend (p. ej. http://localhost:8081)
  const url = apiUrl ? `${apiUrl}/cases` : "/cases";  // Ruta del endpoint
  
  // 1️⃣ Preparar datos en formato form-urlencoded
  //    (porque el backend espera Form(...) en FastAPI)
  const formData = new URLSearchParams();
  formData.append("titulo", "Nuevo expediente CEE");
  formData.append("ccaa", "ES-CT");        // Cataluña por defecto
  formData.append("municipio", "Barcelona");
  formData.append("persona_rol", "propietario");
  
  // 2️⃣ Hacer petición POST
  const response = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",  // ← Formato del body
      "Accept": "application/json",                         // ← Espera JSON de respuesta
    },
    credentials: "include",  // ← Enviar cookies (sesión)
    body: formData.toString(),
  });
  
  // 3️⃣ Validar respuesta
  if (!response.ok) {
    const error = await response.text();
    throw new Error(`Error creating case: ${response.status} - ${error}`);
  }
  
  // 4️⃣ Parsear JSON y extraer ID
  const data = await response.json() as { id: string };
  return data.id;  // ← Devuelve p. ej. "EXP-BA639C"
}
```

**Flujo de petición HTTP:**

```
Frontend (React)                        Backend (FastAPI)
    |
    |--- POST /cases --->
    |   Content-Type: application/x-www-form-urlencoded
    |   Accept: application/json
    |   Body: titulo=Nuevo expediente CEE&ccaa=ES-CT&...
    |
    |<--- 200 OK ---
    |    Content-Type: application/json
    |    {"id": "EXP-BA639C"}
    |
```

---

## ⚙️ Backend: Endpoint `POST /cases`

**Ubicación:** `web/app.py` (líneas 347-367)

### Lógica de respuesta:

```python
@app.post("/cases")
async def create_case_endpoint(
    request: Request,
    titulo: str = Form("Nuevo expediente CEE"),
    ccaa: str = Form("ES-CT"),
    municipio: str = Form("Barcelona"),
    persona_rol: str = Form("propietario"),
):
    # 1️⃣ Crear el expediente
    exp = orchestrator.create_case(
        titulo=titulo.strip() or "Nuevo expediente CEE",
        ccaa=ccaa.strip() or "ES-CT",
        municipio=municipio.strip() or "Barcelona",
        persona_rol=persona_rol,
    )
    
    # 2️⃣ Tres posibles respuestas según el tipo de petición:
    
    # Si es HTMX (petición asíncrona old-school con actualización de DOM)
    if request.headers.get("HX-Request"):
        return _render_workspace_oob(request, exp, active_tab="fases", trigger_event="created")
    
    # Si espera JSON (nuevo: desde frontend React con fetch)
    if request.headers.get("Accept") == "application/json":
        return {"id": exp.id}  # ← 👈 Esta rama se ejecuta desde el frontend React
    
    # Si es un formulario HTML tradicional (redirige)
    return RedirectResponse(url=f"/?case_id={exp.id}", status_code=303)
```

**Clave:** El backend detecta `Accept: application/json` y devuelve JSON en lugar de redirigir o renderizar HTML.

---

## 🗺️ Navegación Final

**Ruta destino:** `/app/expedientes/$id`

**Componente:** `frontend-enomia/src/routes/app/expedientes/$id/index.tsx`

```tsx
const apiUrl = import.meta.env.VITE_API_URL || "";
const embedUrl = `${apiUrl}/embed/cases/${id}`;

return (
  <iframe
    src={embedUrl}  // ← Carga p. ej. http://localhost:8081/embed/cases/EXP-BA639C
    title={`Workspace del expediente ${id}`}
    className="h-full w-full border-none"
  />
);
```

**El iframe carga:**
- Ruta backend: `/embed/cases/{id}` (FastAPI)
- Esta ruta renderiza el workspace antiguo (HTML + CSS + JS)
- Contiene el chat con EnomIA integrado

---

## 📊 Diagrama de Flujo de Datos

```
┌─────────────────────────────────────────────────────────────┐
│ Usuario pulsa botón "Nuevo expediente"                      │
└─────────────┬───────────────────────────────────────────────┘
              │
              ▼
┌──────────────────────────────────────────────────────────────┐
│ handleNuevoExpediente()                                      │
│ - setCreando(true)                                           │
│ - Llama crearExpedienteBackend()                             │
└─────────────┬────────────────────────────────────────────────┘
              │
              ▼
┌──────────────────────────────────────────────────────────────┐
│ crearExpedienteBackend()                                     │
│ - POST /cases con URLSearchParams                            │
│ - Headers: Accept: application/json                          │
└─────────────┬────────────────────────────────────────────────┘
              │
              ▼ [FRONTEND → BACKEND]
┌──────────────────────────────────────────────────────────────┐
│ POST /cases (Backend FastAPI)                                │
│ - orchestrator.create_case(...) crea en BD                   │
│ - Detecta Accept: application/json                           │
│ - Responde: {"id": "EXP-BA639C"}                             │
└─────────────┬────────────────────────────────────────────────┘
              │
              ▼ [RESPUESTA JSON]
┌──────────────────────────────────────────────────────────────┐
│ crearExpedienteBackend() retorna "EXP-BA639C"               │
│ - Parsing JSON completo                                      │
└─────────────┬────────────────────────────────────────────────┘
              │
              ▼
┌──────────────────────────────────────────────────────────────┐
│ handleNuevoExpediente() continúa                             │
│ - queryClient.invalidateQueries({["expedientes"]})            │
│ - navigate({to: "/app/expedientes/$id", params: {id}})      │
└─────────────┬────────────────────────────────────────────────┘
              │
              ▼
┌──────────────────────────────────────────────────────────────┐
│ Componente /app/expedientes/$id/index.tsx                    │
│ - Renderiza el iframe                                        │
│ - src={embedUrl} = "http://localhost:8081/embed/cases/..."  │
└─────────────┬────────────────────────────────────────────────┘
              │
              ▼ [IFRAME CARGA]
┌──────────────────────────────────────────────────────────────┐
│ GET /embed/cases/{id} (Backend FastAPI)                      │
│ - store.get(id) ✓ Encuentra el expediente                    │
│ - Renderiza workspace HTML + chat                            │
└─────────────┬────────────────────────────────────────────────┘
              │
              ▼
┌──────────────────────────────────────────────────────────────┐
│ ✨ CHAT CON ENOMIA CARGADO EN EL IFRAME                      │
│ - Usuario ve el workspace                                    │
│ - EnomIA pregunta por datos del inmueble                     │
│ - Flujo conversacional continúa                              │
└──────────────────────────────────────────────────────────────┘
```

---

## 🧪 Verificación de Comportamiento

### Escenario 1: Éxito ✅
- Usuario ve spinner "Creando..."
- Backend crea el caso en BD
- Se obtiene el ID real
- Se navega al workspace
- Chat con EnomIA cargado

### Escenario 2: Error en el backend ❌
- Usuario ve spinner "Creando..."
- Backend falla (p. ej. error de BD)
- `crearExpedienteBackend()` lanza excepción
- Se captura en `catch` de `handleNuevoExpediente()`
- Se muestra `alert()` al usuario
- Botón vuelve a habilitarse

### Escenario 3: Doble clic 🔁
- Usuario pulsa rápido dos veces
- Primera pulsada: `creando` = true, botón deshabilitado
- Segunda pulsada: `if (creando) return;` evita la acción
- Solo se crea UNA expediente

---

## 🔧 Configuración Requerida

### Variables de entorno (frontend)

**Archivo:** `.env` (en `frontend-enomia/`)

```
VITE_API_URL=http://localhost:8081
```

Si está vacío, el frontend asume que el backend está en el mismo host (proxy de Vite).

### Backend debe estar corriendo

```bash
python -m uvicorn web.app:app --host 127.0.0.1 --port 8081 --reload
```

---

## 📝 Resumen de Dependencias Importadas

### En `app.tsx`:
```tsx
import { useNavigate }           from "@tanstack/react-router";
import { useState }              from "react";
import { Loader2 }              from "lucide-react";
import { useQueryClient }       from "@tanstack/react-query";
import { crearExpedienteBackend } from "@/lib/api/expedientes";
```

### En `expedientes.ts`:
Ninguna importación especial, solo `fetch()` nativo del navegador.

### En `app.py` (backend):
```python
from fastapi import Form
from starlette.requests import Request
# El resto de imports ya estaban
```

