"""Aplicación FastAPI Split-View para Cert_Energetico_IA (MVP v0.1)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Optional

import anyio
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, Cookie

from fastapi.responses import RedirectResponse, Response


logger = logging.getLogger("cert_energetico_ia.web")
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.models.expediente import EstadoExpediente, Expediente
from core.models.user_profile import PerfilUsuario
from core.storage.sqlite_store import SQLiteCaseStore
from core.storage.auth_store import AuthStore

from core.swarm.context_router import build_case_context
from core.swarm.orchestrator import CaseOrchestratorAgent
from core.models.context import set_case_context, set_user_context


BASE_WEB_DIR = Path(__file__).resolve().parent


def create_app(
    data_dir: Optional[str | Path] = None,
    enable_llm: bool = True,
) -> FastAPI:
    from core.llm.gemini_client import GeminiClient

    store = SQLiteCaseStore(data_dir=data_dir)
    auth_store = AuthStore(db_path=store.db_path)  # Mismo DB que el case store
    # Conectar callback de telemetría
    llm = GeminiClient(enable_llm=enable_llm, telemetry_callback=store.telemetry.record_usage_event)

    def _sync_proxy_models() -> list[str]:
        if llm.enabled and llm.provider == "litellm":
            discovered = llm.refresh_available_models()
            if discovered:
                matrix_str = ", ".join(
                    f"{a['agent_name']}={a['model_id']}"
                    for a in llm.router.get_routing_matrix()
                )
                logger.info(
                    "LiteLLM proxy: %d modelos descubiertos. Routing activo: %s",
                    len(discovered),
                    matrix_str,
                )
            return discovered
        return []

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        _sync_proxy_models()
        yield

    app = FastAPI(title="Cert_Energetico_IA — MVP v0.1", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=str(BASE_WEB_DIR / "static")), name="static")
    templates = Jinja2Templates(directory=str(BASE_WEB_DIR / "templates"))

    # Sincronización inicial también al instanciar la app (útil para ASGI / serverless)
    _sync_proxy_models()
    orchestrator = CaseOrchestratorAgent(store=store, llm_client=llm)

    app.state.store = store
    app.state.auth_store = auth_store
    app.state.orchestrator = orchestrator

    app.state.llm = llm

    def _status_badge_class(estado: EstadoExpediente) -> str:
        mapping = {
            EstadoExpediente.RECOPILACION_DOCUMENTAL: "bg-amber-100 text-amber-800 border-amber-200",
            EstadoExpediente.PENDIENTE_REVISION_TECNICA: "bg-blue-100 text-blue-800 border-blue-200",
            EstadoExpediente.LISTO_PARA_REGISTRO: "bg-emerald-100 text-emerald-800 border-emerald-200",
            EstadoExpediente.LISTO_PARA_PRESENTACION_MCP: "bg-teal-100 text-teal-800 border-teal-200",
            EstadoExpediente.EN_TRAMITACION_ICAEN: "bg-indigo-100 text-indigo-800 border-indigo-200",
            EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA: "bg-green-100 text-green-900 border-green-300",
            EstadoExpediente.REQUIERE_SUBSANACION: "bg-rose-100 text-rose-800 border-rose-200",
            EstadoExpediente.NO_SUJETO_EXENTO: "bg-slate-200 text-slate-800 border-slate-300",
        }
        return mapping.get(estado, "bg-slate-100 text-slate-800 border-slate-200")

    templates.env.globals["status_badge_class"] = _status_badge_class

    from core.reports import build_document_tree, default_template_library

    templates.env.globals["evaluate_case_templates"] = default_template_library.evaluate_for_case
    templates.env.globals["build_document_tree"] = build_document_tree

    def _get_case_list_context(page: int = 1, per_page: int = 10) -> dict:
        safe_page = max(1, page)
        cases, total_active = store.list_active_page(limit=per_page, offset=(safe_page - 1) * per_page)
        total_pages = max(1, (total_active + per_page - 1) // per_page)
        if safe_page > total_pages:
            safe_page = total_pages
            cases, total_active = store.list_active_page(limit=per_page, offset=(safe_page - 1) * per_page)
        range_start = ((safe_page - 1) * per_page + 1) if total_active > 0 else 0
        range_end = min(safe_page * per_page, total_active)
        return {
            "cases": cases,
            "total_active": total_active,
            "page": safe_page,
            "per_page": per_page,
            "total_pages": total_pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < total_pages,
            "range_start": range_start,
            "range_end": range_end,
        }

    def _ensure_initial_case() -> Expediente:
        cases = store.list_all(include_deleted=False)
        if cases:
            return cases[0]
        all_cases = store.list_all(include_deleted=True)
        if all_cases:
            return all_cases[0]
        return orchestrator.create_case(
            titulo="Carrer Balmes 120 (Ejemplo Barcelona)",
            ccaa="ES-CT",
            municipio="Barcelona",
            persona_rol="propietario",
        )

    def _render_workspace_oob(
        request: Request,
        active_case: Expediente,
        active_tab: str = "fases",
        trigger_event: str = "selected",
        page: int = 1,
        clear_search_feedback: bool = False,
    ) -> HTMLResponse:
        list_ctx = _get_case_list_context(page=page, per_page=10)
        case_context = build_case_context(active_case, trigger_event=trigger_event)
        ctx = {
            "request": request,
            **list_ctx,
            "active_case": active_case,
            "case_context": case_context,
            "active_tab": active_tab,
            "llm_enabled": llm.enabled,
            "oob": True,
        }
        chat_html = templates.get_template("partials/chat_panel.html").render(ctx)
        list_html = templates.get_template("partials/case_list.html").render(ctx)
        detail_html = templates.get_template("partials/case_detail.html").render(ctx)
        extra_html = ""
        if clear_search_feedback:
            extra_html = '\n<div id="case-search-feedback" hx-swap-oob="outerHTML" class="hidden mt-1.5 text-[11px]"></div>'
        return HTMLResponse(content=f"{chat_html}\n{list_html}\n{detail_html}{extra_html}")

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request, case_id: Optional[str] = None, tab: str = "fases", page: int = 1):
        user_profile = store.get_user_profile()
        active_case = store.get(case_id) if case_id else None
        if active_case is None:
            active_case = _ensure_initial_case()
        list_ctx = _get_case_list_context(page=page, per_page=10)
        case_context = build_case_context(active_case, trigger_event="selected")
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                **list_ctx,
                "active_case": active_case,
                "case_context": case_context,
                "active_tab": tab,
                "user_profile": user_profile,
                "llm_enabled": llm.enabled,
                "oob": False,
            },
        )

    @app.get("/embed/cases/{case_id}", response_class=HTMLResponse)
    async def embed_workspace(request: Request, case_id: str, tab: str = "fases"):
        """Renderiza el workspace sin landing, pensado para incrustar en iframe desde el frontend React."""
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        list_ctx = _get_case_list_context(page=1, per_page=10)
        case_context = build_case_context(exp, trigger_event="selected")
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                **list_ctx,
                "active_case": exp,
                "case_context": case_context,
                "active_tab": tab,
                "user_profile": store.get_user_profile(),
                "llm_enabled": llm.enabled,
                "oob": False,
                "is_embed": True,
            },
        )

    @app.get("/user-profile", response_class=HTMLResponse)
    async def get_user_profile_endpoint(request: Request):
        profile = store.get_user_profile()
        return templates.TemplateResponse(
            request=request,
            name="partials/user_profile_form.html",
            context={"profile": profile, "saved": False},
        )

    @app.post("/user-profile", response_class=HTMLResponse)
    async def save_user_profile(request: Request):
        form_data = await request.form()
        profile = store.get_user_profile()
        profile.nombre = form_data.get("nombre", profile.nombre)
        profile.role = form_data.get("role", profile.role)
        store.save_user_profile(profile)
        return templates.TemplateResponse(
            request=request,
            name="partials/user_profile_form.html",
            context={"profile": profile, "saved": True},
        )
    # === API REST Endpoints (para frontend React) ===

    @app.get("/api/cases")
    async def api_list_cases():
        """Lista todos los expedientes en formato JSON."""
        cases = store.list_all(include_deleted=False)
        return [case.model_dump() for case in cases]

    @app.get("/api/cases/{case_id}")
    async def api_get_case(case_id: str):
        """Obtiene un expediente específico en formato JSON."""
        case = store.get(case_id)
        if not case:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return case.model_dump()

    @app.get("/current-user")
    async def api_current_user():
        """Obtiene el perfil del usuario actual."""
        profile = store.get_user_profile()
        return {"id": profile.id, "nombre": profile.nombre, "role": profile.role}

    # === Auth Endpoints ===

    @app.post("/auth/login")
    async def auth_login(request: Request, email: str = Form(...), password: str = Form(...)):
        """Endpoint de login. Crea sesión y devuelve cookie con session_id."""
        user = auth_store.verify_credentials(email, password)
        if not user:
            raise HTTPException(status_code=401, detail="Email o contraseña inválidos")
        
        # Crear sesión
        session = auth_store.create_session(
            user_id=user.id,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent", ""),
            expires_in_hours=24
        )
        
        # Devolver respuesta con cookie
        response = RedirectResponse(url="/", status_code=303)
        response.set_cookie(
            key="session_id",
            value=session.id,
            max_age=24 * 3600,
            secure=False,  # True en prod (HTTPS)
            httponly=True,
            samesite="lax"
        )
        return response

    @app.post("/auth/register")
    async def auth_register(request: Request, email: str = Form(...), password: str = Form(...), 
                          display_name: str = Form(...)):
        """Endpoint de registro. Crea usuario y sesión automáticamente."""
        # Crear usuario
        user = auth_store.create_user(email=email, password=password, display_name=display_name, role="tecnico")
        if not user:
            raise HTTPException(status_code=400, detail="Email ya registrado")
        
        # Crear sesión
        session = auth_store.create_session(
            user_id=user.id,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent", ""),
            expires_in_hours=24
        )
        
        # Devolver respuesta con cookie
        response = RedirectResponse(url="/", status_code=303)
        response.set_cookie(
            key="session_id",
            value=session.id,
            max_age=24 * 3600,
            secure=False,  # True en prod
            httponly=True,
            samesite="lax"
        )
        return response

    @app.post("/auth/logout")
    async def auth_logout(session_id: str = Cookie(None)):
        """Logout: revocar sesión y limpiar cookie."""
        if session_id:
            auth_store.revoke_session(session_id)
        
        response = RedirectResponse(url="/login", status_code=303)
        response.delete_cookie(key="session_id")
        return response

    @app.get("/auth/validate")
    async def auth_validate(session_id: str = Cookie(None)):
        """Validar si la sesión es válida. Devuelve usuario o 401."""
        if not session_id:
            raise HTTPException(status_code=401, detail="No session")
        
        user = auth_store.get_user_by_session(session_id)
        if not user:
            raise HTTPException(status_code=401, detail="Invalid or expired session")
        
        return {"user": user.model_dump(), "valid": True}

    return app


