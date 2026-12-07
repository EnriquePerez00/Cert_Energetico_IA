"""Conector API pública Dirección General del Catastro (OVC REST JSON — SIN PAGO)."""

from __future__ import annotations

import unicodedata
from typing import Any, Optional

import httpx

from connectors.admins.base import AdminApiResult, perform_get_json
from core.models.expediente import Expediente

CATASTRO_DNPRC_URL = (
    "https://ovc.catastro.meh.es/OVCServWeb/OVCWcfCallejero/COVCCallejero.svc/json/Consulta_DNPRC"
)
CATASTRO_DNPLOC_URL = (
    "https://ovc.catastro.meh.es/OVCServWeb/OVCWcfCallejero/COVCCallejero.svc/json/Consulta_DNPLOC"
)
CATASTRO_VIA_URL = (
    "https://ovc.catastro.meh.es/OVCServWeb/OVCWcfCallejero/COVCCallejero.svc/json/ObtenerCallejero"
)
CATASTRO_NUMERERO_URL = (
    "https://ovc.catastro.meh.es/OVCServWeb/OVCWcfCallejero/COVCCallejero.svc/json/ObtenerNumerero"
)
CATASTRO_RCCOOR_URL = (
    "https://ovc.catastro.meh.es/OVCServWeb/OVCWcfCallejero/COVCCoordenadas.svc/json/Consulta_RCCOOR"
)


