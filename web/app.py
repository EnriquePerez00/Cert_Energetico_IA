"""Aplicación FastAPI Split-View para Cert_Energetico_IA (MVP v0.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.models.expediente import EstadoExpediente, Expediente
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent


BASE_WEB_DIR = Path(__file__).resolve().parent


def create_app(
    data_dir: Optional[str | Path] = None,
    enable_llm: bool = True,
) -> FastAPI:
    from core.llm.gemini_client import GeminiClient

    app = FastAPI(title="Cert_Energetico_IA — MVP v0.1")
    app.mount("/static", StaticFiles(directory=str(BASE_WEB_DIR / "static")), name="static")
    templates = Jinja2Templates(directory=str(BASE_WEB_DIR / "templates"))

    store = SQLiteCaseStore(data_dir=data_dir)
    llm = GeminiClient(enable_llm=enable_llm)
    orchestrator = CaseOrchestratorAgent(store=store, llm_client=llm)

    app.state.store = store
    app.state.orchestrator = orchestrator
    app.state.llm = llm

    def _status_badge_class(estado: EstadoExpediente) -> str:
        mapping = {
            EstadoExpediente.RECOPILACION_DOCUMENTAL: "bg-amber-100 text-amber-800 border-amber-200",
            EstadoExpediente.PENDIENTE_REVISION_TECNICA: "bg-blue-100 text-blue-800 border-blue-200",
            EstadoExpediente.LISTO_PARA_REGISTRO: "bg-emerald-100 text-emerald-800 border-emerald-200",
            EstadoExpediente.EN_TRAMITACION_ICAEN: "bg-indigo-100 text-indigo-800 border-indigo-200",
            EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA: "bg-green-100 text-green-900 border-green-300",
            EstadoExpediente.REQUIERE_SUBSANACION: "bg-rose-100 text-rose-800 border-rose-200",
        }
        return mapping.get(estado, "bg-slate-100 text-slate-800 border-slate-200")

    templates.env.globals["status_badge_class"] = _status_badge_class

    def _ensure_initial_case() -> Expediente:
        cases = store.list_all()
        if cases:
            return cases[0]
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
    ) -> HTMLResponse:
        cases = store.list_all()
        ctx = {
            "request": request,
            "cases": cases,
            "active_case": active_case,
            "active_tab": active_tab,
            "llm_enabled": llm.enabled,
            "oob": True,
        }
        chat_html = templates.get_template("partials/chat_panel.html").render(ctx)
        list_html = templates.get_template("partials/case_list.html").render(ctx)
        detail_html = templates.get_template("partials/case_detail.html").render(ctx)
        return HTMLResponse(content=f"{chat_html}\n{list_html}\n{detail_html}")

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request, case_id: Optional[str] = None, tab: str = "fases"):
        cases = store.list_all()
        active_case = store.get(case_id) if case_id else None
        if active_case is None:
            active_case = _ensure_initial_case()
            cases = store.list_all()
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "cases": cases,
                "active_case": active_case,
                "active_tab": tab,
                "llm_enabled": llm.enabled,
                "oob": False,
            },
        )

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
            return _render_workspace_oob(request, exp, active_tab="fases")
        return RedirectResponse(url=f"/?case_id={exp.id}", status_code=303)

    @app.get("/cases/{case_id}/select", response_class=HTMLResponse)
    async def select_case(request: Request, case_id: str, tab: str = "fases"):
        exp = store.get(case_id)
        if not exp:
            raise HTTPException(status_code=404, detail="Expediente no encontrado")
        return _render_workspace_oob(request, exp, active_tab=tab)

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
        return _render_workspace_oob(request, exp, active_tab="normativa")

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

    @app.get("/api/model-routing")
    async def api_model_routing():
        return {
            "llm_enabled": llm.enabled,
            "agents": llm.router.get_routing_matrix(),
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

    return app


app = create_app()
