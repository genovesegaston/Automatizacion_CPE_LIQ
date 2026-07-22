"""Alertas de fallos de sincronizacion via Google Chat.

Reemplaza la funcion `Send-GoogleChatAlert` que vivia en el `.ps1` original
(Windows-only) por una version Python multiplataforma, para que el mismo
codigo sirva tanto en Task Scheduler (Windows) como en cron/systemd (Linux).
"""

from __future__ import annotations

import logging

import requests

logger = logging.getLogger(__name__)


def send_google_chat_alert(webhook_url: str, title: str, message: str) -> bool:
    """Envia una alerta a un webhook de Google Chat. Devuelve True si se envio."""

    if not webhook_url:
        logger.info("Google Chat webhook no configurado. Se omite alerta: %s", title)
        return False

    payload = {"text": f"*{title}*\n{message}"}

    try:
        response = requests.post(webhook_url, json=payload, timeout=15)
        response.raise_for_status()
        logger.info("Alerta enviada a Google Chat: %s", title)
        return True
    except Exception as exc:  # noqa: BLE001 - una alerta fallida no debe frenar el flujo principal
        logger.warning("Error enviando alerta a Google Chat: %s", exc)
        return False
