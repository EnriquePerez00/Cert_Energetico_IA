# Fase 3: Implementación de Autenticación

## Estado: ✅ COMPLETADO

Se ha implementado un sistema de autenticación completo con:
- Backend: endpoints REST de login/register/logout
- Frontend: formulario de login/registro con tabs
- Sesiones: server-side con cookies HttpOnly
- Guard: validación de sesión en `/app`

---

## Backend (FastAPI + AuthStore)

### Endpoints

#### `POST /auth/login`
```
Form params:
  - email (str, required)
  - password (str, required)

Response:
  - 303 Redirect a "/"
  - Cookie: session_id (HttpOnly, SameSite=Lax, 24h)
  - En caso de error: 401 Unauthorized
```

#### `POST /auth/register`
```
Form params:
  - email (str, required)
  - password (str, required)
  - display_name (str, required)

Response:
  - 303 Redirect a "/"
  - Cookie: session_id (HttpOnly, SameSite=Lax, 24h)
  - En caso de error: 400 Bad Request (email duplicado)
```

#### `POST /auth/logout`
```
Cookie params:
  - session_id (from cookie)

Response:
  - 303 Redirect a "/login"
  - Cookie: session_id deleted
```

#### `GET /auth/validate`
```
Cookie params:
  - session_id (from cookie)

Response:
  - 200 OK: {"user": {...}, "valid": true}
  - 401 Unauthorized: {"detail": "No session" | "Invalid or expired session"}
```

### Implementación

**AuthStore (`core/storage/auth_store.py`)**
- `create_user(email, password, display_name, role)`: Crear nuevo usuario
- `verify_credentials(email, password)`: Verificar email + password
- `create_session(user_id, ip_address, user_agent, expires_in_hours)`: Crear sesión server-side
- `get_user_by_session(session_id)`: Obtener usuario desde sesión (con validación de expiración)
- `revoke_session(session_id)`: Invalidar sesión (logout)
- Password hashing: Argon2 (passlib) con fallback SHA256

**Integración en app.py**
- `auth_store = AuthStore(db_path=store.db_path)` → Mismo DB que casos
- Rutas decoradas con `@app.post("/auth/*")` y `@app.get("/auth/*")`
- Cookies: `secure=False` en dev, `True` en prod (HTTPS)

### Usuario de Prueba

```
Email:    test@enomia.com
Password: demo1234
Role:     admin (primer usuario creado)
```

Creado con:
```bash
python -c "from core.storage.auth_store import AuthStore; auth_store = AuthStore(); auth_store.create_user('test@enomia.com', 'demo1234', 'Usuario Demo', 'tecnico')"
```

---

## Frontend (React + TanStack Router)

### Login Page (`src/routes/login.tsx`)

**Tabs:**
- **Acceder**: Formulario de login (email + password)
- **Crear Cuenta**: Formulario de registro (nombre + email + password + confirm)
- **¿Olvidé?**: Placeholder para recuperación (próxima versión)

**Features:**
- Validaciones de formulario (email, password length, confirmación)
- Estados de carga ("Accediendo...", "Creando...")
- Mensajes de error (email duplicado, contraseña inválida, etc.)
- Valores por defecto para demo (test@enomia.com / demo1234)
- Tabs interactivas con indicador visual

**Flujo:**
```
1. Usuario ingresa email + password
2. POST /auth/login (FormData)
3. Backend crea sesión, devuelve cookie + 303 redirect
4. Frontend navega a /app
5. Guard de /app valida sesión vía /auth/validate
6. Si válida: muestra listado de expedientes
7. Si no válida: redirige a /login
```

### Guard de Sesión (`src/routes/app/index.tsx`)

**beforeLoad:**
```typescript
beforeLoad: async () => {
  const res = await fetch("/auth/validate", { credentials: "include" });
  if (!res.ok) {
    window.location.href = "/login";
    throw new Error("Not authenticated");
  }
}
```

