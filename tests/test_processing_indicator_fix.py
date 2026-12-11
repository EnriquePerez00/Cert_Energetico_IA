"""Test específico: Validar que el spinner se activa con la clase htmx-request."""

from pathlib import Path
from fastapi.testclient import TestClient
from web.app import create_app


def test_spinner_visibility_with_htmx_indicator() -> None:
    """
    Valida que:
    1. El spinner tiene la clase .htmx-indicator
    2. El CSS tiene las reglas para mostrar el spinner cuando htmx-request está activo
    3. El JS fuerza la visibilidad manualmente
    """
    tmp_path = Path(__file__).parent / ".tmp_spinner_test"
    tmp_path.mkdir(exist_ok=True)

    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    # 1. Validar que el spinner existe en el HTML
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    
    # Spinner tiene id correcto
    assert 'id="swarm-spinner"' in html
    # Spinner tiene clase htmx-indicator (para que HTMX lo gestione)
    assert 'class="htmx-indicator flex justify-start"' in html
    
    # 2. Validar que el CSS tiene las reglas correctas
    css_res = client.get("/static/app.css")
    assert css_res.status_code == 200
    css_text = css_res.text
    
    # Regla CSS nativa: cuando HTMX añade htmx-request al spinner
    assert "#swarm-spinner.htmx-request" in css_text
    assert "display: flex !important;" in css_text
    
    # Fallback: si un ancestro tiene htmx-request
    assert ".htmx-request #swarm-spinner" in css_text
    
    # 3. Validar que el JS fuerza la visibilidad
    js_res = client.get("/static/app.js")
    assert js_res.status_code == 200
    js_text = js_res.text
    
    # En htmx:configRequest: fuerza display flex
    assert 'spinner.style.display = "flex"' in js_text
    
    # En caso de error: oculta el spinner
    assert 'spinner.style.display = "none"' in js_text
    
    # Llama a getElementById para obtener el spinner
    assert 'document.getElementById("swarm-spinner")' in js_text


def test_spinner_colors_and_animations() -> None:
    """
    Valida que el spinner tiene los estilos visuales correctos:
    - Colores azul cielo (#0ea5e9)
    - Fondo azul pálido (#ecf0ff)
    - Animaciones typing-bounce y shimmer-move
    """
    tmp_path = Path(__file__).parent / ".tmp_spinner_colors_test"
    tmp_path.mkdir(exist_ok=True)

    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    css_res = client.get("/static/app.css")
    assert css_res.status_code == 200
    css_text = css_res.text

    # Colores azul cielo
    assert "#0ea5e9" in css_text  # Puntos y texto
    assert "#ecf0ff" in css_text  # Fondo burbuja
    
    # Borde azul cielo
    assert "border: 1.5px solid #0ea5e9" in css_text
    
    # Animaciones
    assert "@keyframes typing-bounce" in css_text
    assert "@keyframes shimmer-move" in css_text
    assert "animation: typing-bounce 1.2s infinite ease-in-out" in css_text
    assert "animation: shimmer-move 1.5s infinite linear" in css_text
    
    # Altura del shimmer mejorada
    assert "height: 3px" in css_text


def test_hx_indicator_attribute() -> None:
    """
    Valida que el formulario de chat usa correctamente hx-indicator.
    """
    tmp_path = Path(__file__).parent / ".tmp_hx_indicator_test"
    tmp_path.mkdir(exist_ok=True)

    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    
    # El form apunta al spinner con hx-indicator
    assert 'hx-indicator="#swarm-spinner"' in html
    
    # El form tiene POST a /turn
    assert 'hx-post="/cases/' in html
    assert '/turn"' in html
    
    # El target es el chat-panel
    assert 'hx-target="#chat-panel"' in html
