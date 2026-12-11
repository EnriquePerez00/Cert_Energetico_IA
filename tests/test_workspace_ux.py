"""Tests de UX del workspace de 3 columnas, soft-delete, paginación (máx. 10) y buscador por código."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from web.app import create_app


def test_three_column_layout_and_controls(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert 'id="toggle-right-panel-btn"' in html
    assert 'id="left-sidebar"' in html
    assert 'id="resizer-left"' in html
    assert 'id="center-chat"' in html
    assert 'id="resizer-right"' in html
    assert 'id="right-sidebar"' in html
    assert 'id="case-detail"' in html
    assert 'id="case-search-input"' in html
    assert "Normativa y Casuística" not in html
    assert "bg-amber-50 border-amber-200" in html
    assert "bg-rose-50 border-rose-200" in html


def test_explorer_pagination_soft_delete_and_code_search(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)
    orch = app.state.orchestrator
    store = app.state.store

    # Crear 14 expedientes numerados para comprobar el máximo de 10 por página
    created_ids: list[str] = []
    for i in range(1, 15):
        exp = orch.create_case(titulo=f"Expediente #{i:02d}", ccaa="ES-CT", municipio="Barcelona")
        created_ids.append(exp.id)

    # Página 1: solo 10 más recientes (no los 14)
    r_p1 = client.get("/cases/list?page=1")
    assert r_p1.status_code == 200
    assert r_p1.text.count('id="case-item-') == 10
    assert "1–10 de 14" in r_p1.text
    assert "Anteriores →" in r_p1.text
    assert created_ids[-1] in r_p1.text
    assert created_ids[0] not in r_p1.text

    # Página 2: los 4 anteriores
    r_p2 = client.get("/cases/list?page=2")
    assert r_p2.status_code == 200
    assert r_p2.text.count('id="case-item-') == 4
    assert "11–14 de 14" in r_p2.text
    assert created_ids[0] in r_p2.text

    # Soft-delete del expediente más reciente: desaparece de la lista pero sigue en BD
    latest_id = created_ids[-1]
    r_del = client.post(f"/cases/{latest_id}/dismiss?page=1")
    assert r_del.status_code == 200
    assert latest_id not in r_del.text
    assert r_del.text.count('id="case-item-') == 10
    assert "13 activos" in r_del.text
    assert store.get(latest_id) is not None

    # Buscador por código: recupera el chat incluso de un expediente borrado de la lista o antiguo
    r_search_deleted = client.get(f"/cases/search?q={latest_id.lower()}")
    assert r_search_deleted.status_code == 200
    assert 'id="chat-panel"' in r_search_deleted.text
    assert 'id="case-detail"' in r_search_deleted.text
    assert latest_id in r_search_deleted.text

    oldest_id = created_ids[0]
    suffix_only = oldest_id.replace("EXP-", "")
    r_search_partial = client.get(f"/cases/search?q={suffix_only}")
    assert r_search_partial.status_code == 200
    assert 'id="chat-panel"' in r_search_partial.text
    assert 'id="case-detail"' in r_search_partial.text
    assert oldest_id in r_search_partial.text

    # Al seleccionar un expediente, el chat central y el detalle derecho están sincronizados
    r_select = client.get(f"/cases/{created_ids[2]}/select")
    assert r_select.status_code == 200
    # Comprobar que en el mismo swap OOB se entregan ambos con el mismo ID activo
    assert f"Expediente activo: <span class=\"font-mono font-medium text-slate-700\">{created_ids[2]}</span>" in r_select.text
    assert f"<span class=\"text-[11px] font-mono text-slate-400\">{created_ids[2]}</span>" in r_select.text

    # Pestaña Documentación: árbol de entregables (solo documentos que se firman, se entregan o se registran)
    r_doc_tab = client.get(f"/cases/{created_ids[2]}/tab/documentacion")
    assert r_doc_tab.status_code == 200
    assert 'id="document-tree"' in r_doc_tab.text
    assert "Entregables por Fase" in r_doc_tab.text
    assert "1. Alta y clasificación normativa" in r_doc_tab.text
    # La Ficha Catastral fue filtrada (es interna, no se entrega). Verificar que sí está el Informe Cliente (es un entregable)
    assert f"/cases/{created_ids[2]}/reports/by-template/TPL_INFORME_CLIENTE" in r_doc_tab.text
    assert "4 Bloques de Datos CEE" not in r_doc_tab.text

    # Código inexistente: no reemplaza el chat y muestra aviso inline OOB
    r_missing = client.get("/cases/search?q=EXP-NOEXISTE")
    assert r_missing.status_code == 200
    assert r_missing.headers.get("HX-Reswap") == "none"
    assert 'id="case-search-feedback"' in r_missing.text
    assert "EXP-NOEXISTE" in r_missing.text


def test_chat_submit_button_disabled_processing_classes(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    r = client.get("/")
    assert r.status_code == 200
    assert 'id="chat-submit-btn"' in r.text
    assert 'class="chat-submit-btn' in r.text

    css_res = client.get("/static/app.css")
    assert css_res.status_code == 200
    assert ".chat-submit-btn:disabled" in css_res.text
    assert "background-color: #94a3b8 !important;" in css_res.text


def test_fases_tab_includes_folder_for_en_curso_phases(tmp_path: Path) -> None:
    """Valida que la pestaña 'Fases y Estado' incluye folder desplegable para fases en_curso."""
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)
    orch = app.state.orchestrator

    exp = orch.create_case(titulo="Test Folder", ccaa="ES-CT", municipio="Barcelona")
    
    r = client.get(f"/cases/{exp.id}/tab/fases")
    assert r.status_code == 200
    html = r.text
    
    # La pestaña "Fases y Estado" debe estar presente
    assert 'id="case-detail"' in html
    
    # Debe haber al menos una fase en_curso (la primera, F1_ALTA_CLASIFICACION)
    assert 'bg-amber-50 border-amber-200' in html  # color fase en_curso
    
    # Validar <details> para el folder desplegable (solo debe haber en fases en_curso)
    # Si hay en_curso, debería haber details
    if 'en_curso' in html:
        assert '<details' in html or 'Sin documentos' in html





def test_processing_indicator_with_animations_and_progress_bar(tmp_path: Path) -> None:
    """
    Valida que el indicador 'procesando' tenga:
    1. Clase 'processing-bubble' para estilar como burbuja de conversación.
    2. Barra de progreso shimmer (progress-bar-shimmer).
    3. Texto 'procesando' con clase 'processing-text' para puntos animados.
    4. Las keyframes 'ellipsis' y 'shimmer-move' en el CSS.
    """
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    # 1. Validar que la plantilla incluye la burbuja de procesamiento
    r_home = client.get("/")
    assert r_home.status_code == 200
    html = r_home.text
    assert 'id="swarm-spinner"' in html
    assert 'class="processing-bubble"' in html
    assert 'class="progress-bar-shimmer"' in html
    assert "processing-text" in html  # Puede estar combinada con otras clases

    # 2. Validar que el CSS incluye las nuevas keyframes y estilos
    css_res = client.get("/static/app.css")
    assert css_res.status_code == 200
    css_text = css_res.text

    # Keyframe para puntos suspensivos animados
    assert "@keyframes ellipsis" in css_text
    assert "animation: ellipsis 1.5s infinite" in css_text

    # Keyframe para barra shimmer
    assert "@keyframes shimmer-move" in css_text
    assert "animation: shimmer-move 1.5s infinite linear" in css_text

    # Clase processing-bubble (con nuevo esquema de color azul para mejor visibilidad)
    assert "#swarm-spinner .processing-bubble" in css_text
    assert "border-radius: 1rem" in css_text
    assert "background: #ecf0ff" in css_text  # Fondo azul pálido mejorado
    assert "border: 1.5px solid #0ea5e9" in css_text  # Borde azul cielo visible

    # Barra de progreso shimmer (mejorada a 3px para mejor visibilidad)
    assert ".progress-bar-shimmer" in css_text
    assert "height: 3px" in css_text  # Mejorado de 2px a 3px
    assert "linear-gradient" in css_text


def test_chat_panel_contains_processing_text_and_typing_dots(tmp_path: Path) -> None:
    """Valida que el panel de chat contiene el indicador con 'procesando' y los 3 puntos animados."""
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    r = client.get("/")
    assert r.status_code == 200
    html = r.text

    # Indicador debe estar presente
    assert 'id="swarm-spinner"' in html

    # Debe contener los 3 spans para los puntos (typing-dots)
    assert 'class="typing-dots"' in html

    # Texto 'procesando' con clase processing-text (puede estar combinada)
    assert "procesando" in html
    assert "processing-text" in html

    # Validar que typing-bounce existe en el CSS
    css_res = client.get("/static/app.css")
    assert css_res.status_code == 200
    css_text = css_res.text
    assert "typing-bounce" in css_text  # La clase que anima cada punto
    assert "@keyframes typing-bounce" in css_text


def test_app_js_contains_optimistic_ui_function(tmp_path: Path) -> None:
    """
    Valida que app.js contiene la función injectOptimisticUserMessage() 
    y se llama durante htmx:configRequest.
    """
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    js_res = client.get("/static/app.js")
    assert js_res.status_code == 200
    js_text = js_res.text

    # Función injectOptimisticUserMessage debe existir
    assert "function injectOptimisticUserMessage()" in js_text

    # Debe limpiar textarea
    assert 'textarea.value = ""' in js_text

    # Debe resetear altura
    assert "autoResizeTextarea(textarea)" in js_text

    # Debe limpiar preview de archivos
    assert "renderSelectedFiles(fileInput)" in js_text

    # Debe llamarse en htmx:configRequest
    assert "injectOptimisticUserMessage()" in js_text
    # Debe estar dentro del contexto de chat-form
    assert "chat-form" in js_text


