"""Cliente ligero sobre google-genai con enrutamiento por agente y fallback determinista."""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from dotenv import load_dotenv

from core.llm.model_router import ModelRouter

load_dotenv()


class GeminiClient:
    """Wrapper seguro para Gemini (multimodal + texto) con selección de modelo por agente.

    Si no existe GEMINI_API_KEY o enable_llm=False, devuelve None para que los agentes
    utilicen su lógica determinista/fallback (coste $0, ideal para desarrollo local y tests E2E).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        enable_llm: bool = True,
        router: Optional[ModelRouter] = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
        self.router = router or ModelRouter()
        self.enabled = bool(enable_llm and self.api_key)
        self._client = None

        if self.enabled:
            try:
                from google import genai  # type: ignore

                self._client = genai.Client(api_key=self.api_key)
            except Exception:
                self.enabled = False
                self._client = None

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        model: Optional[str] = None,
        agent_name: Optional[str] = None,
        complex_context: bool = False,
        max_output_tokens: int = 600,
    ) -> Optional[str]:
        if not self.enabled or self._client is None:
            return None
        target_model = model
        if not target_model and agent_name:
            target_model = self.router.get_profile(agent_name, complex_context=complex_context).model_id
        target_model = target_model or self.model

        try:
            from google.genai import types  # type: ignore

            response = self._client.models.generate_content(
                model=target_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.2,
                    max_output_tokens=max_output_tokens,
                ),
            )
            return (response.text or "").strip() or None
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
        """Usa Gemini multimodal (por defecto gemini-2.5-flash) solo cuando hace falta OCR/visión."""
        if not self.enabled or self._client is None:
            return None
        target_model = model or self.router.get_profile("DocumentIntakeAgent").model_id
        try:
            from google.genai import types  # type: ignore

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
                "direccion, escalera_piso_puerta, municipio, referencia_catastral, motivo_solicitud (venta/alquiler), "
                "superficie_util_m2 (número), superficie_construida_m2 (número), altura_libre_m (número), "
                "anio_construccion (entero), orientacion (N/S/E/O/NE/NO/SE/SO), "
                "posicion_en_bloque (planta_intermedia/bajo/atico/unifamiliar), "
                "titular_nombre, titular_nif, sistema_constructivo, tipo_ventanas, tipo_vidrio, protecciones_solares, "
                "sistema_acs, sistema_calefaccion, sistema_refrigeracion, sistema_climatizacion, "
                "equipo_termico (objeto opcional con tipo_equipo, servicio, marca, modelo, potencia_nominal_kw, combustible, tecnologia, anio_instalacion), "
                "summary."
            )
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
            return json.loads(raw) if raw else None
        except Exception:
            return None
