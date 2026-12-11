#!/usr/bin/env bash
set -e

# Colores para output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Directorio raíz del script
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║  🚀 Iniciando Cert_Energetico_IA             ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"

# Activar entorno virtual
if [ -d ".venv" ]; then
    source .venv/bin/activate
    echo -e "${GREEN}✓ Entorno virtual activado${NC}"
elif [ -d "venv" ]; then
    source venv/bin/activate
    echo -e "${GREEN}✓ Entorno virtual activado${NC}"
else
    echo -e "${YELLOW}⚠️  No se encontró .venv ni venv${NC}"
fi

# Cargar variables de entorno
if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs) 2>/dev/null || true
fi

# Puertos
BACKEND_PORT="${BACKEND_PORT:-8081}"
BACKEND_HOST="${BACKEND_HOST:-127.0.0.1}"
FRONTEND_PORT="${FRONTEND_PORT:-5174}"

echo ""
echo -e "${BLUE}📋 Configuración:${NC}"
echo -e "   Backend:  http://${BACKEND_HOST}:${BACKEND_PORT}"
echo -e "   Frontend: http://localhost:${FRONTEND_PORT}"
echo ""

# Limpiar puertos si están en uso
echo -e "${YELLOW}🧹 Limpiando puertos...${NC}"
lsof -i :${BACKEND_PORT} 2>/dev/null | grep -v COMMAND | awk '{print $2}' | xargs kill -9 2>/dev/null || true
lsof -i :${FRONTEND_PORT} 2>/dev/null | grep -v COMMAND | awk '{print $2}' | xargs kill -9 2>/dev/null || true
sleep 1

# Función para manejar señales
cleanup() {
    echo ""
    echo -e "${YELLOW}📛 Deteniendo procesos...${NC}"
    kill $BACKEND_PID 2>/dev/null || true
    kill $FRONTEND_PID 2>/dev/null || true
    exit 0
}

trap cleanup EXIT INT TERM

# Iniciar Backend
echo -e "${BLUE}🔵 Iniciando Backend...${NC}"
python -m uvicorn web.app:app --host "$BACKEND_HOST" --port "$BACKEND_PORT" --reload > /tmp/backend.log 2>&1 &
BACKEND_PID=$!
echo -e "${GREEN}✓ Backend PID: $BACKEND_PID${NC}"

# Esperar a que el backend esté listo
sleep 3

# Iniciar Frontend
echo -e "${BLUE}🟢 Iniciando Frontend...${NC}"
cd frontend-enomia
npm run dev > /tmp/frontend.log 2>&1 &
FRONTEND_PID=$!
echo -e "${GREEN}✓ Frontend PID: $FRONTEND_PID${NC}"
cd ..

echo ""
echo -e "${GREEN}╔════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║         ✨ Ambos procesos iniciados ✨          ║${NC}"
echo -e "${GREEN}╚════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "${BLUE}📍 URLs:${NC}"
echo -e "   🌐 Frontend:  ${BLUE}http://localhost:${FRONTEND_PORT}/app${NC}"
echo -e "   🔌 Backend:   ${BLUE}http://${BACKEND_HOST}:${BACKEND_PORT}${NC}"
echo ""
echo -e "${YELLOW}📋 Logs:${NC}"
echo -e "   Backend:  tail -f /tmp/backend.log"
echo -e "   Frontend: tail -f /tmp/frontend.log"
echo ""
echo -e "${YELLOW}⚠️  Presiona Ctrl+C para detener ambos procesos${NC}"
echo ""

# Mantener el script corriendo
wait
