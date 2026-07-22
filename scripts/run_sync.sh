#!/usr/bin/env bash
# Wrapper delgado para cron/systemd en Linux.
#
# Toda la logica de pasos, reintentos, ventana horaria y alertas vive en
# Python (afip_arca_sync.orchestration.runner), invocada a traves del CLI
# unificado. Este script solo resuelve rutas y llama al interprete correcto.
#
# Uso:
#   ./scripts/run_sync.sh <slug-del-perfil> [--headless|--no-headless]
#
# Ejemplo de crontab (cada hora, en horario laboral):
#   0 8-18 * * * /opt/afip-arca-sync/scripts/run_sync.sh mi-empresa >> /var/log/afip-arca-sync.log 2>&1

set -euo pipefail

PROFILE_SLUG="${1:?Uso: run_sync.sh <slug-del-perfil> [--headless|--no-headless]}"
shift || true

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PROJECT_DIR}/.venv/bin/python"

if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="python3"
fi

export PYTHONUTF8=1

cd "$PROJECT_DIR"
exec "$PYTHON_BIN" -m afip_arca_sync.cli run-all --profile "$PROFILE_SLUG" "$@"
