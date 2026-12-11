# Resumen de Fusión: Frontend EnomIA + Backend Rediseño Visual

## Estado: ✅ Implementación Completa (Fase 1 & 2)

Se ha fusionado exitosamente el **frontend nuevo (Lovable/React)** con el **backend existente (FastAPI)**, manteniendo el diseño visual de EnomIA en ambos lados.

---

## Qué se hizo

### **Backend FastAPI** (`web/`)

#### 1. Ruta Embed para iframe
- **`GET /embed/cases/{case_id}`** (línea 176 en `web/app.py`)
  - Renderiza el workspace sin landing (3 columnas: explorador + chat + detalles)
  - Pensada para incrustar en un `<iframe>` desde el frontend React
  - Mismo contexto que la ruta `/`, pero con flag `is_embed=True`

#### 2. Re-estilizado EnomIA
- **`web/templates/base.html`**
  - Título actualizado: "EnomIA — Certificados energéticos con IA"
  - Fuentes: Google Fonts (Inter 400/500/600/700, Inter Tight 500/600/700)
  - Body: tokens CSS `--background`, `--foreground` (variables de color)

- **`web/static/app.css`** (355 líneas)
  - **Tokens oklch** de EnomIA (color en sintaxis perceptual):
    - `--primary: oklch(0.48 0.11 158)` ← Verde EnomIA
    - `--ink: oklch(0.19 0.012 260)` ← Negro/Azul oscuro
    - `--energy-a..g` ← Escala de eficiencia energética (A a G)
  - Tipografía: `--font-sans: "Inter"`, `--font-display: "Inter Tight"`
  - Radios: `--radius: 0.375rem`
  - Reemplazados todos los colores Tailwind hardcoded (slate, emerald) por variables

- **`web/templates/index.html`** (header)
  - Logo SVG EnomIA embebido (rectángulo + barras de energía A, D, G)
  - Cabecera con fondo `bg-ink` (negro), texto `text-ink-foreground`
  - Botones refactorizados con variables de color (`:hover`, `:focus`)
  - **Mantenida funcionalidad split-view** (chat + lista + detalles)

---

### **Frontend React** (`frontend-enomia/`)

#### 1. Capas de API
- **`src/lib/api/http.ts`** (nuevo)
  - Cliente HTTP same-origin con `credentials: "include"`
  - Funciones: `apiGet<T>()`, `apiPost<T>()`
  - Variable `VITE_API_URL` para prod (en dev, vacía → proxy de Vite)

- **`src/lib/api/expedientes.ts`** (nuevo)
  - **Adaptador** `mapBackendToFrontend()`: convierte modelo del backend → `Expediente` del frontend
  - `fetchExpedientes()`: `GET /api/cases` → lista real
  - `fetchExpediente(id)`: `GET /api/cases/{id}` → detalle real
  - Respeta contrato de tipos (`types.ts`): fase, estado, calificación, etc.

#### 2. Rutas Reescritas
- **`src/routes/app/index.tsx`** (209 líneas)
  - **Antes**: `useExpedientes()` del mock
  - **Ahora**: `useSuspenseQuery()` con React Query → `fetchExpedientes()`
  - Listado con datos **reales del backend**
  - KPIs, filtros, búsqueda, vistas lista/tablero: **diseño intacto**
  - Responsable: ahora `e.cliente` (del backend) en lugar de `usuario(id).nombre`

- **`src/routes/app/expedientes/$id/index.tsx`** (53 líneas, **NUEVO**)
  - **Antes**: workspace mock (3 columnas React)
  - **Ahora**: header EnomIA + `<iframe src="/embed/cases/{id}">` → workspace antiguo
  - Botón "Volver" → `/app`
  - **Sin CORS** (mismo dominio en prod) → iframe acepta cookies de sesión automáticamente

