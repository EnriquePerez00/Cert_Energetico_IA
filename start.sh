#!/usr/bin/env bash
set -e

# Directorio raíz del script
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Activar entorno virtual
if [ -d ".venv" ]; then
    source .venv/bin/activate
elif [ -d "venv" ]; then
    source venv/bin/activate
else
    echo "⚠️  No se encontró la carpeta .venv ni venv. Asegúrate de haber instalado el entorno virtual."
fi

# Cargar variables de entorno de .env si existe
if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs) 2>/dev/null || true
fi

PORT="${PORT:-8000}"
HOST="${HOST:-127.0.0.1}"

echo "🚀 Iniciando Cert_Energetico_IA en http://${HOST}:${PORT}"
exec uvicorn web.app:app --reload --host "$HOST" --port "$PORT"
