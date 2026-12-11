"""Cliente LLM unificado vía proxy local LiteLLM (OpenAI-compatible) con fallback a google-genai y modo determinista."""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

from core.llm.model_router import ModelRouter

load_dotenv()

_THINKING_MODEL_PREFIXES = (
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gpt-5",
    "gpt-6",
)


def _normalize_litellm_base_url(raw_url: str) -> str:
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/v1"):
        return url
    if url.endswith("/litellm") or url.endswith("/openai"):
        return f"{url}/v1"
    return f"{url}/litellm/v1"


def _strip_json_fences(raw: str) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return cleaned
    # 1. Extraer contenido de un bloque ```json ... ``` o ``` ... ``` incluso si viene precedido de texto
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, flags=re.IGNORECASE)
    if fenced:
        cleaned = fenced.group(1).strip()
    # 2. Si aún queda texto conversacional antes/después del objeto JSON, aislar el primer '{' hasta el último '}'
    if cleaned and not cleaned.startswith("{"):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1].strip()
    return cleaned


class GeminiClient:
    """Wrapper seguro para llamadas LLM (texto + multimodal) con enrutamiento por agente.

    Prioridad de proveedor:
      1. Proxy local LiteLLM (`LITELLM_BASE_URL` + `LITELLM_API_KEY`) vía API OpenAI-compatible.
      2. SDK `google-genai` directo (`GEMINI_API_KEY`) como respaldo legacy.
      3. Si no hay credenciales o `enable_llm=False`, devuelve `None` para que los agentes usen
         su lógica determinista/fallback (coste $0).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        enable_llm: bool = True,
        router: Optional[ModelRouter] = None,
        base_url: Optional[str] = None,
        timeout_s: float = 40.0,
        telemetry_callback: Optional[callable] = None,
    ) -> None:
        self.router = router or ModelRouter()
        self.model = model or os.getenv("LLM_DEFAULT_MODEL", "").strip() or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        self.timeout_s = timeout_s
        self.provider = "disabled"
        self._client = None
        self._http: Optional[httpx.Client] = None
        self.telemetry_callback = telemetry_callback  # Callback para registrar uso (best-effort)

        # En ejecución de pytest, evitar llamadas reales a red salvo que se pasen credenciales explícitas o ALLOW_LLM_IN_TESTS=1
        in_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
        explicit_creds = api_key is not None or base_url is not None
        allow_in_tests = os.getenv("ALLOW_LLM_IN_TESTS", "0").strip().lower() in ("1", "true", "yes")
        if in_pytest and not explicit_creds and not allow_in_tests:
            self.api_key = ""
            self.base_url = ""
            self.enabled = False
            return

        litellm_key = (api_key if api_key is not None else os.getenv("LITELLM_API_KEY", "")).strip()
        litellm_url_raw = (base_url if base_url is not None else os.getenv("LITELLM_BASE_URL", "")).strip()
        gemini_key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()

        if enable_llm and litellm_key and litellm_url_raw:
            self.api_key = litellm_key
            self.base_url = _normalize_litellm_base_url(litellm_url_raw)
            self.provider = "litellm"
            self.enabled = True
            self._http = httpx.Client(
                base_url=self.base_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=self.timeout_s,
            )
            return

        self.api_key = gemini_key
        self.base_url = ""
        self.enabled = bool(enable_llm and self.api_key)
        if self.enabled:
            try:
                from google import genai  # type: ignore

                self._client = genai.Client(api_key=self.api_key)
                self.provider = "google_genai"
            except Exception:
                self.enabled = False
                self._client = None

    def _resolve_target_model(
        self,
        *,
        model: Optional[str] = None,
        agent_name: Optional[str] = None,
        complex_context: bool = False,
    ) -> str:
        target_model = model
        if not target_model and agent_name:
            target_model = self.router.get_profile(agent_name, complex_context=complex_context).model_id
        return target_model or self.model

    @staticmethod
    def _effective_max_tokens(model_id: str, requested: int, light: bool = False) -> int:
        """Calcula max_output_tokens considerando overhead de thinking models.
        
        Los modelos con reasoning interno (gemini-3.8-flash, gpt-5) consumen tokens 
        de pensamiento antes del contenido visible. Si light=True, respetamos el valor 
        solicitado sin forzar mínimos (para clasificaciones cortas).
        """
        if light:
            return requested
        low = (model_id or "").lower()
        if low.startswith(_THINKING_MODEL_PREFIXES) and "lite" not in low:
            return max(requested, 2048)
        return requested

    def _record_telemetry(
        self,
        agent_name: str,
        model_id: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: float,
        success: bool,
        error_type: Optional[str] = None,
    ) -> None:
        """Registra un evento de telemetría si hay callback configurado (best-effort)."""
        if not self.telemetry_callback:
            return
        
        try:
            from core.models.telemetry import UsageEvent
            from core.models.context import get_user_context, get_case_context, accumulate_turn_telemetry
            from core.storage.telemetry_store import ModelPricing
            
            user_id = get_user_context() or "unknown"
            case_id = get_case_context() or "unknown"
            
            # Estimar coste basado en pricing (fallback a valores estimados)
            cost = 0.0
            try:
                from core.storage.sqlite_store import SQLiteCaseStore
                store = SQLiteCaseStore()
                pricing = store.telemetry.get_model_pricing(model_id)
                if pricing:
                    cost = ModelPricing.estimate_cost(
                        model_id=model_id,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        pricing=pricing,
                    )
            except Exception:
                pass
            
            event = UsageEvent(
                user_id=user_id,
                case_id=case_id,
                agent_name=agent_name,
                event_type="llm_call",
                model_id=model_id,
                provider=self.provider,
                execution_mode="llm_balanced",
                cost_tier="standard",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
                estimated_cost_usd=cost,
                latency_ms=latency_ms,
                success=success,
                error_type=error_type,
            )
            self.telemetry_callback(event)
            
            # Acumular en el contextvar del turno (best-effort)
            if success:
                accumulate_turn_telemetry(
                    agent_name=agent_name,
                    n_llm_calls=1,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cost_usd=cost,
                )
        except Exception:
            # Best-effort: no fallar si hay error en telemetría
            pass

    def list_available_models(self) -> list[str]:
        """Consulta los modelos disponibles en el proxy LiteLLM local."""
        if self.provider != "litellm" or self._http is None:
            return []
        try:
            resp = self._http.get("/models")
            resp.raise_for_status()
            payload = resp.json()
            return [str(m.get("id")) for m in payload.get("data", []) if m.get("id")]
        except Exception:
            return []

    def refresh_available_models(self) -> list[str]:
        """Consulta el proxy LiteLLM y actualiza el enrutador de modelos en vivo."""
        models = self.list_available_models()
        if models:
            self.router.refresh_available_models(models)
        return models

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        model: Optional[str] = None,
        agent_name: Optional[str] = None,
        complex_context: bool = False,
        max_output_tokens: int = 600,
        json_mode: bool = False,
        temperature: float = 0.2,
        light: bool = False,
    ) -> Optional[str]:
        if not self.enabled:
            return None
        target_model = self._resolve_target_model(
            model=model,
            agent_name=agent_name,
            complex_context=complex_context,
        )

        if self.provider == "litellm" and self._http is not None:
            import time
            
            messages: list[dict[str, Any]] = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": user_prompt})
            body: dict[str, Any] = {
                "model": target_model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": self._effective_max_tokens(target_model, max_output_tokens, light=light),
            }
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            
            t0 = time.perf_counter()
            try:
                resp = self._http.post("/chat/completions", json=body)
                resp.raise_for_status()
                data = resp.json()
                latency_ms = (time.perf_counter() - t0) * 1000
                
                # Registrar telemetría
                usage = data.get("usage", {})
                prompt_tokens = usage.get("prompt_tokens", 0)
                completion_tokens = usage.get("completion_tokens", 0)
                self._record_telemetry(
                    agent_name=agent_name or "CaseOrchestratorAgent",
                    model_id=target_model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    success=True,
                )
                
                choices = data.get("choices") or []
                if not choices:
                    return None
                msg = choices[0].get("message") or {}
                content = msg.get("content")
                if isinstance(content, list):
                    content = "".join(
                        str(part.get("text", "")) for part in content if isinstance(part, dict)
                    )
                return str(content or "").strip() or None
            except Exception as e:
                latency_ms = (time.perf_counter() - t0) * 1000
                self._record_telemetry(
                    agent_name=agent_name or "CaseOrchestratorAgent",
                    model_id=target_model,
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=latency_ms,
                    success=False,
                    error_type=type(e).__name__,
                )
                return None

        if self._client is None:
            return None
        try:
            from google.genai import types  # type: ignore
            import time
            
            t0 = time.perf_counter()
            cfg_kwargs: dict[str, Any] = {
                "system_instruction": system_prompt,
                "temperature": temperature,
                "max_output_tokens": max_output_tokens,
            }
            if json_mode:
                cfg_kwargs["response_mime_type"] = "application/json"
            response = self._client.models.generate_content(
                model=target_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            latency_ms = (time.perf_counter() - t0) * 1000
            # Registrar telemetría (best-effort, sin tokens detallados en genai)
            self._record_telemetry(
                agent_name=agent_name or "CaseOrchestratorAgent",
                model_id=target_model,
                prompt_tokens=0,  # genai no expone tokens
                completion_tokens=0,
                latency_ms=latency_ms,
                success=True,
            )
            return (response.text or "").strip() or None
        except Exception as e:
            latency_ms = (time.perf_counter() - t0) * 1000
            self._record_telemetry(
                agent_name=agent_name or "CaseOrchestratorAgent",
                model_id=target_model,
                prompt_tokens=0,
                completion_tokens=0,
                latency_ms=latency_ms,
                success=False,
                error_type=type(e).__name__,
            )
            return None

    def extract_chat_facts_json(
        self,
        user_message: str,
        *,
        context_text: str = "",
        last_assistant_message: str = "",
        model: Optional[str] = None,
        agent_name: str = "CaseOrchestratorAgent",
    ) -> Optional[dict[str, Any]]:
        """Extrae hechos estructurados (Dialogue State Tracking) del mensaje del usuario en formato JSON estricto.

        Soporta:
          - Actualizaciones explícitas (incluyendo rangos de portal, escalera/planta/puerta, CP).
          - Respuestas breves o anafóricas al último mensaje del asistente (ej. "es el 97", "la 1", "para alquiler").
          - Correcciones parciales (`is_correction=true`) sin borrar los componentes no corregidos.
          - Inferencias implícitas de dominio cerrado en `inferred_hypotheses` (ej. "vivienda individual" -> uso Residencial).
        """
        if not self.enabled or not (user_message or "").strip():
            return None
        system_prompt = (
            "Eres un extractor estructurado (Dialogue State Tracker) para expedientes de Certificados de Eficiencia "
            "Energética (CEE) y trámites edificatorios en España.\n"
            "Analiza el MENSAJE ACTUAL DEL USUARIO teniendo en cuenta la ÚLTIMA PREGUNTA DEL ASISTENTE y el CONTEXTO ACTUAL.\n"
            "Reglas estrictas:\n"
            "1) Extrae los datos aportados en el mensaje actual (incluidas respuestas breves a la última pregunta, "
            "por ejemplo si el asistente preguntó el portal y el usuario responde 'es el 97', extrae direccion_componentes.numero='97').\n"
            "2) En correcciones parciales (ej. 'es el 97', 'me equivoqué de puerta, es 2ª'), incluye SOLO los subcampos que cambian "
            "y pon is_correction=true; NO pongas a null ni inventes los subcampos que ya estaban bien.\n"
            "3) Si el usuario da una dirección completa nueva (ej. 'me equivoqué es josep tarradellas 97-101, esc izq, 5-2, cp 08029 barcelona'), "
            "extrae TODOS los componentes: direccion, direccion_componentes (con sigla correcta si se conoce o null si es dudosa, calle, numero, "
            "escalera, planta, puerta), escalera_piso_puerta, codigo_postal, municipio e is_correction=true.\n"
            "4) Para escalera: normaliza 'esc izq'/'izquierda' -> 'IZQ', 'esc der'/'derecha' -> 'DER', 'esc B' -> 'B'.\n"
            "5) Para planta y puerta: normaliza '5-2' o '5º 2ª' -> planta='05', puerta='02', y escalera_piso_puerta='Esc. Izq., 5º 2ª' (si hay escalera).\n"
            "6) Si el usuario expresa información implícita de dominio cerrado (ej. 'vivienda individual' -> uso_principal='Residencial', "
            "'piso' -> posicion_en_bloque candidato), inclúyelo en 'inferred_hypotheses' como lista de objetos "
            "{'field': str, 'value': any, 'confidence': float, 'reason': str}.\n"
            "Devuelve SOLO un objeto JSON válido con las claves presentes entre:\n"
            "- motivo_solicitud: uno de ['alquiler', 'venta', 'obra_nueva', 'reforma', 'ite', 'edificio_publico', "
            "'publica_concurrencia', 'cedula_habitabilidad']\n"
            "- direccion: calle y número (y piso/puerta si viene junto), sin municipio ni CP si ya van aparte\n"
            "- escalera_piso_puerta: ej. '3º 2ª', 'Esc. Izq., 5º 2ª', 'Bajo'\n"
            "- direccion_componentes: objeto JSON parcial o completo con claves entre "
            "{'sigla': 'CL'|'AV'|'PG'|'PZ'|'RB'|..., 'calle': nombre vía sin tipo ni preposición inicial, "
            "'numero': número de portal (ej. '97-101' o '97'), 'escalera': ej. 'IZQ'|'B', "
            "'planta': 2 dígitos o 'BJ'/'AT' (ej. '05'), 'puerta': 2 dígitos o letra (ej. '02')}\n"
            "- municipio: nombre del municipio (ej. 'Barcelona', 'Madrid', 'Girona')\n"
            "- codigo_postal: 5 dígitos\n"
            "- referencia_catastral: 20 caracteres alfanuméricos exactos\n"
            "- titular_nombre: nombre completo o razón social\n"
            "- titular_nif: NIF/NIE/CIF\n"
             "- titular_telefono: teléfono español (6–9 + 8 dígitos, sin espacios/guiones)\n"
             "- titular_email: correo electrónico válido\n"
            "- superficie_util_m2: número float\n"
            "- superficie_construida_m2: número float\n"
            "- altura_libre_m: número float\n"
            "- anio_construccion: entero de 4 dígitos (ej. 1978)\n"
            "- orientacion: uno de ['N','S','E','O','NE','NO','SE','SO']\n"
            "- posicion_en_bloque: uno de ['planta_intermedia','bajo','atico','unifamiliar']\n"
            "- uso_principal: ej. 'Residencial', 'Comercial', 'Oficinas'\n"
            "- sistema_calefaccion, sistema_acs, sistema_refrigeracion, sistema_constructivo, tipo_ventanas, tipo_vidrio\n"
             "- inspection_date: fecha en formato ISO o relativa (hoy, mañana, 2026-12-15)\n"
             "- inspection_time: hora en formato HH:MM (24h, ej. 10:30, 14:00)\n"
            "- is_correction: boolean\n"
            "- replace_address: boolean (true solo si el usuario cambia completamente a otra calle/finca distinta)\n"
            "- inferred_hypotheses: lista opcional de inferencias implícitas con alta probabilidad\n"
            "Omite claves no mencionadas. Devuelve {} si no hay datos nuevos."
        )
        last_q_block = (
            f"ÚLTIMO MENSAJE DEL ASISTENTE (referencia para respuestas cortas):\n{last_assistant_message[:500]}\n\n"
            if last_assistant_message
            else ""
        )
        user_prompt = (
            f"CONTEXTO ACTUAL (NO re-extraigas datos ya conocidos salvo que el usuario los corrija):\n"
            f"{context_text[:2200]}\n\n"
            f"{last_q_block}"
            f"MENSAJE ACTUAL DEL USUARIO:\n{user_message}"
        )
        try:
            raw = self.generate_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model=model,
                agent_name=agent_name,
                complex_context=False,
                max_output_tokens=420,
                json_mode=True,
                temperature=0.0,
            )
        except TypeError:
            raw = self.generate_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model=model,
                agent_name=agent_name,
                complex_context=False,
                max_output_tokens=420,
            )
        if not raw:
            return None
        try:
            parsed = json.loads(_strip_json_fences(raw))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    def extract_document_json(
        self,
        filename: str,
        mime_type: str,
        content_bytes: bytes,
        *,
        model: Optional[str] = None,
        doc_type_hint: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Usa el modelo multimodal asignado (gemini-3.5-flash) cuando hace falta OCR/visión."""
        if not self.enabled:
            return None
        target_model = model or self.router.get_profile("DocumentIntakeAgent").model_id

        specialized_hint = ""
        if doc_type_hint == "foto_placa_caldera_acs":
            specialized_hint = (
                "Enfócate en leer la placa metálica/adhesiva de la caldera, termo o calentador: "
                "marca, modelo, potencia_nominal_kw, combustible, tecnologia (condensacion/atmosferica/estanca), "
                "anio_instalacion, sistema_acs y sistema_calefaccion."
            )
        elif doc_type_hint == "foto_placa_clima":
            specialized_hint = (
                "Enfócate en leer la placa o pegatina del aire acondicionado / split / bomba de calor: "
                "marca, modelo, potencia_nominal_kw, tecnologia (inverter), anio_instalacion y sistema_refrigeracion."
            )
        elif doc_type_hint == "foto_ventana_envolvente":
            specialized_hint = (
                "Enfócate en identificar el marco y vidrio de la ventana: tipo_ventanas (madera, aluminio_sin_rpt, "
                "aluminio_con_rpt, pvc), tipo_vidrio (simple, doble_climalit, doble_bajo_emisivo, triple) "
                "y protecciones_solares (persianas_con_cajon, persianas, toldos)."
            )
        elif doc_type_hint == "foto_fachada_salon":
            specialized_hint = (
                "Enfócate en estimar sistema_constructivo de cerramientos exteriores, altura_libre_m, "
                "protecciones_solares (persianas/toldos) y posicion_en_bloque."
            )

        prompt = (
            "Analiza este documento o fotografía para un Certificado de Eficiencia Energética (CEE) de vivienda en España (CE3X). "
            f"{specialized_hint} "
            "Devuelve SOLO un objeto JSON válido con las claves encontradas entre: "
            "doc_type (catastro, recibo_ibi, escritura_nota_simple, plano, factura_energia, ficha_equipo_foto, "
            "foto_placa_caldera_acs, foto_placa_clima, foto_ventana_envolvente, foto_fachada_salon, "
            "xml_cee, pdf_cee, justificante_tasa, ite_informe, licencia_obras, cedula_habitabilidad, certificado_amianto, otro), "
            "direccion, escalera_piso_puerta, municipio, referencia_catastral, motivo_solicitud (venta/alquiler/obra_nueva/reforma/ite), "
            "superficie_util_m2 (número), superficie_construida_m2 (número), altura_libre_m (número), "
            "anio_construccion (entero), orientacion (N/S/E/O/NE/NO/SE/SO), "
            "posicion_en_bloque (planta_intermedia/bajo/atico/unifamiliar), "
            "titular_nombre, titular_nif, sistema_constructivo, tipo_ventanas, tipo_vidrio, protecciones_solares, "
            "sistema_acs, sistema_calefaccion, sistema_refrigeracion, sistema_climatizacion, "
            "equipo_termico (objeto opcional con tipo_equipo, servicio, marca, modelo, potencia_nominal_kw, combustible, tecnologia, anio_instalacion), "
            "summary."
        )

        if self.provider == "litellm" and self._http is not None:
            try:
                safe_mime = mime_type or "application/octet-stream"
                if safe_mime.startswith("text/") or safe_mime == "application/json":
                    decoded = content_bytes.decode("utf-8", errors="ignore")[:12000]
                    content_parts: list[dict[str, Any]] = [
                        {
                            "type": "text",
                            "text": f"Archivo: {filename}\nContenido extraído:\n{decoded}\n\n{prompt}",
                        }
                    ]
                else:
                    b64 = base64.b64encode(content_bytes).decode("ascii")
                    content_parts = [
                        {"type": "text", "text": f"Archivo: {filename}\n{prompt}"},
                        {"type": "image_url", "image_url": {"url": f"data:{safe_mime};base64,{b64}"}},
                    ]
                body: dict[str, Any] = {
                    "model": target_model,
                    "messages": [{"role": "user", "content": content_parts}],
                    "temperature": 0.1,
                    "max_tokens": self._effective_max_tokens(target_model, 1024),
                    "response_format": {"type": "json_object"},
                }
                resp = self._http.post("/chat/completions", json=body)
                resp.raise_for_status()
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    return None
                raw = str((choices[0].get("message") or {}).get("content") or "").strip()
                return json.loads(_strip_json_fences(raw)) if raw else None
            except Exception:
                return None

        if self._client is None:
            return None
        try:
            from google.genai import types  # type: ignore

            part = types.Part.from_bytes(data=content_bytes, mime_type=mime_type or "application/octet-stream")
            response = self._client.models.generate_content(
                model=target_model,
                contents=[part, f"Archivo: {filename}\n{prompt}"],
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    response_mime_type="application/json",
                ),
            )
            raw = (response.text or "").strip()
            return json.loads(_strip_json_fences(raw)) if raw else None
        except Exception:
            return None


LLMClient = GeminiClient
