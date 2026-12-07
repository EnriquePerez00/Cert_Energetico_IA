"""Aplicación FastAPI Split-View para Cert_Energetico_IA (MVP v0.1)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile

logger = logging.getLogger("cert_energetico_ia.web")
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.models.expediente import EstadoExpediente, Expediente
from core.models.user_profile import PerfilUsuario
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.context_router import build_case_context
from core.swarm.orchestrator import CaseOrchestratorAgent


BASE_WEB_DIR = Path(__file__).resolve().parent


def create_app(
    data_dir: Optional[str | Path] = None,
    enable_llm: bool = True,
) -> FastAPI:
    from core.llm.gemini_client import GeminiClient

    store = SQLiteCaseStore(data_dir=data_dir)
    llm = GeminiClient(enable_llm=enable_llm)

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

    @app.get("/user-profile", response_class=HTMLResponse)
    async def get_user_profile_endpoint(request: Request):
        profile = store.get_user_profile()
        return templates.TemplateResponse(
            request=request,
            name="partials/user_profile_form.html",
            context={"profile": profile, "saved": False},
        )

    @app.post("/user-profile", response_class=HTMLResponse)
    async def save_user_profile_endpoint(
        request: Request,
        nombre: str = Form(""),
        apellidos: str = Form(""),
        numero_colegiado: str = Form(""),
        nif: str = Form(""),
        factura_empresa: Optional[str] = Form(None),
        razon_social: Optional[str] = Form(""),
        cif: Optional[str] = Form(""),
        domicilio_social: Optional[str] = Form(""),
        codigo_postal: Optional[str] = Form(""),
        municipio_fiscal: Optional[str] = Form(""),
        provincia_fiscal: Optional[str] = Form(""),
        iban: Optional[str] = Form(""),
        email_facturacion: Optional[str] = Form(""),
        telefono: Optional[str] = Form(""),
        dir3_organo_gestor: Optional[str] = Form(""),
        dir3_unidad_tramitadora: Optional[str] = Form(""),
        dir3_oficina_contable: Optional[str] = Form(""),
    ):
        is_empresa = bool(factura_empresa and factura_empresa.lower() in ("true", "1", "on", "yes"))
        profile = PerfilUsuario(
            nombre=nombre.strip(),
            apellidos=apellidos.strip(),
            numero_colegiado=numero_colegiado.strip(),
            nif=nif.strip().upper(),
            factura_empresa=is_empresa,
            razon_social=razon_social.strip() if razon_social else "",
            cif=cif.strip().upper() if cif else "",
            domicilio_social=domicilio_social.strip() if domicilio_social else "",
            codigo_postal=codigo_postal.strip() if codigo_postal else "",
            municipio_fiscal=municipio_fiscal.strip() if municipio_fiscal else "",
            provincia_fiscal=provincia_fiscal.strip() if provincia_fiscal else "",
            iban=iban.strip().upper().replace(" ", "") if iban else "",
            email_facturacion=email_facturacion.strip() if email_facturacion else "",
            telefono=telefono.strip() if telefono else "",
            dir3_organo_gestor=dir3_organo_gestor.strip().upper() if dir3_organo_gestor else "",
            dir3_unidad_tramitadora=dir3_unidad_tramitadora.strip().upper() if dir3_unidad_tramitadora else "",
            dir3_oficina_contable=dir3_oficina_contable.strip().upper() if dir3_oficina_contable else "",
        )
        saved = store.save_user_profile(profile)
        return templates.TemplateResponse(
            request=request,
            name="partials/user_profile_form.html",
            context={"profile": saved, "saved": True},
        )

    @app.get("/api/user-profile")
    async def api_get_user_profile():
        return store.get_user_profile().model_dump()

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
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")

        uploads: list[tuple[str, bytes, str]] = []
        for f in files:
            if f and f.filename:
                data = await f.read()
                uploads.append((f.filename, data, f.content_type or "application/octet-stream"))

        orchestrator.handle_turn(case_id, user_message=message.strip(), uploads=uploads)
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
    async def report_acta_visita(case_id: str, format: str = "md"):
        from core.reports import render_template_output

        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        content, media_type, ext, tpl_def = render_template_output(
            exp, "TPL_ACTA_VISITA", output_format=format
        )
        base_name = tpl_def.output_filename_pattern.format(expediente_id=exp.id)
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

    @app.get("/api/cases")
    async def api_list_cases():
        return [c.model_dump() for c in store.list_all()]

    @app.get("/api/cases/{case_id}")
    async def api_get_case(case_id: str):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return exp.model_dump()

    @app.get("/api/cases/{case_id}/context")
    async def api_get_case_context(case_id: str, trigger_event: str = "selected"):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        ctx = build_case_context(exp, trigger_event=trigger_event)
        return {
            **ctx.model_dump(),
            "prompt_text": ctx.to_prompt_text(),
        }

    @app.get("/api/model-routing")
    async def api_model_routing():
        summary = llm.router.get_discovery_summary()
        return {
            "llm_enabled": llm.enabled,
            "provider": llm.provider,
            **summary,
        }

    @app.post("/api/model-routing/refresh")
    async def api_model_routing_refresh():
        discovered = llm.refresh_available_models() if llm.enabled else []
        summary = llm.router.get_discovery_summary()
        return {
            "llm_enabled": llm.enabled,
            "provider": llm.provider,
            "refreshed_count": len(discovered),
            **summary,
        }

    @app.get("/api/aggregator-tools")
    async def api_aggregator_tools():
        return {
            "agent": orchestrator.document_agent.name,
            "tools": orchestrator.document_agent.tools_manifest,
        }

    @app.get("/api/cases/{case_id}/documents")
    async def api_list_case_documents(case_id: str):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return {
            "expediente_id": exp.id,
            "documents": orchestrator.document_agent.list_case_documents(exp),
        }

    @app.get("/api/knowledge-graph/stats")
    async def api_kg_stats():
        return store.kg.get_graph_stats()

    @app.get("/api/knowledge-graph/modules")
    async def api_kg_modules():
        return {"modules": store.kg.list_modules()}

    @app.get("/api/knowledge-graph/modules/{module_code}")
    async def api_kg_module_detail(module_code: str):
        mod = store.kg.get_module(module_code)
        if not mod:
            raise HTTPException(status_code=404, detail=f"Módulo {module_code} no encontrado")
        return mod

    @app.get("/api/knowledge-graph/typologies")
    async def api_kg_typologies():
        return {"typologies": store.kg.list_typologies()}

    @app.get("/api/knowledge-graph/typologies/{typology_code}/subgraph")
    async def api_kg_typology_subgraph(typology_code: str):
        return store.kg.query_subgraph_for_typology(typology_code)

    @app.get("/api/cases/{case_id}/knowledge-graph")
    async def api_case_knowledge_graph(case_id: str):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        modulos, bloqueos = store.kg.evaluate_expediente_knowledge_graph(exp)
        store.save(exp)
        return {
            "expediente_id": exp.id,
            "familia": exp.familia.value,
            "tipologia_edificatoria": exp.tipologia_edificatoria.value,
            "tipologia_label": exp.tipologia_label,
            "modulos_actuacion": [m.model_dump() for m in modulos],
            "bloqueos_secuenciales": [b.model_dump() for b in bloqueos],
            "subgraph": store.kg.query_subgraph_for_typology(exp.tipologia_edificatoria),
        }

    @app.get("/api/ce3x/status")
    async def api_ce3x_engine_status():
        from core.ce3x.manager import get_default_ce3x_manager

        return get_default_ce3x_manager().get_status()

    @app.post("/api/ce3x/calculate")
    async def api_ce3x_calculate(request: Request):
        import asyncio

        from core.ce3x.engine import compile_ce3x_payload_core
        from core.ce3x.manager import Ce3xBufferFullError, get_default_ce3x_manager

        body = await request.json()
        cadastral_data = body.get("cadastral_data") or {}
        hvac_systems = body.get("hvac_systems") or []
        useful_area = float(body.get("useful_area") or 80.0)
        envelope_overrides = body.get("envelope_overrides")
        catalogacion = bool(body.get("catalogacion_patrimonial", False))
        engine_mode = body.get("engine_mode", "auto")

        payload, _ = compile_ce3x_payload_core(
            cadastral_data=cadastral_data,
            hvac_systems=hvac_systems,
            useful_area=useful_area,
            envelope_overrides=envelope_overrides,
            catalogacion_patrimonial=catalogacion,
        )
        manager = get_default_ce3x_manager()
        try:
            future = manager.submit(payload, engine_mode=engine_mode)
        except Ce3xBufferFullError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        result = await asyncio.wrap_future(future)
        return {
            "result": result.model_dump(mode="json"),
            "engine_status": manager.get_status(),
        }

    # ============ AUTH ROUTES ============
    
    @app.post("/auth/register")
    async def register(request: Request):
        """Registra un nuevo usuario."""
        try:
            data = await request.json()
            email = data.get("email", "").strip()
            password = data.get("password", "").strip()
            
            if not email or not password:
                raise HTTPException(status_code=400, detail="Email y password requeridos")
            
            user = store.auth.create_user(email=email, password=password)
            if not user:
                raise HTTPException(status_code=400, detail="Email ya existe o error en registro")
            
            return {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "message": "Usuario registrado exitosamente"
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.post("/auth/login")
    async def login(request: Request, response: Response):
        """Login y crear sesión."""
        try:
            data = await request.json()
            email = data.get("email", "").strip()
            password = data.get("password", "").strip()
            
            if not email or not password:
                raise HTTPException(status_code=400, detail="Email y password requeridos")
            
            user = store.auth.verify_credentials(email=email, password=password)
            if not user:
                raise HTTPException(status_code=401, detail="Credenciales inválidas")
            
            session = store.auth.create_session(user.id)
            if not session:
                raise HTTPException(status_code=500, detail="Error creando sesión")
            
            # Set session cookie
            response.set_cookie(
                key="session_id",
                value=session.id,
                httponly=True,
                secure=False,
                samesite="lax",
                max_age=86400,
            )
            
            return {
                "user": {
                    "id": user.id,
                    "email": user.email,
                    "role": user.role,
                },
                "session": {
                    "id": session.id,
                    "created_at": session.created_at,
                    "expires_at": session.expires_at,
                },
                "message": "Login exitoso"
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.post("/auth/logout")
    async def logout(request: Request, response: Response):
        """Logout y revocar sesión."""
        try:
            session_id = request.cookies.get("session_id")
            if session_id:
                store.auth.revoke_session(session_id)
            
            response.delete_cookie("session_id")
            return {"message": "Logout exitoso"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/current-user")
    async def get_current_user(request: Request):
        """Obtener usuario actual."""
        try:
            session_id = request.cookies.get("session_id")
            if not session_id:
                raise HTTPException(status_code=401, detail="No autenticado")
            
            user = store.auth.get_user_by_session(session_id)
            if not user:
                raise HTTPException(status_code=401, detail="Sesión inválida")
            
            return {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "created_at": user.created_at,
                "last_login_at": user.last_login_at,
            }
        except HTTPException:
            raise
        except Exception as e:
    
    # ============ KPI DASHBOARD ROUTES ============
    
    @app.get("/admin/kpis")
    async def admin_kpis(request: Request):
        """Dashboard KPI global (admin-only)."""
        try:
            session_id = request.cookies.get("session_id")
            if not session_id:
                raise HTTPException(status_code=401, detail="No autenticado")
            
            user = store.auth.get_user_by_session(session_id)
            if not user or user.role != "admin":
                raise HTTPException(status_code=403, detail="Acceso denegado: solo admin")
            
            summary = store.telemetry.global_summary()
            return {
                "timestamp": utc_now_iso(),
                "global_summary": summary,
                "kpis_by_user": store.telemetry.kpis_by_user(),
                "kpis_by_agent": store.telemetry.kpis_by_agent(),
                "kpis_by_model": store.telemetry.kpis_by_model(),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/admin/kpis/by-user")
    async def admin_kpis_by_user(request: Request):
        """KPIs agregados por usuario (admin-only)."""
        try:
            session_id = request.cookies.get("session_id")
            if not session_id:
                raise HTTPException(status_code=401, detail="No autenticado")
            
            user = store.auth.get_user_by_session(session_id)
            if not user or user.role != "admin":
                raise HTTPException(status_code=403, detail="Acceso denegado: solo admin")
            
            kpis = store.telemetry.kpis_by_user()
            return {"timestamp": utc_now_iso(), "kpis_by_user": kpis}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/admin/kpis/by-agent")
    async def admin_kpis_by_agent(request: Request):
        """KPIs agregados por agente (admin-only)."""
        try:
            session_id = request.cookies.get("session_id")
            if not session_id:
                raise HTTPException(status_code=401, detail="No autenticado")
            
            user = store.auth.get_user_by_session(session_id)
            if not user or user.role != "admin":
                raise HTTPException(status_code=403, detail="Acceso denegado: solo admin")
            
            kpis = store.telemetry.kpis_by_agent()
            return {"timestamp": utc_now_iso(), "kpis_by_agent": kpis}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/admin/kpis/by-model")
    async def admin_kpis_by_model(request: Request):
        """KPIs agregados por modelo (admin-only)."""
        try:
            session_id = request.cookies.get("session_id")
            if not session_id:
                raise HTTPException(status_code=401, detail="No autenticado")
            
            user = store.auth.get_user_by_session(session_id)
            if not user or user.role != "admin":
                raise HTTPException(status_code=403, detail="Acceso denegado: solo admin")
            
            kpis = store.telemetry.kpis_by_model()
            return {"timestamp": utc_now_iso(), "kpis_by_model": kpis}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    return app

            raise HTTPException(status_code=500, detail=str(e))



app = create_app()
