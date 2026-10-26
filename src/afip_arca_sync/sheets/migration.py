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
interpretar fechas y numeros en la hoja destino. Las fechas-hora cuyo formato
visible solo muestra la fecha se copian con la hora (ver `restaurar_horas`).
Reemplaza por completo el contenido de cada tab destino (no borra la pestana,
asi no se rompen formulas de otras hojas que la referencien).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from afip_arca_sync.config import defaults
from afip_arca_sync.sheets.client import build_sheets_client

logger = logging.getLogger(__name__)

# Filas por llamada de escritura (evita requests demasiado grandes con RAW_JSON).
CHUNK_ROWS = 1000

# Dia 0 de los numeros de serie de fecha de Google Sheets.
SHEETS_EPOCH = datetime(1899, 12, 30)
SEGUNDOS_POR_DIA = 86400


class MigrationError(Exception):
    pass


@dataclass
class CopyResult:
    role: str
    source_sheet: str
    dest_sheet: str
    rows: int


def restaurar_horas(values: List[List[Any]], serial_values: List[List[Any]]) -> int:
    """Completa la hora de las celdas fecha-hora cuyo formato visible solo muestra la fecha.

    `values` es el rango leido con las fechas como texto formateado (ej.
    "27/6/2026") y `serial_values` el mismo rango con las fechas como numero
    de serie (ej. 46200.428). Una celda es fecha si en la primera lectura es
    texto y en la segunda es numero. Si el serie tiene hora y el texto no la
    muestra, se reemplaza en `values` por "yyyy-mm-dd HH:MM:SS", que
    USER_ENTERED interpreta como fecha-hora en cualquier locale.

    Devuelve la cantidad de celdas corregidas.
    """

    corregidas = 0

    for row_index, row in enumerate(values):
        serial_row = serial_values[row_index] if row_index < len(serial_values) else []

        for col_index, value in enumerate(row):
            serial = serial_row[col_index] if col_index < len(serial_row) else None
            if not isinstance(value, str) or isinstance(serial, bool) or not isinstance(serial, (int, float)):
                continue

            segundos = round(serial * SEGUNDOS_POR_DIA)
            if segundos % SEGUNDOS_POR_DIA == 0 or ":" in value:
                continue

            row[col_index] = (SHEETS_EPOCH + timedelta(seconds=segundos)).strftime("%Y-%m-%d %H:%M:%S")
            corregidas += 1

    return corregidas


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

        serial_values = source_client.read_range(f"{sheet_name}!A:ZZ", unformatted=True, serial_dates=True)
        horas = restaurar_horas(values, serial_values)
        if horas:
            logger.info("Hoja %s: %s fechas copiadas con la hora que su formato no muestra.", sheet_name, horas)

        # Todo lo que puede fallar se hace antes de limpiar el destino, para no
        # dejar el tab vacio o truncado si algo sale mal.
        dest_client.ensure_sheet_exists(sheet_name)
        dest_client.ensure_grid_size(sheet_name, len(values), max(len(row) for row in values))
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
