"""
Modulo de logging del proyecto.

Objetivo:
- Registrar eventos de ejecucion.
- Guardar errores.
- Facilitar auditoria tecnica del proceso.
"""

import logging
from pathlib import Path
from config.settings import LOG_LEVEL


def setup_logger():
    """
    Configura el logger general del proyecto.

    El log se guarda en:
    logs/app.log

    Tambien imprime mensajes en consola para facilitar pruebas locales.
    """

    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)

    log_file = log_dir / "app.log"

    logger = logging.getLogger("macondo_afip_sync")
    logger.setLevel(getattr(logging, LOG_LEVEL.upper(), logging.INFO))

    # Evita duplicar handlers si el modulo se importa mas de una vez
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger