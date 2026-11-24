"""Tool/Skill: DocumentClassifierTool — Etapa A.1: Detección automática del tipo de documento o foto."""

from __future__ import annotations

from pathlib import Path

from core.models.expediente import TipoDocumento


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


class DocumentClassifierTool:
    """Clasifica documentos comodín (IBI, Nota Simple, Plano, Catastro) y las 4 fotos guiadas."""

    name = "document_classifier"
    description = (
        "Detecta automáticamente si un archivo es un recibo de IBI, escritura/nota simple, ficha catastral, "
        "plano de planta, factura energética, XML/PDF CEE o una de las 4 fotos guiadas de vivienda "
        "(placa caldera/ACS, placa clima, detalle ventana o vista general salón/fachada)."
    )

    def classify(
        self,
        filename: str,
        text_preview: str = "",
        mime_type: str = "application/octet-stream",
    ) -> TipoDocumento:
        low = f"{filename} {text_preview[:600]}".lower()
        ext = Path(filename).suffix.lower()
        is_image = mime_type.startswith("image/") or ext in IMAGE_EXTENSIONS

        if ext == ".xml" or "datosdelcertificado" in low or "<certificado" in low:
            return TipoDocumento.XML_CEE

        # Recibo de IBI (documento comodín clave para Bloque 1)
        if any(
            k in low
            for k in (
                "recibo ibi",
                "recibo_ibi",
                "ibi",
                "impuesto sobre bienes inmuebles",
                "impost sobre béns immobles",
                "valor catastral",
                "rebut ibi",
            )
        ):
            return TipoDocumento.RECIBO_IBI

        if any(k in low for k in ("catastro", "catastral", "sede electrónica del catastro", "sede electronica del catastro")):
            return TipoDocumento.CATASTRO

        if any(k in low for k in ("escritura", "nota simple", "registro de la propiedad", "compraventa")):
            return TipoDocumento.ESCRITURA_NOTA_SIMPLE

        if any(k in low for k in ("plano", "planta", "cotas", "alzados", "distribución", "distribucion")):
            return TipoDocumento.PLANO

        if any(
            k in low
            for k in ("factura", "kwh", "suministro eléctrico", "suministro electrico", "endesa", "iberdrola", "naturgy")
        ) and not any(k in low for k in ("ventana", "carpinter", "caldera", "instalación", "instalacion")):
            return TipoDocumento.FACTURA_ENERGIA

        if any(k in low for k in ("tasa", "justificante_tasa", "model 046", "icaen_tasa", "pago tasa")):
            return TipoDocumento.JUSTIFICANTE_TASA

        if any(k in low for k in ("representacion", "representación", "autorizacion", "autorización", "poder")):
            return TipoDocumento.REPRESENTACION_TITULARIDAD

        if any(k in low for k in ("ite", "inspeccion tecnica", "inspección técnica", "certificado de aptitud")):
            return TipoDocumento.ITE_INFORME

        if any(k in low for k in ("licencia", "comunicado de obras", "proyecto")):
            return TipoDocumento.LICENCIA_OBRAS

        if any(k in low for k in ("cedula", "cédula", "habitabilidad")):
            return TipoDocumento.CEDULA_HABITABILIDAD

        if any(k in low for k in ("amianto", "fibrocemento")):
            return TipoDocumento.CERTIFICADO_AMIANTO

        if any(k in low for k in ("cee", "certificado_energetico", "certificado energetico")) and ext == ".pdf":
            return TipoDocumento.PDF_CEE

        # Sesión fotográfica guiada de 2 minutos (4 fotos específicas)
        fname_low = filename.lower()
        if any(k in low for k in ("caldera", "termo", "calentador", "acs", "junkers", "vaillant", "baxi", "saunier", "ferroli", "ariston")):
            return TipoDocumento.FOTO_PLACA_CALDERA_ACS

        if any(k in low for k in ("split", "aire acondicionado", "aire_acondicionado", "climatiz", "compresor", "daikin", "mitsubishi", "fujitsu", "aerotermia")):
            return TipoDocumento.FOTO_PLACA_CLIMA

        if any(k in fname_low for k in ("fachada", "balcon", "balcón", "vista_general")) or (
            any(k in low for k in ("fachada", "vista general", "balcón", "balcon"))
            and not any(k in fname_low for k in ("ventana", "carpinter", "vidrio"))
        ):
            return TipoDocumento.FOTO_FACHADA_SALON

        if any(k in low for k in ("ventana", "carpinter", "vidrio", "climalit", "marco", "persiana", "rpt")):
            return TipoDocumento.FOTO_VENTANA_ENVOLVENTE

        if any(k in low for k in ("salon", "salón", "exterior")):
            return TipoDocumento.FOTO_FACHADA_SALON

        if is_image or any(k in low for k in ("placa", "equipo", "bomba de calor", "pegatina")):
            return TipoDocumento.FICHA_EQUIPO_FOTO

        return TipoDocumento.OTRO
