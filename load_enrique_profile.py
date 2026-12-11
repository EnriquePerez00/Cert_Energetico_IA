#!/usr/bin/env python3
"""Script para cargar datos de usuario de ejemplo: Enrique Pérez con título habilitante."""

import sys
from pathlib import Path

# Agregar el directorio raíz al path
root_dir = Path(__file__).resolve().parent
sys.path.insert(0, str(root_dir))

from core.models.user_profile import PerfilUsuario
from core.storage.sqlite_store import SQLiteCaseStore

def main():
    """Carga datos de Enrique Pérez con Ing. Telecomunicaciones."""
    
    store = SQLiteCaseStore(data_dir=root_dir / "data")
    
    # Crear perfil de Enrique Pérez
    enrique_profile = PerfilUsuario(
        nombre="Enrique",
        apellidos="Pérez",
        numero_colegiado="COAC-45821",
        nif="12345678Z",
        titulo_habilitante="Ing. Telecomunicaciones",
        factura_empresa=False,
        razon_social="",
        cif="",
        domicilio_social="",
        codigo_postal="",
        municipio_fiscal="",
        provincia_fiscal="",
        iban="",
        email_facturacion="enrique.perez@example.com",
        telefono="",
        dir3_organo_gestor="",
        dir3_unidad_tramitadora="",
        dir3_oficina_contable="",
    )
    
    # Guardar perfil
    saved = store.save_user_profile(enrique_profile)
    
    print("✅ Perfil de Enrique Pérez cargado exitosamente:")
    print(f"   Nombre: {saved.nombre} {saved.apellidos}")
    print(f"   Número Colegiado: {saved.numero_colegiado}")
    print(f"   NIF: {saved.nif}")
    print(f"   Título Habilitante: {saved.titulo_habilitante}")
    print(f"   Email Facturación: {saved.email_facturacion}")
    print(f"   Actualizado: {saved.updated_at}")

if __name__ == "__main__":
    main()
