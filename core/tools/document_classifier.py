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

        if ext in (".xml", ".ejf") or "datosdelcertificado" in low or "datosenergeticosdeledificio" in low or "<certificado" in low:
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

        if ext in (".dwg", ".dxf", ".ifc") or any(k in low for k in ("plano", "planta", "cotas", "alzados", "distribución", "distribucion")):
            return TipoDocumento.PLANO

        if ext == ".bc3" or "fiebdc" in low:
            return TipoDocumento.PROYECTO_TECNICO

        if any(
            k in low
            for k in ("factura", "kwh", "suministro eléctrico", "suministro electrico", "endesa", "iberdrola", "naturgy")
        ) and not any(k in low for k in ("ventana", "carpinter", "caldera", "instalación", "instalacion")):
            return TipoDocumento.FACTURA_ENERGIA

        if any(k in low for k in ("tasa", "justificante_tasa", "model 046", "icaen_tasa", "pago tasa")):
            return TipoDocumento.JUSTIFICANTE_TASA

        if any(k in low for k in ("acta de visita", "acta_visita", "acta visita", "visita previa", "visita presencial")):
            return TipoDocumento.ACTA_VISITA

        if any(k in low for k in ("representacion", "representación", "autorizacion", "autorización", "poder")):
            return TipoDocumento.REPRESENTACION_TITULARIDAD

        if any(k in low for k in ("ite", "inspeccion tecnica", "inspección técnica", "certificado de aptitud")):
            return TipoDocumento.ITE_INFORME

        # Documentos técnicos de los módulos MOD-01 a MOD-12
        if any(k in low for k in ("cfo_ict", "fin de obra ict", "certificado fin de obra de ict")):
            return TipoDocumento.CFO_ICT

        if any(k in low for k in ("protocolo de pruebas", "protocolo_pruebas_ict", "reflectometria", "setid")):
            return TipoDocumento.PROTOCOLO_PRUEBAS_ICT

        if any(k in low for k in ("proyecto ict", "proyecto_ict", "rd 346/2011", "infraestructura comun de telecomunicaciones")):
            return TipoDocumento.PROYECTO_ICT

        if any(k in low for k in ("certificado final de obra", "cfo", "final de obra")) and "ict" not in low:
            return TipoDocumento.CFO

        if any(k in low for k in ("primera ocupacion", "primera ocupación", "lpo")):
            return TipoDocumento.LICENCIA_PRIMERA_OCUPACION

        if any(k in low for k in ("plan de seguridad", "psst", "aprobacion plan seguridad")):
            return TipoDocumento.PLAN_SEGURIDAD_SALUD

        if any(k in low for k in ("estudio de seguridad", "estudio basico de seguridad", "ebss", "ess")):
            return TipoDocumento.ESTUDIO_SEGURIDAD_SALUD

        if any(k in low for k in ("apertura de centro de trabajo", "apertura_centro_trabajo", "departament de treball")):
            return TipoDocumento.APERTURA_CENTRO_TRABAJO

        if any(k in low for k in ("libro de incidencias", "libro_incidencias", "libro de ordenes")):
            return TipoDocumento.LIBRO_INCIDENCIAS

        if any(k in low for k in ("ocupacion via publica", "ocupación vía pública", "andamio", "grua torre")):
            return TipoDocumento.LICENCIA_VIA_PUBLICA

        if any(k in low for k in ("boletin electrico", "boletín eléctrico", "cie", "ritsic", "baja tension", "baja tensión")):
            return TipoDocumento.CIE_BOLETIN_ELECTRICO

        if any(k in low for k in ("dictamen oca", "inspeccion oca", "inspección oca", "organismo de control")):
            return TipoDocumento.DICTAMEN_OCA

        if any(k in low for k in ("certificado rite", "instalacion termica", "instalación térmica", "commissioning")):
            return TipoDocumento.CERTIFICADO_RITE

        if any(k in low for k in ("boletin de gas", "boletín de gas", "instalacion de gas", "rd 919/2006")):
            return TipoDocumento.BOLETIN_GAS

        if any(k in low for k in ("desinfeccion", "desinfección", "legionela", "legionelosis", "rd 487/2022", "cloracion")):
            return TipoDocumento.CERTIFICADO_DESINFECCION_AGUA

        if any(k in low for k in ("boletin de agua", "boletín de agua", "aigües de barcelona", "instalacion de agua")):
            return TipoDocumento.BOLETIN_AGUA

        if any(k in low for k in ("ripci", "proteccion contra incendios", "protección contra incendios", "rociadores", "bies")):
            return TipoDocumento.ACTA_PCI

        if any(k in low for k in ("registro de aparatos elevadores", "rae", "ascensor")):
            return TipoDocumento.REGISTRO_RAE

        if any(k in low for k in ("informe bomberos", "prevencion de incendios bomberos", "bombers", "speis")):
            return TipoDocumento.INFORME_BOMBEROS

        if any(k in low for k in ("ensayo acustico", "ensayo acústico", "certificacion acustica", "eac")):
            return TipoDocumento.ENSAYO_ACUSTICO_EAC

        if any(k in low for k in ("licencia ambiental", "proyecto de actividad", "llei 20/2009")):
            return TipoDocumento.PROYECTO_ACTIVIDAD

        if any(k in low for k in ("gml", "coordenadas georreferenciadas", "inspire")) or ext == ".gml":
            return TipoDocumento.GML_GEORREFERENCIADO

        if any(k in low for k in ("900n", "902n", "modelo catastro")):
            return TipoDocumento.MODELO_CATASTRO_900N

        if any(k in low for k in ("seguro decenal", "garantia decenal")):
            return TipoDocumento.SEGURO_DECENAL

        if any(k in low for k in ("calificacion provisional", "calificación provisional", "hpo provisional", "vpo provisional")):
            return TipoDocumento.CALIFICACION_PROVISIONAL_HPO

        if any(k in low for k in ("calificacion definitiva", "calificación definitiva", "hpo definitiva", "vpo definitiva")):
            return TipoDocumento.CALIFICACION_DEFINITIVA_HPO

        if any(k in low for k in ("libro del edificio", "llibre de l'edifici")):
            return TipoDocumento.LIBRO_EDIFICIO

        if any(k in low for k in ("licencia", "comunicado de obras", "assabentat", "proyecto")):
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

        if is_image or any(k in low for k in ("placa", "equipo", "equipamiento", "inventario", "bomba de calor", "pegatina")):
            return TipoDocumento.FICHA_EQUIPO_FOTO

        return TipoDocumento.OTRO
