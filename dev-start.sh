#!/bin/bash

# Script para iniciar ambos servicios en desarrollo
# Backend (FastAPI) en puerto 8081
# Frontend (Vite) en puerto 5173

echo "➢ Iniciando EnomIA en desarrollo..."
echo ""

echo "📋 Instrucciones:"
echo "  Backend (FastAPI):  http://localhost:8081"
echo "  Frontend (Vite):    http://localhost:5173"
echo "  Frontend listado:   http://localhost:5173/app"
echo ""
echo "  El proxy de Vite redirige /api, /auth, /embed al backend automáticamente."
echo ""

echo "⚠️  Presiona Ctrl+C para detener ambos servicios."
echo ""

# Crear directorios de logs
mkdir -p .dev-logs

# Backend
echo "[1/2] Iniciando Backend FastAPI en puerto 8081..."
echo ""
cd "$(dirname "$0")"
source .venv/bin/activate
uvicorn web.app:app --host 127.0.0.1 --port 8081 --reload > .dev-logs/backend.log 2>&1 &
BACKEND_PID=$!
echo "✓ Backend PID: $BACKEND_PID"

sleep 2

# Frontend
echo "[2/2] Iniciando Frontend Vite en puerto 5173..."
echo ""
cd frontend-enomia
echo "✓ Frontend iniciando..."
echo ""
# Usar npm run dev directamente (Lovable conf de Vite)
npm run dev 2>&1

# Cleanup
kill $BACKEND_PID 2>/dev/null || true
echo "✓ Servicios detenidos."
