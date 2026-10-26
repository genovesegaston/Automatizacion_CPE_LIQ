"""Perfil de configuracion por empresa/CUIT y su almacenamiento en disco.

Cada perfil agrupa todo lo que antes vivia hardcodeado en config/settings.py
y en el codigo fuente (CUIT, rutas de credenciales, hoja de Google, nombres
de tabs, parametros de sincronizacion, razon social buscada en el portal
ARCA, notificaciones). Se guarda como un JSON en
`<home>/profiles/<slug>.json` (ver paths.py) para poder tener varias
empresas configuradas en la misma instalacion.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from afip_arca_sync.config import defaults, paths


@dataclass
class Profile:
    name: str
    slug: str = ""

    afip_environment: str = "prod"
    afip_cuit: str = ""
    afip_cert_path: str = ""
    afip_key_path: str = ""
    afip_key_passphrase: str = ""

    google_service_account_path: str = ""
    google_sheet_id: str = ""
    # Hoja de Google de prueba (copia de la de produccion) y destino activo
    # ("prod" o "test"). Ver `active_sheet_id()` y sheets/migration.py.
    google_sheet_id_test: str = ""
    sheet_target: str = "prod"
    sheet_names: Dict[str, str] = field(default_factory=lambda: dict(defaults.DEFAULT_SHEET_NAMES))

    sync_params: Dict[str, Any] = field(default_factory=lambda: dict(defaults.DEFAULT_SYNC_PARAMS))
    operating_hours: Dict[str, int] = field(default_factory=lambda: dict(defaults.DEFAULT_OPERATING_HOURS))

    arca_razon_social_candidates: List[str] = field(default_factory=list)
    arca_usuario_cuit: str = ""

    google_chat_webhook_url: str = ""
    alert_emails: List[str] = field(default_factory=list)

    request_timeout_seconds: int = defaults.DEFAULT_REQUEST_TIMEOUT_SECONDS

    # Override opcional para reutilizar un perfil de navegador Playwright ya
    # autenticado (util al migrar una instalacion existente, para no perder
    # la sesion de ARCA). Si esta vacio, se usa la ruta por defecto del perfil.
    browser_profile_dir_override: str = ""

    def __post_init__(self) -> None:
        if not self.slug:
            self.slug = paths.profile_slug(self.name)

    # -- rutas de trabajo del perfil -------------------------------------
    @property
    def cache_dir(self) -> Path:
        return paths.cache_dir(self.slug)

    @property
    def logs_dir(self) -> Path:
        return paths.logs_dir(self.slug)

    @property
    def data_dir(self) -> Path:
        return paths.data_dir(self.slug)

    @property
    def browser_profile_dir(self) -> Path:
        if self.browser_profile_dir_override:
            return Path(self.browser_profile_dir_override)
        return paths.browser_profile_dir(self.slug)

    # -- WSDL segun ambiente ----------------------------------------------
    def wsdl_wsaa(self) -> str:
        return defaults.AFIP_WSAA_WSDL[self.afip_environment]

    def wsdl_wscpe(self) -> str:
        return defaults.AFIP_WSCPE_WSDL[self.afip_environment]

    def wsdl_wslpg(self) -> str:
        return defaults.AFIP_WSLPG_WSDL[self.afip_environment]

    def wsdl_padron_a13(self) -> str:
        return defaults.AFIP_PADRON_A13_WSDL[self.afip_environment]

    # -- nombre de hoja por rol logico -------------------------------------
    def sheet_name(self, role: str) -> str:
        return self.sheet_names.get(role, defaults.DEFAULT_SHEET_NAMES.get(role, role))

    # -- hoja de Google destino (produccion / test) ------------------------
    def sheet_id_for(self, target: str) -> str:
        """ID de la hoja de Google para `target` ("prod" o "test")."""

        if target not in defaults.SHEET_TARGETS:
            raise ValueError(f"Destino de hoja invalido: {target!r}. Valores permitidos: prod, test.")

        sheet_id = self.google_sheet_id_test if target == "test" else self.google_sheet_id
        if not sheet_id.strip():
            raise ValueError(
                "Falta el ID de la hoja de Google de TEST en el perfil."
                if target == "test"
                else "Falta el ID de la hoja de Google de produccion en el perfil."
            )
        return sheet_id.strip()

    def active_sheet_id(self) -> str:
        return self.sheet_id_for(self.sheet_target)

    # -- validacion ---------------------------------------------------------
    def validation_errors(self) -> List[str]:
        errors: List[str] = []

        if not self.name.strip():
            errors.append("El perfil necesita un nombre.")

        if not self.afip_cuit.strip():
            errors.append("Falta el CUIT representado ante AFIP.")

        if self.afip_environment not in ("prod", "homo"):
            errors.append("El ambiente AFIP debe ser 'prod' u 'homo'.")

        if not self.afip_cert_path or not Path(self.afip_cert_path).exists():
            errors.append(f"No se encuentra el certificado AFIP: {self.afip_cert_path!r}")

        if not self.afip_key_path or not Path(self.afip_key_path).exists():
            errors.append(f"No se encuentra la clave privada AFIP: {self.afip_key_path!r}")

        if not self.google_service_account_path or not Path(self.google_service_account_path).exists():
            errors.append(
                f"No se encuentra el service account de Google: {self.google_service_account_path!r}"
            )

        if not self.google_sheet_id.strip():
            errors.append("Falta el ID (o link) de la hoja de calculo de Google.")

        if self.sheet_target not in defaults.SHEET_TARGETS:
            errors.append("El destino de hoja debe ser 'prod' o 'test'.")

        if self.sheet_target == "test" and not self.google_sheet_id_test.strip():
            errors.append("El destino activo es TEST pero falta el ID de la hoja de Google de prueba.")

        return errors

    def is_valid(self) -> bool:
        return not self.validation_errors()

    # -- serializacion --------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Profile":
        known_fields = {f for f in cls.__dataclass_fields__}
        filtered = {key: value for key, value in data.items() if key in known_fields}
        return cls(**filtered)


def extract_sheet_id_from_url(value: str) -> str:
    """Acepta tanto un sheet ID puro como el link completo de Google Sheets."""

    value = value.strip()

    marker = "/spreadsheets/d/"
    if marker in value:
        after = value.split(marker, 1)[1]
        return after.split("/", 1)[0]

    return value


class ProfileStore:
    """CRUD de perfiles persistidos como JSON en disco."""

    def __init__(self, base_dir: Optional[Path] = None):
        self.base_dir = base_dir or paths.profiles_dir()

    def _path_for(self, slug: str) -> Path:
        return self.base_dir / f"{slug}.json"

    def list_profiles(self) -> List[Profile]:
        profiles = []
        for file_path in sorted(self.base_dir.glob("*.json")):
            try:
                profiles.append(self._load_path(file_path))
            except Exception:  # noqa: BLE001 - un archivo corrupto/ajeno no debe romper el listado
                continue
        return profiles

    def list_slugs(self) -> List[str]:
        return [p.slug for p in self.list_profiles()]

    def _load_path(self, file_path: Path) -> Profile:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        return Profile.from_dict(data)

    def load(self, slug: str) -> Profile:
        file_path = self._path_for(slug)
        if not file_path.exists():
            raise FileNotFoundError(f"No existe el perfil '{slug}' en {self.base_dir}")
        return self._load_path(file_path)

    def exists(self, slug: str) -> bool:
        return self._path_for(slug).exists()

    def save(self, profile: Profile) -> Path:
        if not profile.slug:
            profile.slug = paths.profile_slug(profile.name)

        file_path = self._path_for(profile.slug)
        file_path.write_text(
            json.dumps(profile.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return file_path

    def delete(self, slug: str) -> None:
        file_path = self._path_for(slug)
        if file_path.exists():
            file_path.unlink()
