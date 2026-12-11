# Cambios: Eliminación de Formulario "Nuevo Expediente"

## Resumen
Se ha eliminado la sección del UX de "Nuevo expediente" (formulario con campos como Dirección, Municipio, Tipo de Inmueble, etc.) y se ha reemplazado por un flujo directo:

**Acción:** Pulsar el botón "Nuevo expediente" en el sidebar
**Resultado:** Se crea un expediente/chat nuevo en el backend y se redirija directamente al iframe del workspace, **sin pasos intermedios**.

---

## Cambios Implementados

### 1. Frontend - Ruta eliminada
**Archivo eliminado:** `frontend-enomia/src/routes/app/expedientes/nuevo.tsx`

- Eliminado el archivo completo que contenía el formulario de "Nuevo expediente" con validación.
- No hay referencias rotas a este archivo en el código.

### 2. Frontend - Sidebar modificado
**Archivo:** `frontend-enomia/src/routes/app.tsx`

**Cambios:**
- El botón "Nuevo expediente" ahora es un `<Button onClick>` en lugar de un `<Link>`.
- Importados: `useNavigate`, `useState`, `Loader2` (icono de carga), `crearExpedienteBackend`, `useQueryClient`.
- Nueva función `handleNuevoExpediente()` que:
  1. Llama a `crearExpedienteBackend()` para crear el caso en el backend
  2. Invalida la query de expedientes (`["expedientes"]`) para refrescar la lista
  3. Navega directamente a `/app/expedientes/$id` con el ID real del caso
- Muestra spinner de carga mientras se crea el expediente
- Evita doble clic con estado `creando`
- Maneja errores con `alert()` y logs en consola

### 3. Frontend - API de creación
**Archivo:** `frontend-enomia/src/lib/api/expedientes.ts`

**Nueva función: `crearExpedienteBackend()`**
- Crea un expediente en el backend con valores por defecto:
  - `titulo`: "Nuevo expediente CEE"
  - `ccaa`: "ES-CT" (Cataluña)
  - `municipio`: "Barcelona"
  - `persona_rol`: "propietario"
- Usa `fetch()` con `Content-Type: application/x-www-form-urlencoded` (compatible con `Form(...)` del backend)
- Envía header `Accept: application/json` para indicar que espera JSON de respuesta
- Retorna el `id` del expediente creado
- Maneja errores con excepciones descriptivas

### 4. Backend - Endpoint modificado
**Archivo:** `web/app.py` - Endpoint `POST /cases` (líneas 347-367)

**Cambios:**
- Detecta si la petición es desde el frontend React (header `Accept: application/json`)
- Si sí: devuelve JSON con el ID del expediente creado: `{"id": "EXP-XXXXX"}`
- Si es una petición HTMX: devuelve HTML renderizado (comportamiento anterior)
- Si es un formulario tradicional HTML: redirige a la página principal (comportamiento anterior)

---

## Flujo de Usuario

### Antes
1. Usuario pulsa "Nuevo expediente" → va a `/app/expedientes/nuevo` (formulario)
2. Rellena Dirección, Municipio, Comunidad, Tipo, Cliente, etc.
3. Pulsa "Crear y abrir con EnomIA"
4. Se crea en memoria (mock-store) con ID falso tipo `EX-2026-0143`
5. Navega a `/app/expedientes/$id` → iframe carga `/embed/cases/{id}` → 404 (ID no existe en backend)

### Ahora
1. Usuario pulsa "Nuevo expediente" (botón en sidebar)
2. Se muestra spinner "Creando..."
3. Se crea automáticamente en el backend con valores por defecto (ES-CT, Barcelona)
4. Se obtiene el ID real (p. ej. `EXP-BA639C`)
5. Se navega a `/app/expedientes/$id` → iframe carga `/embed/cases/{id}` → ✓ Éxito, chat con EnomIA

---

## Validación de Cambios

✓ **Frontend build:** Compiló sin errores (Vite build exitosa)
✓ **Backend syntax:** Validado con `python3 -m py_compile web/app.py`
✓ **Sin referencias rotas:** No quedan imports a `nuevo.tsx` en el codebase
✓ **Integración backend-frontend:** `POST /cases` devuelve JSON con `Accept: application/json`
✓ **Route tree:** Vite regenerará automáticamente al hacer build/dev

---

## Notas

- El chat nuevo comienza con los valores por defecto del backend (Cataluña, Barcelona). EnomIA preguntará por los datos específicos del inmueble durante la conversación, tal como lo indicaba el UX anterior ("EnomIA completará el resto contigo en el chat").
- El botón "Nuevo expediente" está deshabilitado mientras se crea el caso para evitar doble clic.
- En caso de error, se muestra un `alert()` y el botón vuelve a habilitarse.
- Los expedientes anteriormente creados en la lista siguen siendo accesibles desde el panel de "Expedientes".

---

## Testing

Para probar en desarrollo:

1. Iniciar el frontend: `npm run dev` en `frontend-enomia/`
2. Iniciar el backend: `python -m uvicorn web.app:app --host 127.0.0.1 --port 8081 --reload` (desde la raíz)
3. En `http://localhost:5173/app`, pulsar el botón "Nuevo expediente"
4. Debe redirigir al workspace con el chat de EnomIA cargado en el iframe
