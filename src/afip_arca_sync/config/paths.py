"""Resolucion de rutas de la aplicacion.

Todo lo que la app necesita persistir (perfiles, credenciales sugeridas,
cache de tickets AFIP, logs, HTML temporales de Playwright) vive bajo un
unico directorio base, resuelto asi:

1. Variable de entorno AFIP_ARCA_SYNC_HOME, si esta definida (util para
   despliegues en servidor, ej. /opt/afip-arca-sync/data).
2. Carpeta de datos de usuario del sistema operativo (via platformdirs):
   - Windows: %APPDATA%\\afip-arca-sync
   - Linux:   ~/.local/share/afip-arca-sync
   - macOS:   ~/Library/Application Support/afip-arca-sync

Cada perfil tiene ademas su propio subdirectorio para cache/logs/data/perfil
de navegador, de forma que dos empresas configuradas en la misma PC no
mezclen sus tickets de acceso ni sus logs.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import platformdirs

APP_NAME = "afip-arca-sync"


def get_home_dir() -> Path:
    override = os.getenv("AFIP_ARCA_SYNC_HOME")
    if override:
        home = Path(override).expanduser().resolve()
    else:
        home = Path(platformdirs.user_data_dir(APP_NAME, appauthor=False))

    home.mkdir(parents=True, exist_ok=True)
    return home


def profiles_dir() -> Path:
    path = get_home_dir() / "profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def profile_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "perfil"


def profile_home(slug: str) -> Path:
    path = get_home_dir() / "profile_data" / slug
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir(slug: str) -> Path:
    path = profile_home(slug) / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir(slug: str) -> Path:
    path = profile_home(slug) / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def data_dir(slug: str) -> Path:
    path = profile_home(slug) / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def browser_profile_dir(slug: str) -> Path:
    path = profile_home(slug) / "browser_profile"
    path.mkdir(parents=True, exist_ok=True)
    return path
