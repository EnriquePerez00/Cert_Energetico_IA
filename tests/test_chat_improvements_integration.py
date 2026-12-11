"""Integration test: Verify chat improvements (A + B-Nivel 1 + B-Nivel 2)."""

from pathlib import Path
from fastapi.testclient import TestClient
from web.app import create_app
import time


def test_chat_improvements_integration() -> None:
    """
    Validar todas las mejoras implementadas:
    - A: Visibilidad (CSS azul + scroll robusto)
    - B-1: Latencia (threadpool)
    - B-2: Feedback (dos fases conceptuales)
    """
    tmp_path = Path(__file__).parent / ".tmp_chat_test"
    tmp_path.mkdir(exist_ok=True)

    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    # Test 1: Home page loads
    r = client.get("/")
    assert r.status_code == 200

    # Test 2: Check spinner CSS colors (new blue theme - Mejora A)
    css_res = client.get("/static/app.css")
    assert css_res.status_code == 200
    assert "#0ea5e9" in css_res.text  # Nuevo color azul cielo
    assert "#ecf0ff" in css_res.text  # Fondo azul pálido
    assert "height: 3px" in css_res.text  # Shimmer más grueso
    assert "scroll-margin-bottom: 100px" in css_res.text  # Scroll visible

    # Test 3: Check spinner HTML structure
    assert 'id="swarm-spinner"' in r.text
    assert 'class="processing-bubble"' in r.text
    assert 'class="progress-bar-shimmer"' in r.text
    assert 'class="typing-dots"' in r.text
    assert "processing-text" in r.text

    # Test 4: Check JS has robust scroll function (Mejora A)
    js_res = client.get("/static/app.js")
    assert js_res.status_code == 200
    assert "function scrollChatToBottomRobust()" in js_res.text
    assert "requestAnimationFrame" in js_res.text
    assert "scrollIntoView" in js_res.text

    # Test 5: Test chat endpoint with threadpool (Mejora B-1)
    exp_id = app.state.store.list_all()[0].id
    start = time.time()
    r_turn = client.post(
        f"/cases/{exp_id}/turn", data={"message": "Test message", "active_tab": "fases"}
    )
    elapsed = time.time() - start
    assert r_turn.status_code == 200
    # Con LLM deshabilitado y threadpool, debería ser rápido (< 2s)
    assert elapsed < 2.0

    # Test 6: Verify response contains spinner (Mejora B-2)
    assert "swarm-spinner" in r_turn.text
    assert "processing-bubble" in r_turn.text

    # Test 7: Check optimistic UI injection
    assert "function injectOptimisticUserMessage()" in js_res.text
    assert "htmx:configRequest" in js_res.text

