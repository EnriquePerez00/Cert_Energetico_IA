# IMPLEMENTACIÓN: Título Habilitante en Ficha de Usuario y Expedientes

## 📋 Resumen de Cambios

Se ha implementado exitosamente el campo "Título Habilitante" en la aplicación Cert_Energetico_IA, que se propaga automáticamente a los expedientes en curso.

## 🔧 Cambios Realizados

### 1. Modelo de Datos (core/models/user_profile.py)
- ✅ Agregado campo `titulo_habilitante: Optional[str]` a la clase `PerfilUsuario`
- Descripción: "Título profesional habilitante (Ej. Ing. Telecomunicaciones, Arquitecto, Ingeniero Técnico, etc.)"
- Valor por defecto: "" (string vacío)

### 2. Interfaz de Usuario (web/templates/partials/user_profile_form.html)
- ✅ Agregado campo input HTML bajo "Datos del Profesional"
- Styling: Texto en gris cursiva (italic), color slate-500
- Placeholder: "Ej. Arquitecto"
- Label: "Título Habilitante"
- Ayuda: "Título profesional habilitante (Ej. Arquitecto, Ing. Telecomunicaciones, Ingeniero Técnico en Edificación, etc.)"

### 3. Endpoint Backend (web/app.py - POST /user-profile)
- ✅ Agregado parámetro `titulo_habilitante: Optional[str] = Form("")`
- ✅ Incluido en la construcción de `PerfilUsuario` con procesamiento de espacios en blanco

### 4. Generador de Informes Técnicos (core/reports/docx_generator.py)
- ✅ Agregada variable `prof_title` para almacenar el título del perfil
- ✅ Lógica: Si el usuario tiene `titulo_habilitante`, se usa como valor por defecto para "Titulación" en el informe
- ✅ Fallback: `draft.technician_qualification or prof_title or ""`
- Esto significa que el título habilitante se propaga automáticamente a todos los expedientes que usen este perfil

## 👤 Datos de Ejemplo: Enrique Pérez

Se han cargado los siguientes datos en la base de datos:
- **Nombre**: Enrique
- **Apellidos**: Pérez
- **Número Colegiado**: COAC-45821
- **NIF**: 12345678Z
- **Título Habilitante**: `Ing. Telecomunicaciones` ✅
- **Email Facturación**: enrique.perez@example.com
- **Fecha Actualización**: 2026-12-10T11:03:42.785206+00:00

## 📊 Propagación a Expedientes en Curso

El título habilitante se propaga automáticamente a través de:

1. **Función `build_informe_view_model()`**
   - Obtiene el perfil de usuario via `store.get_user_profile()`
   - Extrae `prof_title = user_profile.titulo_habilitante or ""`
   - Lo utiliza para rellenar el campo "tecnico_titulacion" en el informe técnico

2. **Generación de Informes Técnicos**
   - Cuando se genera un informe técnico para un expediente
   - Se carga automáticamente el perfil del usuario
   - El título habilitante se incluye en el modelo de datos del informe
   - Se propaga a los documentos generados (.docx)

3. **Endpoints que Utilizan el Perfil**
   - `/informe-tecnico-editor` (GET)
   - `/informe-tecnico` (POST)
   - `/sync-informe-tecnico` (POST)
   - Todos ellos llaman a `build_informe_view_model(exp, user_profile=store.get_user_profile())`

## ✅ Verificación

### Sintaxis
- ✅ Código Python compilable: `python3 -m py_compile core/reports/docx_generator.py`

### Base de Datos
- ✅ Campo `titulo_habilitante` guardado correctamente en `data/cases.db`
- ✅ Perfil de Enrique Pérez cargado exitosamente

### Scripts de Verificación
- ✅ `load_enrique_profile.py` - Carga datos de usuario
- ✅ `verify_titulo_habilitante.py` - Verifica propagación a expedientes

## 🔄 Flujo de Datos

```
Usuario Edita Perfil (Título Habilitante)
         ↓
    POST /user-profile
         ↓
    PerfilUsuario.titulo_habilitante = "Ing. Telecomunicaciones"
         ↓
    store.save_user_profile() → SQLite (user_profile tabla)
         ↓
    Cuando se genera informe técnico en expediente:
         ↓
    build_informe_view_model(expediente, user_profile=store.get_user_profile())
         ↓
    prof_title = user_profile.titulo_habilitante
         ↓
    tech_qual = prof_title (o valor del borrador si existe)
         ↓
    Incluido en modelo de datos del informe técnico
         ↓
    Propaga al documento .docx generado
```

## 📝 Notas Importantes

1. **Fallback Jerárquico**: Si un técnico ha definido previamente una titulación en `draft.technician_qualification`, esa toma prioridad sobre el `titulo_habilitante` del perfil.

2. **Almacenamiento**: El título habilitante se almacena en la tabla `user_profile` de SQLite con id='default', lo que significa que es un valor global para todos los expedientes del usuario.

3. **Compatibilidad**: Los cambios son totalmente retrocompatibles. Los expedientes existentes seguirán funcionando sin problemas.

4. **Búsqueda Automática**: Se prioriza el título habilitante del perfil pero permite sobrescrituras a nivel de expediente.

## 🧪 Prueba de Funcionalidad

Para verificar que todo funciona correctamente:

1. Abre la aplicación web
2. Ve a "Ficha de Usuario y Facturación"
3. Verifica que el campo "Título Habilitante" esté visible
4. Para Enrique Pérez, debe mostrar "Ing. Telecomunicaciones"
5. Crea o edita un expediente y genera un informe técnico
6. El título habilitante debe aparecer en el campo "Titulación" del informe

---

**Implementado por**: Sistema de Certificación Energética IA
**Fecha**: 10/12/2026
**Estado**: ✅ COMPLETADO
