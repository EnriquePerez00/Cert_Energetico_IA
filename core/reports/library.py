"""Biblioteca declarativa de templates de informes y validación de mapeo de datos."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field

from core.models.expediente import Expediente

LIBRARY_PATH = Path(__file__).resolve().parent / "library.yaml"
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class TemplateFieldMapping(BaseModel):
    """Mapeo de un dato requerido por un template hacia el modelo canónico Expediente."""

    key: str
    source_path: str
    required: bool = True
    description: str = ""


class TemplateDefinition(BaseModel):
    """Definición de un template dentro de la biblioteca."""

    id: str
    nombre: str
    descripcion: str = ""
    audiencia: str = Field(..., description="administracion | cliente_final | representacion")
    modo_gestion: str = Field(
        default="SIN_PAGO_AGENTE", description="SIN_PAGO_AGENTE | CON_PAGO_USUARIO"
    )
    administracion: str = Field(default="ICAEN")
    jurisdicciones: list[str] = Field(default_factory=lambda: ["ES-CT", "ES-STATE"])
    familias_aplicables: list[str] = Field(default_factory=lambda: ["A", "B", "C", "D", "E", "F"])
    condicion_aplicacion: Optional[str] = None
    template_file: str
    output_filename_pattern: str
    formatos_salida: list[str] = Field(default_factory=lambda: ["html", "pdf"])
    firma_requerida: str = Field(default="NONE", description="NONE | QES_PAdES | AES_REPRESENTACION")
    incluir_en_zip: bool = True
    data_mapping: list[TemplateFieldMapping] = Field(default_factory=list)


class ActuacionCatalogEntry(BaseModel):
    """Tipo de actuación (familia A–F) y sus templates asociados."""

    codigo: str
    nombre: str
    normativa_ref: str = ""
    templates: list[str] = Field(default_factory=list)


class TemplateReadiness(BaseModel):
    """Evaluación en vivo de completitud de datos de un template para un expediente concreto."""

    template_id: str
    nombre: str
    audiencia: str
    modo_gestion: str = "SIN_PAGO_AGENTE"
    administracion: str = "ICAEN"
    template_file: str
    firma_requerida: str
    applies: bool
    reason_not_applicable: Optional[str] = None
    ready_to_render: bool
    readiness_pct: int
    filled_required: int
    total_required: int
    missing_required_fields: list[dict[str, str]] = Field(default_factory=list)
    resolved_mapping: dict[str, Any] = Field(default_factory=dict)


def _resolve_dot_path(obj: Any, path: str) -> Any:
    """Resuelve rutas tipo 'inmueble.referencia_catastral' o propiedades del Expediente."""
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            cur = getattr(cur, part, None)
    return cur


def _is_value_present(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return val.strip() != ""
    if isinstance(val, (list, dict)):
        return len(val) > 0
    return True


def _evaluate_condition(expediente: Expediente, condition: Optional[str]) -> tuple[bool, Optional[str]]:
    if not condition:
        return True, None
    cond = condition.strip()
    if cond == "inmueble.tramita_tercero == true":
        if expediente.inmueble.tramita_tercero:
            return True, None
        return False, "Solo aplica cuando tramita un tercero (inmueble.tramita_tercero = true)."
    if cond == "paquete_registro.fee_amount_eur > 0":
        if expediente.paquete_registro.fee_amount_eur > 0:
            return True, None
        return False, "Exento de tasa (importe = 0,00 €): no requiere guía de pago."
    if cond == "missing_titularidad":
        from core.models.expediente import TipoDocumento

        has_doc = any(
            d.doc_type in (TipoDocumento.ESCRITURA_NOTA_SIMPLE, TipoDocumento.REPRESENTACION_TITULARIDAD)
            for d in expediente.documentos
        )
        if not has_doc:
            return True, None
        return False, "Titularidad ya acreditada documentalmente."
    return True, None


class TemplateLibrary:
    """Gestor de la biblioteca de templates por tipo de actuación y mapeo de datos."""

    def __init__(self, library_path: Optional[Path | str] = None) -> None:
        self.library_path = Path(library_path) if library_path else LIBRARY_PATH
        self._version: str = "1.0.0"
        self._actuaciones: dict[str, ActuacionCatalogEntry] = {}
        self._templates: dict[str, TemplateDefinition] = {}
        self.reload()

    def reload(self) -> None:
        raw = yaml.safe_load(self.library_path.read_text(encoding="utf-8")) or {}
        self._version = str(raw.get("version", "1.0.0"))
        self._actuaciones = {}
        for code, info in (raw.get("actuaciones") or {}).items():
            self._actuaciones[code] = ActuacionCatalogEntry(
                codigo=code,
                nombre=info.get("nombre", code),
                normativa_ref=info.get("normativa_ref", ""),
                templates=list(info.get("templates") or []),
            )
        self._templates = {}
        for tpl_raw in raw.get("templates") or []:
            tpl = TemplateDefinition.model_validate(tpl_raw)
            self._templates[tpl.id] = tpl

    @property
    def version(self) -> str:
        return self._version

    def list_actuaciones(self) -> list[ActuacionCatalogEntry]:
        return list(self._actuaciones.values())

    def list_templates(self) -> list[TemplateDefinition]:
        return list(self._templates.values())

    def get_template(self, template_id: str) -> Optional[TemplateDefinition]:
        return self._templates.get(template_id)

    def get_templates_for_actuacion(self, familia_code: str) -> list[TemplateDefinition]:
        act = self._actuaciones.get(familia_code)
        if not act:
            return [t for t in self._templates.values() if t.condicion_aplicacion is None]
        return [self._templates[tid] for tid in act.templates if tid in self._templates]

    def evaluate_template_for_case(
        self, expediente: Expediente, template_id: str
    ) -> TemplateReadiness:
        tpl = self._templates.get(template_id)
        if not tpl:
            raise KeyError(f"Template no registrado en biblioteca: {template_id}")

        fam_code = expediente.familia.value
        applies = fam_code in tpl.familias_aplicables or fam_code == "UNCLASSIFIED"
        reason: Optional[str] = None
        if not applies:
            reason = f"Template no aplicable a familia {fam_code}."
        else:
            cond_ok, cond_reason = _evaluate_condition(expediente, tpl.condicion_aplicacion)
            if not cond_ok:
                applies = False
                reason = cond_reason

        resolved_map: dict[str, Any] = {}
        missing_req: list[dict[str, str]] = []
        total_req = 0
        filled_req = 0

        for field_map in tpl.data_mapping:
            val = _resolve_dot_path(expediente, field_map.source_path)
            present = _is_value_present(val)
            # Resumen serializable del valor resuelto
            if isinstance(val, BaseModel):
                resolved_val: Any = val.model_dump()
            elif isinstance(val, list):
                resolved_val = f"[{len(val)} elemento(s)]"
            else:
                resolved_val = val
            resolved_map[field_map.key] = {
                "source_path": field_map.source_path,
                "required": field_map.required,
                "present": present,
                "value": resolved_val,
                "description": field_map.description,
            }
            if field_map.required:
                total_req += 1
                if present:
                    filled_req += 1
                else:
                    missing_req.append(
                        {
                            "key": field_map.key,
                            "source_path": field_map.source_path,
                            "description": field_map.description,
                        }
                    )

        pct = int((filled_req / total_req) * 100) if total_req else 100
        return TemplateReadiness(
            template_id=tpl.id,
            nombre=tpl.nombre,
            audiencia=tpl.audiencia,
            modo_gestion=tpl.modo_gestion,
            administracion=tpl.administracion,
            template_file=tpl.template_file,
            firma_requerida=tpl.firma_requerida,
            applies=applies,
            reason_not_applicable=reason,
            ready_to_render=applies and len(missing_req) == 0,
            readiness_pct=pct,
            filled_required=filled_req,
            total_required=total_req,
            missing_required_fields=missing_req,
            resolved_mapping=resolved_map,
        )

    def evaluate_for_case(self, expediente: Expediente) -> list[TemplateReadiness]:
        """Evalúa todos los templates asociados a la actuación del expediente."""
        candidates = self.get_templates_for_actuacion(expediente.familia.value)
        return [self.evaluate_template_for_case(expediente, t.id) for t in candidates]

    def export_catalog_dict(self) -> dict[str, Any]:
        return {
            "version": self._version,
            "templates_dir": str(TEMPLATES_DIR),
            "actuaciones": [a.model_dump() for a in self._actuaciones.values()],
            "templates": [t.model_dump() for t in self._templates.values()],
        }


default_template_library = TemplateLibrary()


_TEMPLATE_PHASE_MAP: dict[str, str] = {
    "TPL_FICHA_CATASTRAL": "F1_ALTA_CLASIFICACION",
    "TPL_DECLARACION_REPRESENTACION": "F1_ALTA_CLASIFICACION",
    "TPL_GUIA_PAGO_NOTA_SIMPLE": "F2_INGESTA_AUDITORIA",
    "TPL_ACTA_VISITA": "F3_BORRADOR_TECNICO_HITL",
    "TPL_GUIA_PAGO_TASA_ICAEN": "F4_CASUISTICA_REGISTRO",
    "TPL_DOSSIER_ICAEN": "F5_TRAMITACION_ETIQUETA",
    "TPL_INFORME_CLIENTE": "F5_TRAMITACION_ETIQUETA",
}


_TEMPLATE_DOC_TYPES: dict[str, set[str]] = {
    "TPL_FICHA_CATASTRAL": {"catastro"},
    "TPL_DECLARACION_REPRESENTACION": {"declaracion_representacion", "representacion_titularidad"},
    "TPL_GUIA_PAGO_NOTA_SIMPLE": {"escritura_nota_simple"},
    "TPL_ACTA_VISITA": {"acta_visita"},
    "TPL_GUIA_PAGO_TASA_ICAEN": {"justificante_tasa"},
    "TPL_DOSSIER_ICAEN": {"pdf_cee", "xml_cee", "justificante_registro_icaen"},
    "TPL_INFORME_CLIENTE": {"informe_cliente"},
}


_FIELD_PHASE_MAP: dict[str, str] = {
    # F1: Alta y clasificación normativa
    "motivo_solicitud": "F1_ALTA_CLASIFICACION",
    "familia_edificacion": "F1_ALTA_CLASIFICACION",
    "disparador": "F1_ALTA_CLASIFICACION",
    # F2: Recopilación documental y auditoría
    "direccion": "F2_INGESTA_AUDITORIA",
    "referencia_catastral": "F2_INGESTA_AUDITORIA",
    "titular_nombre": "F2_INGESTA_AUDITORIA",
    "titular_nif": "F2_INGESTA_AUDITORIA",
    "superficie_util_m2": "F2_INGESTA_AUDITORIA",
    "anio_construccion": "F2_INGESTA_AUDITORIA",
    # F3: Borrador técnico y visita/revisión (HITL)
    "sistema_constructivo": "F3_BORRADOR_TECNICO_HITL",
    "tipo_ventanas": "F3_BORRADOR_TECNICO_HITL",
    "sistema_acs": "F3_BORRADOR_TECNICO_HITL",
    "sistema_calefaccion": "F3_BORRADOR_TECNICO_HITL",
    # F4: Casuística, tasa y firma (HITL)
    "representante_autorizado": "F4_CASUISTICA_REGISTRO",
    # F5: Registro ICAEN y emisión de etiqueta
    # (típicamente poblada por outputs)
}


def _borrador_tecnico_readiness(expediente: Expediente) -> tuple[bool, int, int]:
    """Evalúa si el Borrador Técnico tiene todos los campos obligatorios completados."""
    bt = expediente.borrador_tecnico
    checks = [
        bool(bt.estimated_rating and str(bt.estimated_rating).strip()),
        bt.primary_energy_kwh_m2 is not None,
        bt.co2_kg_m2 is not None,
        bool(bt.envelope_summary and bt.envelope_summary.strip()),
        bool(bt.installations_summary and bt.installations_summary.strip()),
        bool(bt.technician_validated),
    ]
    filled = sum(1 for c in checks if c)
    total = len(checks)
    return filled == total, filled, total


def _is_document_url(url: Optional[str]) -> bool:
    """Determina si una URL apunta a un documento descargable (que se debe abrir en pestaña nueva)."""
    if not url:
        return False
    return any(
        pattern in url
        for pattern in ["/reports/by-template/", "/documents/", "/reports/icaen", "/reports/acta-visita", "/reports/cliente"]
    )


def build_document_tree(expediente: Expediente) -> list[dict[str, Any]]:
    """Construye un árbol agrupado por fase/trámite con templates, intermedios generados y documentos recibidos.
    
    Cada nodo de fase incluye:
    - items: lista original (por compatibilidad con tests existentes)
    - outputs: items con available=True (documentos/informes generados)
    - inputs_pending: items con available=False + PendingFieldRequest mapeados a esta fase
    - available_count, total_count: contadores originales (sin cambios)
    - pending_count, output_count: para badge del folder
    """
    evaluated = default_template_library.evaluate_for_case(expediente)
    phase_items: dict[str, list[dict[str, Any]]] = {f.code: [] for f in expediente.fases}

    docs_by_type: dict[str, Any] = {}
    for doc in expediente.documentos:
        if getattr(doc.validation_status, "value", str(doc.validation_status)) != "rechazado":
            docs_by_type.setdefault(doc.doc_type.value, doc)

    for tpl in evaluated:
        if not tpl.applies:
            continue
        phase_code = _TEMPLATE_PHASE_MAP.get(tpl.template_id, "F5_TRAMITACION_ETIQUETA")
        matched_doc = None
        for dt in _TEMPLATE_DOC_TYPES.get(tpl.template_id, set()):
            if dt in docs_by_type:
                matched_doc = docs_by_type[dt]
                break

        is_complete = tpl.ready_to_render or (matched_doc is not None)
        if tpl.ready_to_render:
            status_label = "Completado"
            subtitle = tpl.template_file
            url = f"/cases/{expediente.id}/reports/by-template/{tpl.template_id}"
        elif matched_doc is not None:
            status_label = "Completado"
            subtitle = f"{tpl.template_file} · Adjunto: {matched_doc.filename}"
            url = (
                f"/cases/{expediente.id}/documents/{matched_doc.id}/download"
                if matched_doc.file_path
                else f"/cases/{expediente.id}/reports/by-template/{tpl.template_id}"
            )
        else:
            status_label = f"Pendiente ({tpl.filled_required}/{tpl.total_required})"
            subtitle = tpl.template_file
            url = f"/cases/{expediente.id}/reports/by-template/{tpl.template_id}"

        phase_items.setdefault(phase_code, []).append(
            {
                "kind": "template",
                "name": tpl.nombre,
                "subtitle": subtitle,
                "available": is_complete,
                "status_label": status_label,
                "url": url,
                "is_document": _is_document_url(url),
            }
        )

    for doc in expediente.documentos:
        phase_items.setdefault("F2_INGESTA_AUDITORIA", []).append(
            {
                "kind": "received",
                "name": doc.filename,
                "subtitle": f"Recibido · {doc.doc_type.value}",
                "available": True,
                "status_label": doc.validation_status.value,
                "url": f"/cases/{expediente.id}/documents/{doc.id}/download" if doc.file_path else None,
                "is_document": doc.file_path is not None,
            }
        )

    if expediente.borrador_tecnico.estimated_rating:
        bt_complete, bt_filled, bt_total = _borrador_tecnico_readiness(expediente)
        phase_items.setdefault("F3_BORRADOR_TECNICO_HITL", []).append(
            {
                "kind": "generated",
                "name": f"Borrador Técnico ({expediente.borrador_tecnico.software_target} · Letra {expediente.borrador_tecnico.estimated_rating})",
                "subtitle": "Documento intermedio generado" if bt_complete else "Borrador incompleto · faltan campos por rellenar",
                "available": bt_complete,
                "status_label": "Generado" if bt_complete else f"Pendiente ({bt_filled}/{bt_total})",
                "url": f"/cases/{expediente.id}/reports/icaen",
                "is_document": True,
            }
        )

    if expediente.paquete_registro.submission_reference:
        ref = expediente.paquete_registro.label_code or expediente.paquete_registro.submission_reference
        phase_items.setdefault("F5_TRAMITACION_ETIQUETA", []).append(
            {
                "kind": "generated",
                "name": f"Justificante y Etiqueta ({ref})",
                "subtitle": "Documento oficial generado",
                "available": True,
                "status_label": "Generado",
                "url": f"/cases/{expediente.id}/reports/icaen",
                "is_document": True,
            }
        )

    # Mapear PendingFieldRequest por fase
    pending_by_phase: dict[str, list[dict[str, Any]]] = {f.code: [] for f in expediente.fases}
    for pfr in expediente.pending_field_requests:
        target_phase = _FIELD_PHASE_MAP.get(pfr.field_name)
        if not target_phase:
            for f in expediente.fases:
                if f.status.value in ("en_curso", "bloqueada"):
                    target_phase = f.code
                    break
            if not target_phase:
                target_phase = "F2_INGESTA_AUDITORIA"
        
        pending_by_phase.setdefault(target_phase, []).append(
            {
                "kind": "pending_field",
                "name": pfr.label,
                "subtitle": pfr.question[:60] + "..." if len(pfr.question) > 60 else pfr.question,
                "question": pfr.question,
                "awaiting_approval": pfr.awaiting_approval,
                "proposed_value": pfr.proposed_value,
                "is_document": False,
            }
        )

    tree: list[dict[str, Any]] = []
    for fase in expediente.fases:
        items = phase_items.get(fase.code, [])
        available_count = sum(1 for it in items if it["available"])
        
        # Separar outputs (available=True) e inputs_pending
        outputs = [it for it in items if it["available"]]
        incomplete_items = [it for it in items if not it["available"]]
        inputs_pending = incomplete_items + pending_by_phase.get(fase.code, [])
        
        tree.append(
            {
                "code": fase.code,
                "title": fase.title,
                "phase_status": fase.status.value,
                "items": items,
                "available_count": available_count,
                "total_count": len(items),
                "outputs": outputs,
                "inputs_pending": inputs_pending,
                "pending_count": len(inputs_pending),
                "output_count": len(outputs),
            }
        )
    return tree
