"""Migra una configuracion legacy basada en `.env` a un Profile.

La version anterior de esta herramienta (una instalacion por empresa,
un solo `.env`) leia toda su configuracion de variables de entorno. Este
modulo permite importar ese `.env` como el primer perfil de una instalacion
que ya soporta multiples empresas, sin que el usuario tenga que re-tipear
credenciales.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from dotenv import dotenv_values

from afip_arca_sync.config.profile import Profile


def load_legacy_profile(
    env_path: str | Path,
    *,
    profile_name: str,
    arca_razon_social_candidates: Optional[List[str]] = None,
) -> Profile:
    """Construye un Profile a partir de un archivo `.env` en formato legacy.

    `env_path` debe apuntar al `.env` original. Las rutas relativas que
    contenga (AFIP_CERT_PATH, AFIP_KEY_PATH, GOOGLE_SERVICE_ACCOUNT_PATH) se
    resuelven relativas al directorio que contiene el `.env`.
    """

    env_path = Path(env_path).expanduser().resolve()
    if not env_path.exists():
        raise FileNotFoundError(f"No existe el archivo .env legacy: {env_path}")

    values = dotenv_values(env_path)
    base_dir = env_path.parent

    def resolved(key: str) -> str:
        raw = (values.get(key) or "").strip()
        if not raw:
            return ""
        path = Path(raw)
        if not path.is_absolute():
            path = base_dir / path
        return str(path)

    profile = Profile(
        name=profile_name,
        afip_environment=(values.get("AFIP_ENV") or "prod").lower(),
        afip_cuit=(values.get("AFIP_CUIT") or "").strip(),
        afip_cert_path=resolved("AFIP_CERT_PATH"),
        afip_key_path=resolved("AFIP_KEY_PATH"),
        afip_key_passphrase=(values.get("AFIP_KEY_PASSPHRASE") or "").strip(),
        google_service_account_path=resolved("GOOGLE_SERVICE_ACCOUNT_PATH"),
        google_sheet_id=(values.get("GOOGLE_SHEET_ID") or "").strip(),
        google_chat_webhook_url=(values.get("GOOGLE_CHAT_WEBHOOK_URL") or "").strip(),
        arca_usuario_cuit=(values.get("AFIP_CUIT") or "").strip(),
    )

    alert_emails = (values.get("ALERT_EMAILS") or "").strip()
    if alert_emails:
        profile.alert_emails = [email.strip() for email in alert_emails.split(",") if email.strip()]

    if arca_razon_social_candidates:
        profile.arca_razon_social_candidates = list(arca_razon_social_candidates)

    legacy_browser_profile = base_dir / "secrets" / "playwright_arca_profile"
    if legacy_browser_profile.exists():
        profile.browser_profile_dir_override = str(legacy_browser_profile)

    timeout = (values.get("AFIP_REQUEST_TIMEOUT_SECONDS") or "").strip()
    if timeout.isdigit():
        profile.request_timeout_seconds = int(timeout)

    return profile