- Se ejecuta **antes de** renderizar la página
- Valida que la sesión es válida (`GET /auth/validate`)
- Si no válida: redirige a `/login`
- Cookie se envía automáticamente vía `credentials: "include"`

### Forgot Password (`src/routes/forgot-password.tsx`)

- Placeholder: botón deshabilitado ("Próximamente")
- Muestra email de soporte: soporte@enomia.com
- Vínculo de retorno a login

---

## Cookies & Sesión

### Almacenamiento (Server-Side)

**Tabla `sessions` en SQLite:**
```sql
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,              -- sess-{uuid}
    user_id TEXT NOT NULL,             -- Referencia a usuario
    created_at TEXT,                   -- ISO datetime
    expires_at TEXT,                   -- ISO datetime (now + 24h)
    ip_address TEXT,                   -- Del cliente
    user_agent TEXT                    -- Del cliente
)
```

### Cookie

**Nombre:** `session_id`
**Valor:** ID de sesión generado (ej. `sess-abc12345`)
**Opciones:**
- `max_age=86400` (24 horas)
- `secure=False` (dev) / `True` (prod)
- `httponly=True` (no accesible desde JS)
- `samesite="lax"` (protección CSRF)

### Flujo

1. **Login exitoso**
   ```
   POST /auth/login → Crear sesión en DB → Set-Cookie: session_id → Redirect /
   ```

2. **Request con sesión**
   ```
   GET /app → Cookie: session_id → Validar en DB → Si válida & no expirada → OK
   ```

3. **Logout**
   ```
   POST /auth/logout → Delete from sessions WHERE id = ? → Delete-Cookie → Redirect /login
   ```

---

## Configuración por Entorno

### Desarrollo

```python
secure=False  # No HTTPS
samesite="lax"  # Permite cookies en same-site requests
```

### Producción

```python
secure=True  # Requiere HTTPS
samesite="lax"  # (o "strict" si es muy restrictivo)
```

**Nota:** Si frontend y backend están en dominios diferentes:
```python
secure=True
samesite="none"  # Requiere HTTPS + CORS allow_credentials
```

---

## Testing

### Manual Login

```bash
# 1. Iniciar backend
uvicorn web.app:app --host 127.0.0.1 --port 8081

# 2. Acceder a http://localhost:5173/login

# 3. Ingresar credenciales
Email: test@enomia.com
Password: demo1234

# 4. Click "Entrar" → Redirige a /app

# 5. Listar expedientes (debe funcionar)
```

### Verificar Cookie

1. Abre DevTools (F12)
2. Tab: Application → Cookies
3. URL: http://localhost:5173
4. Busca: `session_id`
5. Verifica:
   - HttpOnly: ✓ (marcado)
   - SameSite: Lax
   - Expires: 24 horas desde ahora

### Validar Session Guard

1. Login correctamente → Accede a /app
2. Abre DevTools → Application → Cookies → Elimina `session_id`
3. Recarga la página → Debe redirigir a /login

---

## Próximos Pasos

1. **Forgot Password Real**
   - Implementar `POST /auth/forgot-password`
   - Enviar email con token de reset
   - Crear `POST /auth/reset-password`
   - Integrar con `resend_sender.py` si existe

2. **Multi-factor Auth (MFA)**
   - 2FA vía email/SMS
   - TOTP (Google Authenticator)

3. **Social Login**
   - Google OAuth
   - GitHub OAuth

4. **Admin Panel**
   - Gestión de usuarios
   - Resetear contraseñas
   - Desactivar cuentas

5. **Rate Limiting**
   - Limitar intentos de login fallidos
   - Protección contra fuerza bruta

---

## Commits Realizados

```
feat: fase 3 auth - login/register/forgot-password
  - Backend: endpoints /auth/login, /auth/register, /auth/logout, /auth/validate
  - AuthStore: crear usuarios, verificar credenciales, gestionar sesiones
  - Usuario de prueba: test@enomia.com / demo1234
  - Frontend: login.tsx reescrito con tabs
  - Guard de sesión: beforeLoad en /app
  - forgot-password.tsx: placeholder
```
