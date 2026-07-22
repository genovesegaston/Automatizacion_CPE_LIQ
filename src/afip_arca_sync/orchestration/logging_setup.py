"""Configuracion de logging para una corrida del CLI/orquestador.

Cada perfil escribe sus propios logs bajo `<home>/profile_data/<slug>/logs/`
(ver `config/paths.py`), con rotacion para no acumular archivos indefinidamente
como pasaba con la version original (un `.log` nuevo por cada ejecucion,
nunca purgado).
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_ROOT_NAME = "afip_arca_sync"


def setup_logging(logs_dir: str | Path, log_level: str = "INFO", console: bool = True) -> logging.Logger:
    """Configura el logger raiz "afip_arca_sync" con handler de archivo rotativo.

    Idempotente: si ya tiene handlers configurados, los reutiliza en vez de
    duplicarlos (relevante si se llama mas de una vez en el mismo proceso).
    """

    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(LOGGER_ROOT_NAME)
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    if logger.handlers:
        return logger

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")

    file_handler = RotatingFileHandler(
        logs_dir / "afip_arca_sync.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger
