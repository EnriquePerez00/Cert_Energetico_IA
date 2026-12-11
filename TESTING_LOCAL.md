# Testing Local — Fusión EnomIA

## Setup Verificado ✅

- Backend FastAPI: **Carga correctamente** con todas las rutas
- Rutas API: `/api/cases`, `/api/cases/{id}`, `/current-user` disponibles
- Datos de Prueba: **3 expedientes** creados en SQLite
- Frontend TypeScript: **Configurado** con adaptador de API
- Vite Proxy: **Configurado** para desarrollo (`/api` → `http://localhost:8081`)

---

## Inicio Rápido

### Opción A: Script Automatizado (Recomendado)

```bash
cd /Users/I764690/Code_personal/Cert_Energetico_IA
./dev-start.sh
```

Esto inicia:
1. Backend en `http://localhost:8081`
2. Frontend en `http://localhost:5173`

Luego navega a: **`http://localhost:5173/app`**

### Opción B: Terminales Separadas

**Terminal 1 — Backend:**
```bash
cd /Users/I764690/Code_personal/Cert_Energetico_IA
source .venv/bin/activate
uvicorn web.app:app --host 127.0.0.1 --port 8081 --reload
```

**Terminal 2 — Frontend:**
```bash
cd /Users/I764690/Code_personal/Cert_Energetico_IA/frontend-enomia
npm run dev
# O si tienes Bun:
bun run dev
```

---

## Verificaciones Manuales

### 1. Backend API

```bash
# Ver todos los expedientes
curl http://localhost:8081/api/cases

# Ver expediente específico
curl http://localhost:8081/api/cases/EXP-2024-001

# Ver perfil de usuario
curl http://localhost:8081/current-user

# Ver workspace embebido (HTML)
curl http://localhost:8081/embed/cases/EXP-2024-001 | head -50
```

Esperado:
- `/api/cases`: JSON array con 3 expedientes
- `/api/cases/EXP-2024-001`: JSON object del expediente
- `/current-user`: JSON con `{id, nombre, role}`
- `/embed/cases/EXP-2024-001`: HTML con workspace (3 columnas, chat, etc.)

### 2. Frontend — DevTools

1. Abre `http://localhost:5173/app` en navegador
2. Abre DevTools (F12) → Network
3. Deberías ver:
   - `GET /api/cases` → 200 OK, responde con JSON de expedientes
   - Sin CORS errors (proxy de Vite maneja esto)
4. Verifica que el listado carga datos reales:
   - Debe mostrar "EXP-2024-001", "EXP-2024-002", "EXP-2024-003"
   - Estados, tipologías, cliente (persona_rol)

### 3. Iframe del Workspace

1. En `http://localhost:5173/app`, haz click en un expediente (ej. EXP-2024-001)
2. Debe navegar a `/app/expedientes/EXP-2024-001`
3. Deberías ver:
   - **Header EnomIA** con botón "Volver", expediente ID, breadcrumb
   - **Iframe** embebido con workspace antiguo (3 columnas: explorador, chat, detalles)
4. Verifica:
   - El iframe está visible y completo
   - `src` del iframe es `/embed/cases/EXP-2024-001`
   - Puedes interactuar con el workspace (chat, pestañas, etc.)

### 4. Estilos EnomIA

1. Verifica que el backend tiene estilos EnomIA:
   - Tipografía **Inter** (body) y **Inter Tight** (display)
   - Colores **oklch** (verde principal, escalas A–G)
   - Logo EnomIA en la cabecera
2. Frontend también debe respetar estilos (Tailwind + tokens CSS)

---

## Expected Results

✅ **Flujo Completo:**
```
1. http://localhost:5173/app
   ↓ Carga listado con 3 expedientes reales
   ↓ Muestra KPIs, filtros, búsqueda
   ↓ Diseño intacto (vistas lista/tablero)

2. Click en expediente
   ↓ Navega a /app/expedientes/{id}
   ↓ Header EnomIA + iframe del workspace
   ↓ Workspace funcional (chat, pestañas, etc.)

3. Chat en workspace
   ↓ Puedes interactuar normal
   ↓ Cookies de sesión funcionan (mismo dominio)
```

---

## Logs

- Backend: `.dev-logs/backend.log`
- Frontend: Terminal (Vite output)

Si hay errores:
```bash
tail -f .dev-logs/backend.log
```

---

## Troubleshooting

### Error: "CORS" o "Same-Origin Policy"
- ✅ No debería pasar (proxy de Vite maneja esto en dev)
- Si pasa: verificar que Vite proxy está corriendo (`npm run dev` output)

### Iframe no carga
- Verifica que `/embed/cases/{id}` devuelve 200 OK
- Revisa la consola del navegador (DevTools → Console)

### Expedientes no aparecen en listado
- Verifica que `/api/cases` devuelve JSON
- Revisa que `fetchExpedientes()` en frontend está siendo llamado
- Revisa logs del backend

### Backend no inicia
- Verifica Python venv: `source .venv/bin/activate`
- Verifica que puerto 8081 no está en uso: `lsof -i :8081`
- Revisa errores de sintaxis: `python -m py_compile web/app.py`

---

## Próximos Pasos (Fase 3)

Una vez verificado el setup local:

1. **Implementar Autenticación**
   - Reescribir `/app/login` para usar `POST /auth/login` real
   - Crear `/forgot-password`
   - Guard de sesión en `/app`

2. **Deploy**
   - Vercel: nuevo proyecto, root = `frontend-enomia`
   - Cloud Run: variables de entorno correctas
   - Testing en staging (mismo dominio)

3. **E2E Testing**
   - Cypress/Playwright: flujo completo (login → listado → detalle → chat)
