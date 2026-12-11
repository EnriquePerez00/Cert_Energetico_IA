#!/usr/bin/env python3
"""Script para verificar que el título habilitante se propaga a expedientes."""

import sys
import json
from pathlib import Path

root_dir = Path(__file__).resolve().parent
sys.path.insert(0, str(root_dir))

from core.models.expediente import Expediente
from core.storage.sqlite_store import SQLiteCaseStore
from core.reports.docx_generator import build_informe_view_model

def main():
    """Verifica que el título habilitante se propague correctamente."""
    
    store = SQLiteCaseStore(data_dir=root_dir / "data")
    
    # Obtener el perfil del usuario
    user_profile = store.get_user_profile()
    print("📋 Perfil de Usuario Cargado:")
    print(f"   Nombre: {user_profile.nombre} {user_profile.apellidos}")
    print(f"   Título Habilitante: {user_profile.titulo_habilitante}")
    print()
    
    # Obtener todos los expedientes
    cases = store.list_all()
    total = len(cases)
    print(f"📊 Total de expedientes: {total}")
    print()
    
    if not cases:
        print("ℹ️  No hay expedientes en la base de datos.")
        print("Para crear un expediente de prueba, abre la aplicación web y crea uno.")
        return
    
    # Verificar el primer expediente
    first_case = cases[0]
    print(f"🔍 Verificando expediente: {first_case.id}")
    print(f"   Título: {first_case.titulo}")
    print(f"   Estado: {first_case.estado.value}")
    print()
    
    # Construir el modelo del informe técnico
    informe_vm = build_informe_view_model(first_case, user_profile=user_profile)
    
    print("📝 Datos del Técnico en Informe:")
    print(f"   Nombre: {informe_vm.get('tecnico_nombre', {}).get('value', 'N/A')}")
    print(f"   Titulación/Título Habilitante: {informe_vm.get('tecnico_titulacion', {}).get('value', 'N/A')}")
    print(f"   Fuente: {informe_vm.get('tecnico_titulacion', {}).get('source', 'N/A')}")
    print()
    
    if informe_vm.get('tecnico_titulacion', {}).get('value') == user_profile.titulo_habilitante:
        print("✅ VERIFICADO: El título habilitante se propaga correctamente al informe técnico")
    else:
        print("⚠️  El título habilitante no aparece en el informe técnico")

if __name__ == "__main__":
    main()
