"""Modelo de datos del Perfil de Usuario / Facturación para Cert_Energetico_IA."""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field

from core.models.expediente import utc_now_iso


class PerfilUsuario(BaseModel):
    """Datos de identidad profesional y facturación del técnico/usuario."""

    # Datos profesionales individuales
    nombre: str = Field(default="", description="Nombre del profesional")
    apellidos: str = Field(default="", description="Apellidos del profesional")
    numero_colegiado: str = Field(default="", description="Número de colegiado profesional")
    nif: str = Field(default="", description="NIF/NIE del profesional")

    # Facturación como empresa
    factura_empresa: bool = Field(default=False, description="Indica si emite factura como sociedad/empresa")

    # Datos fiscales societarios (cuando factura_empresa=True o requeridos por organismo público)
    razon_social: Optional[str] = Field(default="", description="Razón o denominación social de la empresa")
    cif: Optional[str] = Field(default="", description="CIF de la empresa")
    domicilio_social: Optional[str] = Field(default="", description="Domicilio fiscal/social completo")
    codigo_postal: Optional[str] = Field(default="", description="Código postal")
    municipio_fiscal: Optional[str] = Field(default="", description="Municipio fiscal")
    provincia_fiscal: Optional[str] = Field(default="", description="Provincia fiscal")

    # Parámetros específicos para facturación a Organismos Públicos (Facturae / DIR3)
    iban: Optional[str] = Field(default="", description="Cuenta bancaria IBAN para cobro de facturas")
    email_facturacion: Optional[str] = Field(default="", description="Email para notificaciones de facturación")
    telefono: Optional[str] = Field(default="", description="Teléfono de contacto fiscal")
    dir3_organo_gestor: Optional[str] = Field(default="", description="Código DIR3 Órgano Gestor (si aplica)")
    dir3_unidad_tramitadora: Optional[str] = Field(default="", description="Código DIR3 Unidad Tramitadora (si aplica)")
    dir3_oficina_contable: Optional[str] = Field(default="", description="Código DIR3 Oficina Contable (si aplica)")

    # Título Habilitante
    titulo_habilitante: Optional[str] = Field(default="", description="Título profesional habilitante (Ej. Ing. Telecomunicaciones, Arquitecto, Ingeniero Técnico, etc.)")

    updated_at: str = Field(default_factory=utc_now_iso)
