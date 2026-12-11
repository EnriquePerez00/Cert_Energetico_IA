"""Aplicación FastAPI Split-View para Cert_Energetico_IA (MVP v0.1)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Optional

import anyio
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, Cookie, Query

from fastapi.responses import RedirectResponse, Response


logger = logging.getLogger("cert_energetico_ia.web")
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response, JSONResponse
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
    
    # Configurar CORS para permitir iframes desde localhost (frontend React)
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://127.0.0.1:5174", "http://localhost:5173", "http://localhost:5174"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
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
    async def get_user_profile_endpoint(request: Request, user_id: str = Query("default")):
        """Obtiene la ficha de usuario (por defecto 'default' para standalone)."""
        profile = store.get_user_profile(user_id)
        return templates.TemplateResponse(
            request=request,
            name="partials/user_profile_form.html",
            context={"profile": profile, "user_id": user_id, "saved": False},
        )

    @app.post("/user-profile", response_class=HTMLResponse)
    async def post_user_profile_endpoint(request: Request):
        """Guarda la ficha de usuario."""
        form_data = await request.form()
        user_id = form_data.get("user_id") or "default"
        profile = store.get_user_profile(user_id)
        
        # Actualizar nombre para test
        profile.nombre = form_data.get("nombre") or profile.nombre
        store.save_user_profile(profile, user_id)
        
        return templates.TemplateResponse(
            request=request,
            name="partials/user_profile_form.html",
            context={"profile": profile, "user_id": user_id, "saved": True},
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


    @app.post("/cases")
    async def create_case_endpoint(
        request: Request,
        titulo: str = Form("Nuevo expediente CEE"),
        ccaa: str = Form("ES-CT"),
        municipio: str = Form("Barcelona"),
        persona_rol: str = Form("propietario"),
    ):
        exp = orchestrator.create_case(
            titulo=titulo.strip() or "Nuevo expediente CEE",
            ccaa=ccaa.strip() or "ES-CT",
            municipio=municipio.strip() or "Barcelona",
            persona_rol=persona_rol,
        )
        if request.headers.get("HX-Request"):
            return _render_workspace_oob(request, exp, active_tab="fases", trigger_event="created")
        # Para peticiones fetch (AJAX) desde el frontend React, devolver JSON
        if request.headers.get("Accept") == "application/json":
            return JSONResponse({"id": exp.id})
        # Para navegación de formularios HTML tradicionales, redirigir
        return RedirectResponse(url=f"/?case_id={exp.id}", status_code=303)

    @app.get("/cases/list", response_class=HTMLResponse)
    async def list_cases_partial(
        request: Request,
        page: int = 1,
        active_case_id: Optional[str] = None,
    ):
        list_ctx = _get_case_list_context(page=page, per_page=10)
        active_case = store.get(active_case_id) if active_case_id else None
        return templates.TemplateResponse(
            request=request,
            name="partials/case_list.html",
            context={
                **list_ctx,
                "active_case": active_case,
                "oob": False,
            },
        )

    @app.get("/cases/search", response_class=HTMLResponse)
    async def search_case_by_code(
        request: Request,
        q: str = "",
        active_tab: str = "fases",
    ):
        query = q.strip()
        if not query:
            html = (
                '<div id="case-search-feedback" hx-swap-oob="outerHTML" '
                'class="mt-1.5 text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-md px-2 py-1">'
                "Introduce un código de expediente (ej. EXP-BA639C)."
                "</div>"
            )
            return HTMLResponse(content=html, headers={"HX-Reswap": "none"})

        exp = store.find_by_code(query)
        if not exp:
            from html import escape

            safe_q = escape(query)
            html = (
                '<div id="case-search-feedback" hx-swap-oob="outerHTML" '
                'class="mt-1.5 text-[11px] text-rose-700 bg-rose-50 border border-rose-200 rounded-md px-2 py-1">'
                f'No se encontró ningún expediente con código <span class="font-mono font-semibold">{safe_q}</span>.'
                "</div>"
            )
            return HTMLResponse(content=html, headers={"HX-Reswap": "none"})

        return _render_workspace_oob(
            request,
            exp,
            active_tab=active_tab,
            trigger_event="selected",
            page=1,
            clear_search_feedback=True,
        )

    @app.post("/cases/{case_id}/dismiss", response_class=HTMLResponse)
    async def dismiss_case_endpoint(
        request: Request,
        case_id: str,
        page: int = 1,
        active_case_id: Optional[str] = None,
    ):
        store.soft_delete(case_id)
        list_ctx = _get_case_list_context(page=page, per_page=10)
        active_case = store.get(active_case_id) if active_case_id else None
        list_html = templates.get_template("partials/case_list.html").render(
            {
                "request": request,
                **list_ctx,
                "active_case": active_case,
                "oob": False,
            }
        )
        count_oob = (
            f'<span id="case-count" hx-swap-oob="outerHTML" class="text-[11px] text-slate-400">'
            f'{list_ctx["total_active"]} activos</span>'
        )
        return HTMLResponse(content=f"{list_html}\n{count_oob}")

    @app.get("/cases/{case_id}/select", response_class=HTMLResponse)
    async def select_case(request: Request, case_id: str, tab: str = "fases", page: int = 1):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return _render_workspace_oob(request, exp, active_tab=tab, page=page, clear_search_feedback=True)

    @app.get("/cases/{case_id}/tab/{tab}", response_class=HTMLResponse)
    async def switch_tab(request: Request, case_id: str, tab: str):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return templates.TemplateResponse(
            request=request,
            name="partials/case_detail.html",
            context={"active_case": exp, "active_tab": tab, "oob": False},
        )

    @app.post("/cases/{case_id}/turn", response_class=HTMLResponse)
    async def handle_chat_turn(
        request: Request,
        case_id: str,
        message: str = Form(""),
        files: list[UploadFile] = File(default=[]),
        active_tab: str = Form("fases"),
    ):
        """
        Endpoint de turno de chat.
        - Fase rápida (sub-100ms): recibe mensaje y retorna panel con spinner visible.
        - Fase pesada (en threadpool, no bloquea event loop): procesa LLM y actualiza panel.
        
        ⚠️ ROBUSTEZ: envuelto en try/except para garantizar respuesta visible ante errores.
        """
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")

        # Setear contextvars para propagación de user_id y case_id en telemetría
        set_case_context(case_id)
        set_user_context("default")  # TODO: obtener user_id real si hay auth

        uploads: list[tuple[str, bytes, str]] = []
        for f in files:
            if f and f.filename:
                data = await f.read()
                uploads.append((f.filename, data, f.content_type or "application/octet-stream"))

        try:
            # Ejecutar handle_turn en threadpool para NO bloquear el event loop.
            # El LLM se procesa aquí sin interferir con otras requests.
            await anyio.to_thread.run_sync(
                orchestrator.handle_turn, case_id, message.strip(), uploads
            )
        except Exception as e:
            # Si ocurre cualquier error durante el turno, registrar y añadir un mensaje de error al expediente
            # sin dejar al usuario sin respuesta (500 silencioso)
            import logging
            logger = logging.getLogger("app")
            logger.error(f"Error procesando turno para {case_id}: {type(e).__name__}: {str(e)}", exc_info=True)
            
            # Recargar el expediente (podría estar parcialmente actualizado)
            exp = store.get(case_id)
            if exp:
                # Añadir un mensaje de error visible al usuario (no es 500, el usuario ve el error en el chat)
                from core.models.expediente import ChatMessage
                error_msg = (
                    "⚠️ Se produjo un error procesando tu solicitud. "
                    "Por favor, inténtalo de nuevo. Si el problema persiste, contacta con soporte."
                )
                exp.mensajes.append(
                    ChatMessage(
                        role="system",
                        content=error_msg,
                        quick_actions=[],
                        agents_invoked=["ErrorHandler"],
                    )
                )
                store.save(exp)
        
        # Retornar el panel actualizado (con la respuesta del LLM, error visible, o sin cambios si falló todo)
        updated = store.get(case_id)
        assert updated is not None
        return _render_workspace_oob(request, updated, active_tab=active_tab)



    @app.post("/cases/{case_id}/findings/{finding_id}/resolve", response_class=HTMLResponse)
    async def resolve_finding(
        request: Request,
        case_id: str,
        finding_id: str,
        resolution_note: str = Form("Aclarado y verificado por usuario/técnico."),
    ):
        exp = orchestrator.resolve_finding(case_id, finding_id, resolution_note)
        return _render_workspace_oob(request, exp, active_tab="normativa")

    @app.post("/cases/{case_id}/hitl/validate", response_class=HTMLResponse)
    async def hitl_validate(
        request: Request,
        case_id: str,
        technician_name: str = Form("Arq. Marc Soler"),
        collegiate_no: str = Form("COAC-45821"),
        inspection_date: str = Form("2026-11-24"),
        notes: str = Form("Inspección presencial realizada y envolvente/instalaciones verificadas."),
    ):
        exp = orchestrator.hitl_validate_technician(
            case_id,
            technician_name=technician_name,
            collegiate_no=collegiate_no,
            inspection_date=inspection_date,
            notes=notes,
        )
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.post("/cases/{case_id}/hitl/sign", response_class=HTMLResponse)
    async def hitl_sign(
        request: Request,
        case_id: str,
        technician_name: str = Form("Arq. Marc Soler"),
    ):
        exp = orchestrator.hitl_sign_technician(case_id, technician_name=technician_name)
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.post("/cases/{case_id}/hitl/sign-upload", response_class=HTMLResponse)
    async def hitl_sign_upload(
        request: Request,
        case_id: str,
        signed_pdf: UploadFile = File(...),
        technician_name: str = Form("Arq. Marc Soler"),
    ):
        data = await signed_pdf.read()
        exp = orchestrator.hitl_sign_upload_pdf(
            case_id,
            filename=signed_pdf.filename or "cee_firmado.pdf",
            pdf_bytes=data,
            technician_name=technician_name,
        )
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.post("/cases/{case_id}/hitl/acta-visita", response_class=HTMLResponse)
    async def hitl_acta_visita(
        request: Request,
        case_id: str,
        acta_file: Optional[UploadFile] = File(default=None),
        signed_by: Optional[str] = Form(default=None),
    ):
        filename: Optional[str] = None
        data: Optional[bytes] = None
        mime_type = "application/pdf"
        if acta_file is not None and acta_file.filename:
            filename = acta_file.filename
            data = await acta_file.read()
            mime_type = acta_file.content_type or "application/pdf"
        exp = orchestrator.hitl_sign_acta_visita(
            case_id,
            filename=filename,
            file_bytes=data,
            mime_type=mime_type,
            signed_by=signed_by,
        )
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.get("/cases/{case_id}/reports/acta-visita")
    async def report_acta_visita(case_id: str, format: str = "md", blank: bool = False):
        from core.reports import render_template_output

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        content, media_type, ext, tpl_def = render_template_output(
            exp, "TPL_ACTA_VISITA", output_format=format, blank=blank
        )
        base_name = tpl_def.output_filename_pattern.format(expediente_id=exp.id)
        # Añadir sufijo al nombre si es modo blanco
        if blank:
            base_name = base_name.replace(".", "_blank.")
        disposition = "attachment" if ext in (".pdf", ".md") else "inline"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'{disposition}; filename="{base_name}{ext}"'},
        )

    @app.get("/cases/{case_id}/reports/icaen")
    async def report_icaen(case_id: str, format: str = "html"):
        from core.reports import render_icaen_dossier_html, render_pdf_or_html

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        html = render_icaen_dossier_html(exp)
        content, media_type, ext = render_pdf_or_html(html, prefer_pdf=(format.lower() == "pdf"))
        disposition = "attachment" if ext == ".pdf" else "inline"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'{disposition}; filename="dossier_icaen_{exp.id}{ext}"'},
        )

    @app.get("/cases/{case_id}/reports/cliente")
    async def report_cliente(case_id: str, format: str = "html"):
        from core.reports import render_client_report_html, render_pdf_or_html

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        html = render_client_report_html(exp)
        content, media_type, ext = render_pdf_or_html(html, prefer_pdf=(format.lower() == "pdf"))
        disposition = "attachment" if ext == ".pdf" else "inline"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'{disposition}; filename="informe_cliente_{exp.id}{ext}"'},
        )

    @app.get("/cases/{case_id}/reports/package.zip")
    async def report_zip_package(case_id: str):
        from core.reports import build_icaen_zip_package

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        zip_bytes = build_icaen_zip_package(exp)
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="Paquete_ICAEN_{exp.id}.zip"'},
        )

    # ============ INFORME TÉCNICO (.DOCX) + EDITOR WEB + DOBLE FIRMA ============

    @app.get("/cases/{case_id}/informe-tecnico", response_class=HTMLResponse)
    async def informe_tecnico_editor(
        request: Request,
        case_id: str,
        saved: Optional[int] = None,
        signed_tech: Optional[int] = None,
        email_sent: Optional[int] = None,
        error: Optional[str] = None,
    ):
        from core.reports.docx_generator import build_informe_view_model, sync_informe_tecnico_docx

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        user_profile = store.get_user_profile()
        if not exp.informe_tecnico.docx_doc_id:
            sync_informe_tecnico_docx(exp, store=store, user_profile=user_profile)
            store.save(exp)
        vm = build_informe_view_model(exp, user_profile=user_profile)
        return templates.TemplateResponse(
            request=request,
            name="informe_tecnico_editor.html",
            context={
                "exp": exp,
                "vm": vm,
                "saved": bool(saved),
                "signed_tech": bool(signed_tech),
                "email_sent": bool(email_sent),
                "error_msg": error,
            },
        )

    @app.post("/cases/{case_id}/informe-tecnico")
    async def save_informe_tecnico_editor(request: Request, case_id: str):
        from core.reports.docx_generator import CASO_METADATA, sync_informe_tecnico_docx

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        form = await request.form()

        caso = str(form.get("caso") or "").strip().upper()
        if caso in CASO_METADATA:
            exp.informe_tecnico.caso = caso
            exp.informe_tecnico.caso_manual_override = True

        # Sincronizar campos canónicos con InmuebleData (precedencia technician_form = 100)
        inmueble_str_fields = {
            "direccion": "direccion",
            "referencia_catastral": "referencia_catastral",
            "escalera_piso_puerta": "escalera_piso_puerta",
            "motivo_solicitud": "motivo_solicitud",
            "titular_nombre": "titular_nombre",
            "titular_nif": "titular_nif",
            "titular_telefono": "titular_telefono",
            "titular_email": "titular_email",
            "representante_admin": "representante_autorizado",
            "envolvente_fachada_orientacion": "orientacion",
            "envolvente_composicion": "sistema_constructivo",
            "huecos_marco": "tipo_ventanas",
            "huecos_vidrio": "tipo_vidrio",
            "huecos_proteccion_solar": "protecciones_solares",
            "sistema_calefaccion": "sistema_calefaccion",
            "sistema_refrigeracion": "sistema_refrigeracion",
            "sistema_acs": "sistema_acs",
        }
        for form_key, inm_attr in inmueble_str_fields.items():
            val = str(form.get(form_key) or "").strip()
            if val:
                exp.inmueble.set_field_with_provenance(
                    inm_attr, val, source="technician_form", confidence=1.0, validated=True, force_override=True
                )

        # Campos numéricos de InmuebleData
        def _parse_float(raw: str) -> Optional[float]:
            try:
                return float(raw.replace(",", ".").strip())
            except ValueError:
                return None

        def _parse_int(raw: str) -> Optional[int]:
            try:
                return int(float(raw.replace(",", ".").strip()))
            except ValueError:
                return None

        for form_key, inm_attr, parser in [
            ("anio_construccion", "anio_construccion", _parse_int),
            ("superficie_util_m2", "superficie_util_m2", _parse_float),
            ("superficie_construida_m2", "superficie_construida_m2", _parse_float),
            ("altura_libre_m", "altura_libre_m", _parse_float),
            ("numero_viviendas", "numero_viviendas", _parse_int),
            ("plantas_sobre_rasante", "plantas_sobre_rasante", _parse_int),
        ]:
            raw = str(form.get(form_key) or "").strip()
            if raw:
                parsed = parser(raw)
                if parsed is not None:
                    exp.inmueble.set_field_with_provenance(
                        inm_attr, parsed, source="technician_form", confidence=1.0, validated=True, force_override=True
                    )

        # Campos de TechnicalDraft
        bt = exp.borrador_tecnico
        if form.get("zona_climatica"):
            bt.climate_zone = str(form.get("zona_climatica")).strip().upper()
        if form.get("fecha_visita"):
            bt.inspection_date = str(form.get("fecha_visita")).strip()
        if form.get("tecnico_nombre"):
            bt.technician_name = str(form.get("tecnico_nombre")).strip()
        if form.get("tecnico_titulacion"):
            bt.technician_qualification = str(form.get("tecnico_titulacion")).strip()
        if form.get("letra_ep"):
            bt.estimated_rating = str(form.get("letra_ep")).strip().upper()
        for form_key, bt_attr in [
            ("energia_primaria", "primary_energy_kwh_m2"),
            ("emisiones_co2", "co2_kg_m2"),
            ("demanda_calefaccion", "heating_demand_kwh_m2"),
            ("demanda_refrigeracion", "cooling_demand_kwh_m2"),
        ]:
            raw = str(form.get(form_key) or "").strip()
            if raw:
                parsed = _parse_float(raw)
                if parsed is not None:
                    setattr(bt, bt_attr, parsed)

        # Guardar todos los campos en overrides para preservar exactitud del formulario web
        overrides = dict(exp.informe_tecnico.overrides or {})
        for k, v in form.items():
            if k == "caso":
                continue
            val_str = str(v or "").strip()
            if val_str:
                overrides[k] = val_str
            else:
                overrides.pop(k, None)
        exp.informe_tecnico.overrides = overrides

        sync_informe_tecnico_docx(exp, store=store, user_profile=store.get_user_profile())
        store.save(exp)
        return RedirectResponse(url=f"/cases/{case_id}/informe-tecnico?saved=1", status_code=303)

    @app.get("/cases/{case_id}/informe-tecnico/download")
    async def download_informe_tecnico_docx(case_id: str):
        from core.reports.docx_generator import sync_informe_tecnico_docx

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        doc_obj = sync_informe_tecnico_docx(exp, store=store, user_profile=store.get_user_profile())
        store.save(exp)
        if not doc_obj.file_path or not Path(doc_obj.file_path).exists():
            raise HTTPException(status_code=404, detail="Archivo .docx no encontrado")
        return FileResponse(
            doc_obj.file_path,
            filename=doc_obj.filename,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

    @app.post("/cases/{case_id}/informe-tecnico/sign-technician")
    async def sign_informe_technician(
        request: Request,
        case_id: str,
        signer_name: str = Form(...),
        signer_id_doc: str = Form(""),
        signature_image_b64: str = Form(""),
    ):
        from connectors.signing.token_service import compute_signature_verification_hash
        from core.models.expediente import ChatMessage, InformeTecnicoSignatureParty, utc_now_iso
        from core.reports.docx_generator import sync_informe_tecnico_docx

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")

        user_profile = store.get_user_profile()
        # Congelar .docx previo a firma para obtener huella SHA-256 base
        doc_obj = sync_informe_tecnico_docx(exp, store=store, user_profile=user_profile)
        doc_sha = doc_obj.sha256 or ""
        now_iso = utc_now_iso()
        ver_hash = compute_signature_verification_hash(
            expediente_id=exp.id,
            role="technician",
            signer_name=signer_name,
            signer_id_doc=signer_id_doc,
            signed_at=now_iso,
            document_sha256=doc_sha,
        )
        exp.informe_tecnico.firma.document_sha256 = doc_sha
        exp.informe_tecnico.firma.technician_signature = InformeTecnicoSignatureParty(
            role="technician",
            signer_name=signer_name.strip(),
            signer_id_doc=signer_id_doc.strip() or None,
            signed_at=now_iso,
            signature_method="web_canvas_itsdangerous",
            signature_image_b64=signature_image_b64.strip() or None,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            document_sha256=doc_sha,
            verification_hash=ver_hash,
        )
        if exp.informe_tecnico.firma.status != "firmado_ambos":
            exp.informe_tecnico.firma.status = "firmado_tecnico"
        exp.borrador_tecnico.technician_name = signer_name.strip()
        if signer_id_doc.strip():
            exp.borrador_tecnico.technician_collegiate_no = signer_id_doc.strip()
        exp.borrador_tecnico.technician_validated = True

        # Regenerar .docx con firma del técnico estampada
        sync_informe_tecnico_docx(exp, store=store, user_profile=user_profile)
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=(
                    f"Informe Técnico (.docx) firmado digitalmente por el técnico {signer_name.strip()} "
                    f"(huella {ver_hash[:12]}…). Listo para enviar por correo al cliente."
                ),
            )
        )
        store.save(exp)
        return RedirectResponse(url=f"/cases/{case_id}/informe-tecnico?signed_tech=1", status_code=303)

    @app.post("/cases/{case_id}/informe-tecnico/send-client-email")
    async def send_informe_client_email(
        request: Request,
        case_id: str,
        client_email: str = Form(...),
        client_name: str = Form(""),
    ):
        import os
        from urllib.parse import quote

        from connectors.email import send_client_signature_email
        from connectors.signing.token_service import create_client_signature_token
        from core.models.expediente import ChatMessage, utc_now_iso
        from core.reports.docx_generator import CASO_METADATA, resolve_informe_caso, sync_informe_tecnico_docx

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")

        if not exp.informe_tecnico.firma.technician_signature:
            msg = quote("Debes firmar primero como técnico antes de enviar el informe al cliente.")
            return RedirectResponse(url=f"/cases/{case_id}/informe-tecnico?error={msg}", status_code=303)

        clean_email = client_email.strip()
        if clean_email:
            exp.inmueble.set_field_with_provenance(
                "titular_email", clean_email, source="technician_form", confidence=1.0, validated=True, force_override=True
            )
        if client_name.strip():
            exp.inmueble.set_field_with_provenance(
                "titular_nombre", client_name.strip(), source="technician_form", confidence=1.0, validated=True, force_override=True
            )

        doc_obj = sync_informe_tecnico_docx(exp, store=store, user_profile=store.get_user_profile())
        doc_sha = exp.informe_tecnico.firma.document_sha256 or doc_obj.sha256 or ""
        token = create_client_signature_token(
            expediente_id=exp.id,
            client_email=clean_email,
            document_sha256=doc_sha,
        )
        base_url = os.getenv("APP_BASE_URL", "").strip().rstrip("/") or str(request.base_url).rstrip("/")
        sign_url = f"{base_url}/sign/{token}"

        caso = resolve_informe_caso(exp)
        res = send_client_signature_email(
            to_email=clean_email,
            client_name=client_name.strip() or exp.inmueble.titular_nombre or "Propietario/a",
            technician_name=exp.informe_tecnico.firma.technician_signature.signer_name,
            expediente_id=exp.id,
            property_address=exp.inmueble.direccion or exp.titulo,
            caso_label=CASO_METADATA[caso]["short_title"],
            document_sha256=doc_sha,
            sign_url=sign_url,
        )
        if not res.ok:
            msg = quote(f"Error enviando correo vía {res.provider}: {res.error}")
            return RedirectResponse(url=f"/cases/{case_id}/informe-tecnico?error={msg}", status_code=303)

        exp.informe_tecnico.firma.status = "enviado_cliente"
        exp.informe_tecnico.firma.client_email_sent_to = clean_email
        exp.informe_tecnico.firma.client_email_sent_at = utc_now_iso()
        exp.informe_tecnico.firma.client_email_provider = res.provider
        exp.informe_tecnico.firma.client_email_message_id = res.message_id
        exp.informe_tecnico.firma.client_sign_url = sign_url
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=(
                    f"Solicitud de firma digital enviada por email a {clean_email} (motor: {res.provider}). "
                    f"Pendiente firma de conformidad del cliente."
                ),
            )
        )
        store.save(exp)
        return RedirectResponse(url=f"/cases/{case_id}/informe-tecnico?email_sent=1", status_code=303)

    @app.get("/sign/{token}", response_class=HTMLResponse)
    async def client_sign_portal_get(request: Request, token: str):
        from connectors.signing.token_service import verify_client_signature_token
        from core.reports.docx_generator import build_informe_view_model

        payload, err = verify_client_signature_token(token)
        if err or not payload:
            return templates.TemplateResponse(
                request=request,
                name="client_sign_portal.html",
                context={"exp": None, "vm": None, "token": token, "error_msg": err, "already_signed": False, "just_signed": False},
                status_code=400,
            )
        exp = store.get(payload["expediente_id"])
        if not exp:
            return templates.TemplateResponse(
                request=request,
                name="client_sign_portal.html",
                context={"exp": None, "vm": None, "token": token, "error_msg": "Expediente no encontrado.", "already_signed": False, "just_signed": False},
                status_code=404,
            )
        vm = build_informe_view_model(exp, user_profile=store.get_user_profile())
        return templates.TemplateResponse(
            request=request,
            name="client_sign_portal.html",
            context={
                "exp": exp,
                "vm": vm,
                "token": token,
                "error_msg": None,
                "already_signed": exp.informe_tecnico.firma.status == "firmado_ambos",
                "just_signed": False,
            },
        )

    @app.get("/sign/{token}/download")
    async def client_sign_portal_download(token: str):
        from connectors.signing.token_service import verify_client_signature_token
        from core.reports.docx_generator import sync_informe_tecnico_docx

        payload, err = verify_client_signature_token(token)
        if err or not payload:
            raise HTTPException(status_code=400, detail=err or "Token inválido")
        exp = store.get(payload["expediente_id"])
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        doc_obj = sync_informe_tecnico_docx(exp, store=store, user_profile=store.get_user_profile())
        if not doc_obj.file_path or not Path(doc_obj.file_path).exists():
            raise HTTPException(status_code=404, detail="Documento no disponible")
        return FileResponse(
            doc_obj.file_path,
            filename=doc_obj.filename,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

    @app.post("/sign/{token}", response_class=HTMLResponse)
    async def client_sign_portal_post(
        request: Request,
        token: str,
        signer_name: str = Form(...),
        signer_id_doc: str = Form(...),
        signature_image_b64: str = Form(""),
    ):
        from connectors.signing.token_service import (
            compute_signature_verification_hash,
            verify_client_signature_token,
        )
        from core.models.expediente import ChatMessage, InformeTecnicoSignatureParty, utc_now_iso
        from core.reports.docx_generator import build_informe_view_model, sync_informe_tecnico_docx

        payload, err = verify_client_signature_token(token)
        if err or not payload:
            return templates.TemplateResponse(
                request=request,
                name="client_sign_portal.html",
                context={"exp": None, "vm": None, "token": token, "error_msg": err, "already_signed": False, "just_signed": False},
                status_code=400,
            )
        exp = store.get(payload["expediente_id"])
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")

        now_iso = utc_now_iso()
        doc_sha = payload.get("document_sha256") or exp.informe_tecnico.firma.document_sha256 or exp.informe_tecnico.docx_sha256 or ""
        ver_hash = compute_signature_verification_hash(
            expediente_id=exp.id,
            role="client",
            signer_name=signer_name,
            signer_id_doc=signer_id_doc,
            signed_at=now_iso,
            document_sha256=doc_sha,
        )
        exp.informe_tecnico.firma.client_signature = InformeTecnicoSignatureParty(
            role="client",
            signer_name=signer_name.strip(),
            signer_id_doc=signer_id_doc.strip().upper(),
            signer_email=payload.get("client_email"),
            signed_at=now_iso,
            signature_method="web_canvas_itsdangerous",
            signature_image_b64=signature_image_b64.strip() or None,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            document_sha256=doc_sha,
            verification_hash=ver_hash,
        )
        exp.informe_tecnico.firma.status = "firmado_ambos"

        # Regenerar el .docx definitivo con ambas firmas estampadas y congelar SHA-256
        final_doc = sync_informe_tecnico_docx(
            exp, store=store, user_profile=store.get_user_profile(), force_even_if_signed=True
        )
        exp.informe_tecnico.firma.signed_docx_doc_id = final_doc.id
        exp.informe_tecnico.firma.signed_docx_sha256 = final_doc.sha256
        exp.paquete_registro.acta_visita_firmada = True
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=(
                    f"Informe Técnico (.docx) firmado digitalmente por el cliente {signer_name.strip()} "
                    f"({signer_id_doc.strip().upper()}). Doble firma completada · Archivo final: {final_doc.filename} "
                    f"(SHA-256: {(final_doc.sha256 or '')[:12]}…)."
                ),
            )
        )
        store.save(exp)

        vm = build_informe_view_model(exp, user_profile=store.get_user_profile())
        return templates.TemplateResponse(
            request=request,
            name="client_sign_portal.html",
            context={
                "exp": exp,
                "vm": vm,
                "token": token,
                "error_msg": None,
                "already_signed": False,
                "just_signed": True,
            },
        )

    @app.get("/cases/{case_id}/reports/by-template/{template_id}")
    async def report_by_template(case_id: str, template_id: str, format: str = "html"):
        from core.reports import render_template_output

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        try:
            content, media_type, ext, tpl_def = render_template_output(
                exp, template_id, output_format=format
            )
        except KeyError:
            raise HTTPException(status_code=404, detail=f"Template '{template_id}' no encontrado en biblioteca")
        base_name = tpl_def.output_filename_pattern.format(expediente_id=exp.id)
        disposition = "attachment" if ext in (".pdf", ".md") else "inline"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'{disposition}; filename="{base_name}{ext}"'},
        )

    @app.get("/api/templates")
    async def api_template_library():
        return default_template_library.export_catalog_dict()

    @app.get("/api/cases/{case_id}/templates")
    async def api_case_templates(case_id: str):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return {
            "expediente_id": exp.id,
            "familia": exp.familia.value,
            "familia_label": exp.familia_label,
            "templates": [r.model_dump() for r in default_template_library.evaluate_for_case(exp)],
        }

    @app.get("/api/cases/{case_id}/signing/autofirma-intent")
    async def api_autofirma_intent(case_id: str):
        from connectors.signing import get_signing_provider
        from core.reports import render_icaen_dossier_html

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        provider = get_signing_provider("autofirma_local")
        draft_bytes = render_icaen_dossier_html(exp).encode("utf-8")
        payload = provider.request_signature(
            exp,
            pdf_bytes=draft_bytes,
            filename=f"CEE_{exp.id}.pdf",
        )
        return {
            "provider_id": payload.provider_id,
            "status": payload.status,
            "launch_url": payload.launch_url,
            "external_request_id": payload.external_request_id,
            "instructions": payload.instructions,
            "metadata": payload.metadata,
        }

    @app.post("/cases/{case_id}/hitl/confirm-fee", response_class=HTMLResponse)
    async def hitl_confirm_fee(request: Request, case_id: str):
        exp = orchestrator.hitl_confirm_fee(case_id)
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.post("/cases/{case_id}/payments/{codigo}/propose", response_class=HTMLResponse)
    async def propose_payment_endpoint(request: Request, case_id: str, codigo: str):
        exp = orchestrator.propose_payment_procedure(case_id, codigo=codigo)
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.post("/cases/{case_id}/payments/{tramite_id}/receipt", response_class=HTMLResponse)
    async def upload_payment_receipt_endpoint(
        request: Request,
        case_id: str,
        tramite_id: str,
        receipt_file: UploadFile = File(...),
    ):
        data = await receipt_file.read()
        _, exp = orchestrator.confirm_payment_with_receipt(
            case_id,
            tramite_id=tramite_id,
            filename=receipt_file.filename or "comprobante_pago.pdf",
            file_bytes=data,
        )
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.get("/api/cases/{case_id}/payments")
    async def api_case_payments(case_id: str):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return {
            "expediente_id": exp.id,
            "fee_amount_eur": exp.paquete_registro.fee_amount_eur,
            "fee_status": exp.paquete_registro.fee_status,
            "tramites_pago": [t.model_dump() for t in exp.tramites_pago],
        }

    @app.post("/cases/{case_id}/hitl/submit", response_class=HTMLResponse)
    async def hitl_submit(request: Request, case_id: str):
        _, exp, _ = orchestrator.hitl_submit_filing(case_id)
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.post("/cases/{case_id}/subsanacion", response_class=HTMLResponse)
    async def trigger_subsanacion(
        request: Request,
        case_id: str,
        reason: str = Form("Requerimiento ICAEN: aclarar discrepancia menor en documentación adjunta."),
    ):
        exp = orchestrator.trigger_subsanacion(case_id, reason=reason)
        return _render_workspace_oob(request, exp, active_tab="fases")

    @app.get("/cases/{case_id}/documents/{doc_id}/download")
    async def download_document(case_id: str, doc_id: str):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        for doc in exp.documentos:
            if doc.id == doc_id and doc.file_path and Path(doc.file_path).exists():
                return FileResponse(doc.file_path, filename=doc.filename)
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    return app


# Instancia global de la aplicación para uvicorn
app = create_app(enable_llm=True)
