"""Copia de hojas entre la hoja de Google de produccion y la de test del perfil.

Flujo de trabajo previsto:
1. `copy-sheets --from prod --to test`: prepara la hoja de TEST con los datos
   base de produccion (CP, LPG, padron, diccionarios: ver
   `defaults.ROLES_BASE_PARA_TEST`).
2. Se corren los pasos de certificados con `--sheet-target test` y se
   validan los resultados en la hoja de TEST.
3. `copy-sheets --from test --to prod --confirm`: migra a produccion las hojas
   generadas por el modulo de certificados (`defaults.ROLES_CERTIFICADOS`).

La copia es por valores: se leen sin formato (numeros como numeros, fechas
como texto) y se escriben como USER_ENTERED, asi Google Sheets vuelve a
interpretar fechas y numeros en la hoja destino. Reemplaza por completo el
contenido de cada tab destino (no borra la pestana, asi no se rompen formulas
de otras hojas que la referencien).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

from afip_arca_sync.config import defaults
from afip_arca_sync.sheets.client import build_sheets_client

logger = logging.getLogger(__name__)

# Filas por llamada de escritura (evita requests demasiado grandes con RAW_JSON).
CHUNK_ROWS = 1000


class MigrationError(Exception):
    pass


@dataclass
class CopyResult:
    role: str
    source_sheet: str
    dest_sheet: str
    rows: int


def default_roles(source: str, dest: str) -> List[str]:
    if source == "prod" and dest == "test":
        return list(defaults.ROLES_BASE_PARA_TEST)
    return list(defaults.ROLES_CERTIFICADOS)


def copy_roles(
    profile,
    source: str,
    dest: str,
    roles: Optional[List[str]] = None,
    confirm: bool = False,
    source_client=None,
    dest_client=None,
) -> List[CopyResult]:
    """Copia los tabs de `roles` de la hoja `source` a la hoja `dest` ("prod"/"test").

    Escribir en produccion exige `confirm=True`.
    """

    if source == dest:
        raise MigrationError("El origen y el destino de la copia no pueden ser la misma hoja.")

    for target in (source, dest):
        if target not in defaults.SHEET_TARGETS:
            raise MigrationError(f"Hoja invalida: {target!r}. Valores permitidos: prod, test.")

    if dest == "prod" and not confirm:
        raise MigrationError(
            "La copia hacia la hoja de PRODUCCION reemplaza el contenido de sus tabs. "
            "Repetir con --confirm para confirmar."
        )

    if profile.sheet_id_for(source) == profile.sheet_id_for(dest):
        raise MigrationError("La hoja de TEST y la de produccion tienen el mismo ID en el perfil.")

    roles = roles or default_roles(source, dest)
    unknown = [role for role in roles if role not in defaults.DEFAULT_SHEET_NAMES]
    if unknown:
        raise MigrationError(f"Roles de hoja desconocidos: {unknown}. Validos: {list(defaults.DEFAULT_SHEET_NAMES)}")

    source_client = source_client or build_sheets_client(profile, target=source)
    dest_client = dest_client or build_sheets_client(profile, target=dest)

    results: List[CopyResult] = []

    for role in roles:
        sheet_name = profile.sheet_name(role)
        values = source_client.read_range(f"{sheet_name}!A:ZZ", unformatted=True)

        if not values:
            logger.warning("La hoja %s esta vacia o no existe en %s. Se omite.", sheet_name, source.upper())
            continue

        dest_client.ensure_sheet_exists(sheet_name)
        dest_client.clear_range(f"{sheet_name}!A:ZZ")

        for start in range(0, len(values), CHUNK_ROWS):
            chunk = values[start:start + CHUNK_ROWS]
            dest_client.write_range(f"{sheet_name}!A{start + 1}", chunk)

        results.append(CopyResult(role=role, source_sheet=sheet_name, dest_sheet=sheet_name, rows=len(values) - 1))
        logger.info("Copiada hoja %s: %s filas de datos (%s -> %s).", sheet_name, len(values) - 1, source, dest)

    resumen: Dict[str, int] = {result.dest_sheet: result.rows for result in results}
    dest_client.ensure_sheet_exists(profile.sheet_name("log"))
    dest_client.write_log(
        log_sheet_name=profile.sheet_name("log"),
        modulo="COPIA_HOJAS",
        estado="OK",
        insertados=sum(resumen.values()),
        mensaje=f"Copia {source.upper()} -> {dest.upper()}. Filas por hoja={resumen}.",
    )

    return results
