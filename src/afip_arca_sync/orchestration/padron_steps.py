"""Pasos de orquestacion para sincronizar el padron de CUIT (ws_sr_padron_a13).

Migrado desde `run_consultar_padron_cuit`, `run_sync_padron_cuit_from_cp` y
`run_sync_padron_cuit_from_lpg` de `src/sync_engine.py`.

Las dos funciones "from_X" del original estaban practicamente duplicadas
letra por letra: ambas leen una hoja origen, extraen CUIT unicos, comparan
contra `padron_cuit` existente, consultan solo los faltantes contra
`PadronA13Client` (con `time.sleep(0.2)` entre consultas para no saturar
AFIP) y reescriben `padron_cuit` completa. La unica diferencia real de
comportamiento es COMO se extraen los CUIT de la hoja origen:

- `from_cp`: solo mira columnas conocidas de la hoja CP
  (CUIT_DESTINO, CUIT_DESTINATARIO, CUIT_TRANSPORTISTA, CUIT_TRANSPORTE,
  CUIT_CHOFER). No inspecciona RAW_JSON.
- `from_lpg`: ademas de columnas conocidas de la hoja LPG
  (CUIT_COMPRADOR, CUIT_CONTRAPARTE, CUIT_EMISOR, CUIT_VENDEDOR), tambien
  parsea RAW_JSON y busca recursivamente cualquier clave que contenga
  "cuit" (`collect_cuits_from_json`), porque en LPG el CUIT de la
  contraparte no siempre queda expuesto en una columna plana.

Esa diferencia se preserva integramente via el parametro `search_raw_json`
de `sync_padron_cuit_from_source`.

Nota: el original, al terminar `run_sync_padron_cuit_from_cp`, tambien
llamaba a `run_update_cpe_lector()` para refrescar razones sociales en
cpe_lector (asi lo documentaba el propio `.ps1`: "consulta solo CUIT
faltantes y actualiza cpe_lector al finalizar"). Se preserva ese
encadenamiento aqui mismo.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Set

from afip_arca_sync.afip.padron import (
    PADRON_CUIT_COLUMNS,
    PadronA13Client,
    build_padron_client,
    normalize_padron_response,
)
from afip_arca_sync.common.text_utils import normalize_key
from afip_arca_sync.config.profile import Profile
from afip_arca_sync.sheets.client import build_sheets_client
from afip_arca_sync.sheets.sync_engine import SyncResult

logger = logging.getLogger(__name__)


def run_consultar_padron_cuit(profile: Profile, cuit: str) -> Dict[str, Any]:
    """Consulta una CUIT puntual en padron A13 y devuelve la respuesta normalizada."""

    logger.info("Consultando padron CUIT.")
    logger.info("CUIT: %s", cuit)

    client = build_padron_client(profile)
    response = client.consultar_cuit(cuit)

    normalized = normalize_padron_response(cuit=cuit, response=response)

    logger.info("Respuesta normalizada: %s", json.dumps(normalized, indent=4, ensure_ascii=False))

    return normalized


def _collect_cuits_from_json(value: Any) -> Set[str]:
    """Busca recursivamente cualquier clave que contenga "cuit" dentro de un JSON parseado."""

    cuits: Set[str] = set()

    if isinstance(value, dict):
        for key, nested_value in value.items():
            key_lower = str(key).lower()

            if "cuit" in key_lower:
                cuit = normalize_key(nested_value)

                if cuit and cuit.isdigit() and len(cuit) == 11:
                    cuits.add(cuit)

            cuits.update(_collect_cuits_from_json(nested_value))

    elif isinstance(value, list):
        for item in value:
            cuits.update(_collect_cuits_from_json(item))

    return cuits


def _extract_cuits_from_rows(
    rows: List[Dict[str, Any]],
    cuit_field_candidates: List[str],
    search_raw_json: bool,
) -> List[str]:
    cuit_set: Set[str] = set()

    for row in rows:
        if search_raw_json:
            raw_json = str(row.get("RAW_JSON", "")).strip()

            if raw_json:
                try:
                    data = json.loads(raw_json)
                    cuit_set.update(_collect_cuits_from_json(data))
                except Exception:
                    pass

        for field in cuit_field_candidates:
            cuit = normalize_key(row.get(field, ""))

            if cuit and cuit.isdigit() and len(cuit) == 11:
                cuit_set.add(cuit)

    return sorted(cuit_set)


def sync_padron_cuit_from_source(
    profile: Profile,
    source_sheet_role: str,
    cuit_field_candidates: List[str],
    search_raw_json: bool = False,
) -> SyncResult:
    """Logica comun para sincronizar `padron_cuit` a partir de una hoja origen.

    Flujo (identico al de ambas funciones originales):
    1. Lee la hoja origen (`profile.sheet_name(source_sheet_role)`).
    2. Extrae CUIT unicos (columnas conocidas + opcionalmente RAW_JSON).
    3. Lee padron_cuit existente.
    4. Consulta solo los CUIT faltantes contra ws_sr_padron_a13, con
       `time.sleep(0.2)` entre consultas (throttling intencional para no
       saturar AFIP).
    5. Reescribe padron_cuit completa (existentes + nuevas).
    """

    sheets_client = build_sheets_client(profile)

    source_sheet_name = profile.sheet_name(source_sheet_role)
    source_rows = sheets_client.read_sheet_as_dicts(source_sheet_name)
    logger.info("Registros leidos desde %s: %s", source_sheet_name, len(source_rows))

    cuit_list = _extract_cuits_from_rows(source_rows, cuit_field_candidates, search_raw_json)
    logger.info("CUIT unicos detectados en %s: %s", source_sheet_name, len(cuit_list))

    padron_sheet_name = profile.sheet_name("padron_cuit")

    try:
        existing_rows = sheets_client.read_sheet_as_dicts(padron_sheet_name)
    except Exception:
        existing_rows = []
        logger.warning("No se pudo leer %s. Se crea desde cero.", padron_sheet_name)

    existing_index: Dict[str, Dict[str, Any]] = {}

    for row in existing_rows:
        cuit = normalize_key(row.get("CUIT", ""))

        if cuit:
            existing_index[cuit] = row

    faltantes = [cuit for cuit in cuit_list if cuit not in existing_index]

    logger.info("CUIT ya existentes en %s: %s", padron_sheet_name, len(existing_index))
    logger.info("CUIT faltantes a consultar: %s", len(faltantes))

    new_rows: List[Dict[str, Any]] = []

    if faltantes:
        client: PadronA13Client = build_padron_client(profile)

        for index, cuit in enumerate(faltantes, start=1):
            logger.info("Consultando CUIT %s/%s: %s", index, len(faltantes), cuit)

            try:
                response = client.consultar_cuit(cuit)
                normalized = normalize_padron_response(cuit=cuit, response=response)

                new_rows.append(normalized)

                logger.info(
                    "CUIT consultado correctamente: %s | %s",
                    cuit, normalized.get("RAZON_SOCIAL", ""),
                )

            except Exception as exc:
                error_row = {
                    "CUIT": cuit,
                    "RAZON_SOCIAL": "",
                    "TIPO_PERSONA": "",
                    "ESTADO": "ERROR",
                    "FUENTE": "ws_sr_padron_a13",
                    "FECHA_CONSULTA": "",
                    "RAW_JSON": str(exc),
                }

                new_rows.append(error_row)

                logger.error("ERROR consultando CUIT %s: %s", cuit, exc)

            time.sleep(0.2)

    final_index = dict(existing_index)

    for row in new_rows:
        cuit = normalize_key(row.get("CUIT", ""))

        if cuit:
            final_index[cuit] = row

    final_rows = [final_index[cuit] for cuit in sorted(final_index.keys())]

    logger.info("Registros finales en %s: %s", padron_sheet_name, len(final_rows))

    sheets_client.replace_sheet_values(
        sheet_name=padron_sheet_name,
        headers=PADRON_CUIT_COLUMNS,
        rows=final_rows,
    )

    logger.info("Hoja %s actualizada correctamente.", padron_sheet_name)

    errors_count = sum(1 for row in new_rows if row.get("ESTADO") == "ERROR")
    already_present = len(cuit_list) - len(faltantes)

    return SyncResult(
        run_id="",
        sheet_name=padron_sheet_name,
        key_field="CUIT",
        inserted=len(new_rows) - errors_count,
        updated=0,
        unchanged=already_present,
        errors=errors_count,
    )


# CUIT candidatos en la hoja CP (Carta de Porte). No requiere inspeccionar RAW_JSON.
CP_CUIT_FIELD_CANDIDATES = [
    "CUIT_DESTINO",
    "CUIT_DESTINATARIO",
    "CUIT_TRANSPORTISTA",
    "CUIT_TRANSPORTE",
    "CUIT_CHOFER",
]

# CUIT candidatos en la hoja LPG. Ademas se inspecciona RAW_JSON (ver
# `search_raw_json=True` en `run_sync_padron_cuit_from_lpg`) porque el CUIT
# de la contraparte no siempre queda expuesto en una columna plana,
# especialmente en ajustes.
LPG_CUIT_FIELD_CANDIDATES = [
    "CUIT_COMPRADOR",
    "CUIT_CONTRAPARTE",
    "CUIT_EMISOR",
    "CUIT_VENDEDOR",
]


def run_sync_padron_cuit_from_cp(profile: Profile) -> SyncResult:
    """Sincroniza padron_cuit a partir de los CUIT detectados en CP."""

    from afip_arca_sync.orchestration import cpe_steps

    logger.info("Iniciando sincronizacion de padron_cuit desde CP.")

    result = sync_padron_cuit_from_source(
        profile,
        source_sheet_role="cp",
        cuit_field_candidates=CP_CUIT_FIELD_CANDIDATES,
        search_raw_json=False,
    )

    logger.info("Actualizando cpe_lector con razones sociales.")
    cpe_steps.run_update_cpe_lector(profile)

    return result


def run_sync_padron_cuit_from_lpg(profile: Profile) -> SyncResult:
    """Sincroniza padron_cuit a partir de los CUIT detectados en LPG.

    Toma principalmente:
    - liquidacion.cuitComprador (via busqueda recursiva en RAW_JSON)
    - posibles CUIT alternativos en RAW_JSON para ajustes
    """

    logger.info("Iniciando sincronizacion de padron_cuit desde LPG.")

    return sync_padron_cuit_from_source(
        profile,
        source_sheet_role="lpg",
        cuit_field_candidates=LPG_CUIT_FIELD_CANDIDATES,
        search_raw_json=True,
    )


# CUIT candidatos en la hoja CERT. Tambien se inspecciona RAW_JSON para tomar
# corredor y remitente comercial, que no tienen columna propia.
CERT_CUIT_FIELD_CANDIDATES = [
    "CUIT_DEPOSITARIO",
    "CUIT_TITULAR_PLANTA",
    "CUIT_RECEPTOR",
    "CUIT_DEPOSITANTE",
]


def run_sync_padron_cuit_from_cert(profile: Profile) -> SyncResult:
    """Sincroniza padron_cuit a partir de los CUIT detectados en CERT
    (depositario, titular de planta, receptor de transferencias, corredor)."""

    logger.info("Iniciando sincronizacion de padron_cuit desde CERT.")

    return sync_padron_cuit_from_source(
        profile,
        source_sheet_role="cert",
        cuit_field_candidates=CERT_CUIT_FIELD_CANDIDATES,
        search_raw_json=True,
    )