#### 3. Configuración
- **`vite.config.ts`** (actualizado)
  - **Dev proxy** (Vite server):
    - `/api` → `http://localhost:8081` (backend FastAPI)
    - `/auth` → `http://localhost:8081`
    - `/embed` → `http://localhost:8081`
  - Variable `process.env.BACKEND_URL` configurable

- **`.env.example`** (nuevo)
  - `VITE_API_URL=` (vacía en dev; proxy de Vite)
  - `BACKEND_URL=http://localhost:8081` (para vite proxy)

---

## Arquitectura Resultante

### Mismo Dominio (Recomendado)
```
Dominio único (ej. enomia.ejemplo.com)
│
├─ / (landing) → TanStack Start/React
├─ /app → Listado de expedientes (datos reales)
├─ /app/expedientes/$id → Iframe del workspace antiguo
│  └─ /embed/cases/{id} → FastAPI renderiza workspace (3 columnas)
│
├─ /api/* → Proxy interno → FastAPI
├─ /auth/* → Proxy interno → FastAPI
└─ /embed/* → Proxy interno → FastAPI

Cookies: same-site, session persiste en iframe automáticamente
```

### Desarrollo Local
```
Terminal 1: Backend FastAPI (puerto 8081)
  cd /Users/I764690/Code_personal/Cert_Energetico_IA
  source .venv/bin/activate
  ./start.sh  # uvicorn web.app:app --host 127.0.0.1 --port 8081

Terminal 2: Frontend React (puerto 5173)
  cd frontend-enomia
  bun install
  bun run dev  # Vite dev server con proxy a backend
```

Navegar a `http://localhost:5173/app` → listado real, seleccionar expediente → iframe del workspace

---

## Lo que Falta (Fase 3: Auth)

- [ ] `src/routes/login.tsx`: Reescribir para usar `POST /auth/login` real (hoy es demo sin auth)
- [ ] `src/routes/forgot-password.tsx`: Pantalla "olvidé mi contraseña" + `POST /auth/forgot-password`
- [ ] Guard de sesión en `/app`: `beforeLoad()` → `GET /current-user` (si no autenticado, redirige a login)
- [ ] "Nuevo expediente" conectado a `POST /cases` (opcional en v1)

---

## Testing Local

1. **Verificar backend en http://localhost:8081**:
   ```bash
   curl http://localhost:8081/api/cases
   ```

2. **Verificar proxy en frontend**:
   - Abrir DevTools (Network)
   - Ir a `http://localhost:5173/app`
   - Debe cargar `/api/cases` a través del proxy sin CORS errors

3. **Verificar iframe**:
   - Seleccionar un expediente
   - Debe cargar `/embed/cases/{id}` → workspace con 3 columnas
   - Chat, selección de expedientes, pestañas: todo funcional

---

## Consideraciones Importantes

### Cookies & Sesiones
- **En dev**: proxy de Vite (`changeOrigin: true`) mantiene origen, cookies viajan automáticamente
- **En prod (mismo dominio)**: cookies `SameSite=Lax` (default), funciona natively
- **En prod (dominios separados)**: necesitaría `SameSite=None; Secure` + CORS `allow_credentials` ⚠️

### Modelo de Datos
- Backend `Expediente` ≠ Frontend `Expediente`
- Adaptador (`mapBackendToFrontend`) traduce mapeos
- Si backend añade campos nuevos: actualizar adaptador

### Responsividad
- `/app`: 100% React, responsive
- `/app/expedientes/$id`: iframe (inherita responsive del backend)
- En mobile, iframe full-screen: OK

---

## Próximos Pasos

1. **Fase 3 (Auth)**: Login/registro/forgot-password reales, guard de sesión
2. **Deploy**: Nitro preset `vercel` para Vercel, variables de entorno en Cloud Run
3. **Migración gradual**: reescribir components React (chat, pestañas) para sacar del iframe (Vía B futura)
4. **Tests E2E**: Cypress/Playwright para flujo completo (login → listado → detalle → chat)

