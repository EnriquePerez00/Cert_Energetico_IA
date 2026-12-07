"""Tests unitarios aislados de GeminiClient/LLMClient contra LiteLLM mockeado."""

from __future__ import annotations

import json

import httpx

from core.llm.gemini_client import GeminiClient, _strip_json_fences


def _mock_client(handler) -> GeminiClient:
    client = GeminiClient(
        api_key="test-litellm-key",
        base_url="http://localhost:6655",
        enable_llm=True,
    )
    client._http = httpx.Client(
        base_url=client.base_url,
        headers={"Authorization": "Bearer test-litellm-key"},
        transport=httpx.MockTransport(handler),
    )
    return client


def test_strip_json_fences():
    assert _strip_json_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert _strip_json_fences('```\n{"b": 2}\n```') == '{"b": 2}'
    assert _strip_json_fences('{"c": 3}') == '{"c": 3}'


def test_effective_max_tokens_thinking_models():
    assert GeminiClient._effective_max_tokens("gemini-3.5-flash", 300) == 1024
    assert GeminiClient._effective_max_tokens("gpt-5", 200) == 1024
    assert GeminiClient._effective_max_tokens("gemini-3.1-flash-lite", 300) == 300
    assert GeminiClient._effective_max_tokens("gpt-4.1-mini", 400) == 400


def test_litellm_generate_text_and_list_models():
    captured_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gemini-3.1-flash-lite"}, {"id": "gpt-4.1-mini"}]})
        body = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(body)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '```json\n{"municipio": "Bilbao"}\n```'}}]},
        )

    client = _mock_client(handler)
    assert client.list_available_models() == ["gemini-3.1-flash-lite", "gpt-4.1-mini"]

    facts = client.extract_chat_facts_json("Quiero un CEE para un piso en Bilbao")
    assert facts == {"municipio": "Bilbao"}
    assert captured_bodies[0]["model"] == "gemini-3.8-flash"
    assert captured_bodies[0]["response_format"] == {"type": "json_object"}

    # Tras refresh_available_models(), el router se adapta a los modelos reales del proxy
    client.refresh_available_models()
    facts2 = client.extract_chat_facts_json("Quiero un CEE para un piso en Bilbao")
    assert facts2 == {"municipio": "Bilbao"}
    assert captured_bodies[1]["model"] == "gpt-4.1-mini"


def test_litellm_multimodal_extract_document_json_and_error_degradation():
    def ok_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "gemini-3.8-flash"
        assert body["max_tokens"] >= 1024
        parts = body["messages"][0]["content"]
        assert parts[1]["type"] == "image_url"
        assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"doc_type": "foto_placa_caldera_acs", "sistema_acs": "Caldera Junkers"}'}}]},
        )

    client_ok = _mock_client(ok_handler)
    res = client_ok.extract_document_json(
        "placa.jpg",
        "image/jpeg",
        b"\xff\xd8\xff\xe0fakejpeg",
        doc_type_hint="foto_placa_caldera_acs",
    )
    assert res is not None
    assert res["doc_type"] == "foto_placa_caldera_acs"

    def err_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limit"})

    client_err = _mock_client(err_handler)
    assert client_err.generate_text("sys", "usr") is None
    assert client_err.extract_document_json("a.jpg", "image/jpeg", b"123") is None