def _norm_upper(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    return ascii_only.strip().upper()


class CatastroApiClient:
    """Cliente REST JSON para consultas no protegidas del Catastro (sin pago)."""

    admin_code = "DGC_CATASTRO"

    def __init__(
        self,
        transport: Optional[httpx.BaseTransport] = None,
        timeout_s: float = 8.0,
    ) -> None:
        self.transport = transport
        self.timeout_s = timeout_s

    def consulta_dnprc(
        self,
        ref_cat: str,
        provincia: str = "BARCELONA",
        municipio: str = "BARCELONA",
        timeout_s: Optional[float] = None,
    ) -> AdminApiResult:
        rc = (ref_cat or "").strip().upper()
        params = {
            "Provincia": _norm_upper(provincia),
            "Municipio": _norm_upper(municipio),
            "RefCat": rc,
        }
        res = perform_get_json(
            admin_code=self.admin_code,
            url=CATASTRO_DNPRC_URL,
            params=params,
            timeout_s=timeout_s or self.timeout_s,
            transport=self.transport,
        )
        if not res.ok:
            return res

        root = res.data.get("consulta_dnprcResult") or res.data
        lerr = root.get("lerr")
        if lerr:
            errs = lerr.get("err") if isinstance(lerr, dict) else lerr
            err_msg = str(errs)
            return AdminApiResult(
                admin_code=self.admin_code,
                endpoint=CATASTRO_DNPRC_URL,
                ok=False,
                status_code=res.status_code,
                error_category="business_error",
                error_message=f"Catastro devolvió error de negocio: {err_msg}",
                attempts=res.attempts,
                fallback_used=True,
            )

        parsed = self._parse_bico(root, fallback_rc=rc)
        res.data = parsed
        return res

    def consulta_dnploc(
        self,
        provincia: str,
        municipio: str,
        sigla: str,
        calle: str,
        numero: str,
        *,
        bloque: str = "",
        escalera: str = "",
        planta: str = "",
        puerta: str = "",
        timeout_s: Optional[float] = None,
    ) -> AdminApiResult:
        params: dict[str, str] = {
            "Provincia": _norm_upper(provincia),
            "Municipio": _norm_upper(municipio),
            "Sigla": _norm_upper(sigla),
            "Calle": _norm_upper(calle),
            "Numero": str(numero).strip(),
        }
        if bloque:
            params["Bloque"] = _norm_upper(bloque)
        if escalera:
            params["Escalera"] = _norm_upper(escalera)
        if planta:
            params["Planta"] = _norm_upper(planta)
        if puerta:
            params["Puerta"] = _norm_upper(puerta)
        res = perform_get_json(
            admin_code=self.admin_code,
            url=CATASTRO_DNPLOC_URL,
            params=params,
            timeout_s=timeout_s or self.timeout_s,
            transport=self.transport,
        )
        if not res.ok:
            return res
        root = res.data.get("consulta_dnplocResult") or res.data
        if root.get("lerr"):
            return AdminApiResult(
                admin_code=self.admin_code,
                endpoint=CATASTRO_DNPLOC_URL,
                ok=False,
                status_code=res.status_code,
                error_category="business_error",
                error_message=f"Catastro DNPLOC sin coincidencias: {root.get('lerr')}",
                attempts=res.attempts,
                fallback_used=True,
            )
        res.data = self._parse_bico(root)
        return res

    def consulta_via(
        self,
        provincia: str,
        municipio: str,
        nombre_via: str,
        tipo_via: str = "",
    ) -> AdminApiResult:
        """Consulta el callejero oficial del Catastro para resolver sigla (CL/AV/PG...) y nombre oficial exacto."""
        params = {
            "Provincia": _norm_upper(provincia),
            "Municipio": _norm_upper(municipio),
            "TipoVia": _norm_upper(tipo_via),
            "NomVia": _norm_upper(nombre_via),
        }
        res = perform_get_json(
            admin_code=self.admin_code,
            url=CATASTRO_VIA_URL,
            params=params,
            timeout_s=self.timeout_s,
            transport=self.transport,
        )
        if not res.ok:
            return res
        root = res.data.get("consulta_callejeroResult") or res.data
        if root.get("lerr"):
            return AdminApiResult(
                admin_code=self.admin_code,
                endpoint=CATASTRO_VIA_URL,
                ok=False,
                status_code=res.status_code,
                error_category="business_error",
                error_message=f"Catastro ConsultaVia sin coincidencias: {root.get('lerr')}",
                attempts=res.attempts,
                fallback_used=True,
            )
        callejero = root.get("callejero") or {}
        raw_calles = callejero.get("calle") or []
        if isinstance(raw_calles, dict):
            raw_calles = [raw_calles]
        vias: list[dict[str, str]] = []
        for item in raw_calles:
            if not isinstance(item, dict):
                continue
            dir_obj = item.get("dir") or {}
            tv = str(dir_obj.get("tv") or "").strip().upper()
            nv = str(dir_obj.get("nv") or "").strip().upper()
            if nv:
                vias.append({"sigla": tv or "CL", "calle": nv})
        res.data = {"vias": vias}
        return res

    def consulta_numerero(
        self,
        provincia: str,
        municipio: str,
        tipo_via: str,
        nom_via: str,
        numero: str,
    ) -> AdminApiResult:
        """Valida rápidamente un portal en el numerero del Catastro y devuelve su RC de parcela (14 chars)."""
        params = {
            "Provincia": _norm_upper(provincia),
            "Municipio": _norm_upper(municipio),
            "TipoVia": _norm_upper(tipo_via),
            "NomVia": _norm_upper(nom_via),
            "Numero": str(numero).strip(),
        }
        res = perform_get_json(
            admin_code=self.admin_code,
            url=CATASTRO_NUMERERO_URL,
            params=params,
            timeout_s=self.timeout_s,
            transport=self.transport,
        )
        if not res.ok:
            return res
        root = res.data.get("consulta_numereroResult") or res.data
        if root.get("lerr"):
            return AdminApiResult(
                admin_code=self.admin_code,
                endpoint=CATASTRO_NUMERERO_URL,
                ok=False,
                status_code=res.status_code,
                error_category="business_error",
                error_message=f"Catastro ObtenerNumerero sin coincidencias: {root.get('lerr')}",
                attempts=res.attempts,
                fallback_used=True,
            )
        raw_nums = root.get("nump") or []
        if isinstance(raw_nums, dict):
            raw_nums = [raw_nums]
        portales: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in raw_nums:
            if not isinstance(item, dict):
                continue
            pc = item.get("pc") or {}
            rc14 = f"{pc.get('pc1', '')}{pc.get('pc2', '')}".strip().upper()
            pnp = str((item.get("num") or {}).get("pnp") or "").strip()
            if rc14 and rc14 not in seen:
                seen.add(rc14)
                portales.append({"rc14": rc14, "numero": pnp})
        res.data = {"portales": portales}
        return res

    def consulta_rccoor(
        self,
        lat: float,
        lon: float,
        srs: str = "EPSG:4326",
    ) -> AdminApiResult:
        """Resuelve la Referencia Catastral de parcela (14 chars) a partir de coordenadas geográficas."""
        params = {
            "SRS": srs,
            "CoorX": f"{lon:.6f}",
            "CoorY": f"{lat:.6f}",
        }
        res = perform_get_json(
            admin_code=self.admin_code,
            url=CATASTRO_RCCOOR_URL,
            params=params,
            timeout_s=self.timeout_s,
            transport=self.transport,
        )
        if not res.ok:
            return res
        root = res.data.get("Consulta_RCCOORResult") or res.data.get("consulta_coordenadasResult") or res.data
        if root.get("lerr"):
            return AdminApiResult(
                admin_code=self.admin_code,
                endpoint=CATASTRO_RCCOOR_URL,
                ok=False,
                status_code=res.status_code,
                error_category="business_error",
                error_message=f"Catastro Consulta_RCCOOR sin coincidencias: {root.get('lerr')}",
                attempts=res.attempts,
                fallback_used=True,
            )
        coords = (root.get("coordenadas") or {}).get("coord") or []
        if isinstance(coords, dict):
            coords = [coords]
        rcs: list[dict[str, Any]] = []
        for item in coords:
            if not isinstance(item, dict):
                continue
            pc = item.get("pc") or {}
            rc14 = f"{pc.get('pc1', '')}{pc.get('pc2', '')}".strip().upper()
            if rc14:
                rcs.append({"rc14": rc14, "direccion_catastral": item.get("ldt")})
        res.data = {"parcelas": rcs}
        return res

    @staticmethod
    def _parse_bico(root: dict[str, Any], fallback_rc: str = "") -> dict[str, Any]:
        bi = (root.get("bico") or {}).get("bi") or {}
        rc_obj = (bi.get("idbi") or {}).get("rc") or {}
        rc_full = "".join(
            str(rc_obj.get(k, "")) for k in ("pc1", "pc2", "car", "cc1", "cc2")
        ).strip() or fallback_rc
        debi = bi.get("debi") or {}
        sfc = debi.get("sfc")
        ant = debi.get("ant")

        # Parsear lista de inmuebles en edificios plurifamiliares (lrcdnp -> rcdnp)
        units: list[dict[str, Any]] = []
        lrcdnp = root.get("lrcdnp")
        if isinstance(lrcdnp, dict):
            raw_list = lrcdnp.get("rcdnp") or []
            if isinstance(raw_list, dict):
                raw_list = [raw_list]
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                u_rc_obj = item.get("rc") or {}
                u_rc = "".join(
                    str(u_rc_obj.get(k, "")) for k in ("pc1", "pc2", "car", "cc1", "cc2")
                ).strip()
                loint = (
                    ((item.get("dt") or {}).get("locs") or {}).get("lous", {}).get("lourb", {}).get("loint")
                    or {}
                )
                u_debi = item.get("debi") or {}
                u_sfc = u_debi.get("sfc")
                u_ant = u_debi.get("ant")
                units.append(
                    {
                        "referencia_catastral": u_rc or None,
                        "escalera": str(loint.get("es") or "").strip(),
                        "planta": str(loint.get("pt") or "").strip(),
                        "puerta": str(loint.get("pu") or "").strip(),
                        "uso": u_debi.get("luso"),
                        "superficie_construida_m2": float(u_sfc) if u_sfc not in (None, "") else None,
                        "anio_construccion": int(u_ant) if u_ant not in (None, "") else None,
                        "direccion_catastral": item.get("ldt"),
                    }
                )

        return {
            "referencia_catastral": rc_full or None,
            "uso_principal": debi.get("luso"),
            "superficie_construida_m2": float(sfc) if sfc not in (None, "") else None,
            "anio_construccion": int(ant) if ant not in (None, "") else None,
            "direccion_catastral": bi.get("ldt"),
            "multiple_units": bool(lrcdnp),
            "units": units,
        }

    def enrich_expediente(self, expediente: Expediente) -> AdminApiResult:
        """Enriquece InmuebleData con los datos del Catastro sin sobrescribir campos validados."""
        rc = expediente.inmueble.referencia_catastral
        if not rc:
            return AdminApiResult(
                admin_code=self.admin_code,
                endpoint=CATASTRO_DNPRC_URL,
                ok=False,
                error_category="business_error",
                error_message="Sin referencia catastral para consultar DNPRC.",
                fallback_used=True,
            )
        res = self.consulta_dnprc(
            ref_cat=rc,
            provincia=expediente.inmueble.municipio,
            municipio=expediente.inmueble.municipio,
        )
        if res.ok:
            d = res.data
            if d.get("superficie_construida_m2"):
                expediente.inmueble.set_field_with_provenance(
                    "superficie_construida_m2",
                    d["superficie_construida_m2"],
                    source="api:catastro_ovc",
                    confidence=0.95,
                )
            if d.get("anio_construccion"):
                expediente.inmueble.set_field_with_provenance(
                    "anio_construccion",
                    d["anio_construccion"],
                    source="api:catastro_ovc",
                    confidence=0.95,
                )
            if d.get("uso_principal"):
                expediente.inmueble.set_field_with_provenance(
                    "uso_principal",
                    d["uso_principal"],
                    source="api:catastro_ovc",
                    confidence=0.95,
                )
        return res
