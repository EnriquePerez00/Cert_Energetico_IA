"""Tests de regresión para los bugs detectados en la sesión EXP-D6620A:
- Parseo JSON cuando el LLM incluye texto conversacional antes del bloque ```json```.
- No ejecutar regex de texto sobre bytes binarios de imágenes JPEG/PNG (evita falsos positivos).
- Extracción nativa de tablas .xlsx sin dependencias externas y sin bloquear ICAEN.
- Captura determinista de direcciones sin prefijo de tipo de vía ("josep tarradellas 97, 5-2 escalera izquierda").
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from connectors.filing.es_ct_icaen import IcaenFilingConnector
from core.llm.gemini_client import _strip_json_fences
from core.models.expediente import Documento, Expediente, TipoDocumento
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.orchestrator import CaseOrchestratorAgent
from core.tools.document_classifier import DocumentClassifierTool
from core.tools.multimodal_extractor import MultimodalExtractorTool


def _make_minimal_xlsx(rows: list[list[str]]) -> bytes:
    """Construye un archivo .xlsx mínimo válido en memoria usando solo stdlib."""
    buf = io.BytesIO()
    row_xml_parts: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cells_xml = "".join(
            f'<c r="A{r_idx}" t="inlineStr"><is><t>{val}</t></is></c>' for val in row
        )
        row_xml_parts.append(f'<row r="{r_idx}">{cells_xml}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xml_parts)}</sheetData>"
        "</worksheet>"
    )
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def test_strip_json_fences_handles_prose_prefix_and_suffix():
    raw = (
        "Aquí tienes la dirección estructurada en formato JSON:\n\n"
        '```json\n{"direccion": "Josep Tarradellas 97", "escalera_piso_puerta": "Esc. Izq., 5º 2ª"}\n```\n'
        "Espero que te sirva."
    )
    cleaned = _strip_json_fences(raw)
    assert cleaned.startswith("{") and cleaned.endswith("}")
    assert '"direccion": "Josep Tarradellas 97"' in cleaned

    raw_no_fences = 'Resultado: {"superficie_util_m2": 110} listo.'
    assert _strip_json_fences(raw_no_fences) == '{"superficie_util_m2": 110}'


def test_jpeg_binary_bytes_do_not_trigger_false_positives():
    # Simulamos bytes binarios JPEG que contienen accidentalmente "ite", "pvc", "lg", "glp"
    fake_jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF...ite...pvc...lg...glp...\xff\xd9"
    extractor = MultimodalExtractorTool(llm_client=None)
    res = extractor.extract_document(
        filename="plano_piso_BCN.jpeg",
        content_bytes=fake_jpeg,
        mime_type="image/jpeg",
        doc_type=TipoDocumento.PLANO,
        source_label="doc:plano:plano_piso_BCN.jpeg",
    )
    assert res.extracted_fields == {}
    assert res.equipos_detectados == []


def test_xlsx_extracts_surface_and_hvac_without_blocking_icaen():
    xlsx_bytes = _make_minimal_xlsx(
        [
            ["INVENTARIO DE EQUIPAMIENTO ELÉCTRICO Y CLIMATIZACIÓN"],
            ["Piso 110 m² Eixample (Barcelona)"],
            ["Climatización", "Unidad Interior Conductos (Bomba Calor)", "Mitsubishi Electric", "PEAD-SM100JA"],
            ["Climatización", "Unidad Exterior Inverter R32", "Mitsubishi Electric", "PUZ-M100VKA"],
        ]
    )
    classifier = DocumentClassifierTool()
    doc_type = classifier.classify(
        "Equipamiento_Piso_110m2_Barcelona.xlsx",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    assert doc_type == TipoDocumento.FICHA_EQUIPO_FOTO

    extractor = MultimodalExtractorTool(llm_client=None)
    res = extractor.extract_document(
        filename="Equipamiento_Piso_110m2_Barcelona.xlsx",
        content_bytes=xlsx_bytes,
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        doc_type=doc_type,
        source_label="doc:ficha_equipo_foto:Equipamiento_Piso_110m2_Barcelona.xlsx",
    )
    assert res.extracted_fields.get("superficie_util_m2") == 110.0
    assert res.extracted_fields.get("sistema_refrigeracion") == "Bomba de calor por conductos"
    assert len(res.equipos_detectados) == 1
    assert res.equipos_detectados[0].marca == "Mitsubishi"

    # Verificar que un .xlsx auxiliar no bloquea la validación de formatos ICAEN
    exp = Expediente()
    exp.documentos.append(
        Documento(
            filename="Equipamiento_Piso_110m2_Barcelona.xlsx",
            doc_type=doc_type,
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            size_bytes=len(xlsx_bytes),
        )
    )
    connector = IcaenFilingConnector()
    res_pkg = connector.validate_package(exp, mandatory_fields=[])
    assert exp.paquete_registro.attachments_valid is True
    assert not any("formato no admitido" in b for b in res_pkg.blocking_reasons)


def test_bare_address_without_street_prefix_is_captured_in_fallback(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path)
    orch = CaseOrchestratorAgent(store=store)
    exp = orch.create_case(municipio="Barcelona")

    updated = orch._extract_chat_facts(exp, "josep tarradellas 97, 5-2 escalera izquierda")
    assert "direccion" in updated
    assert exp.inmueble.direccion is not None
    assert "josep tarradellas 97" in exp.inmueble.direccion.lower()
    assert exp.inmueble.escalera_piso_puerta is not None
    assert "5-2" in exp.inmueble.escalera_piso_puerta
