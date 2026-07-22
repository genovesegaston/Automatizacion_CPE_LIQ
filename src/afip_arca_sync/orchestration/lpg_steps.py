"""Pasos de orquestacion para LPG/LSG (Liquidacion Primaria/Secundaria de Granos).

Migrado desde las funciones `run_sync_lpg_coe`, `run_sync_lsg_coe`,
`run_sync_lpg_html`, `run_sync_lpg_web`, `run_sync_lpg_web_auto` y
`run_update_lpg_lector` de `src/sync_engine.py` (monolito con configuracion
global). Aqui cada paso recibe un `Profile` explicito: nada de variables
globales, nada de `GoogleSheetsClient()`/`WslpgClient()` sin parametros, nada
de nombres de hoja hardcodeados ("LPG", "LSG", etc.) fuera de
`profile.sheet_name(...)`.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

from afip_arca_sync.afip.wsn_client import build_wslpg_client
from afip_arca_sync.config.profile import Profile
from afip_arca_sync.lpg.html_parser import parse_lpg_recibidas_file
from afip_arca_sync.lpg.lector import LPG_LECTOR_COLUMNS, build_lpg_lector_rows
from afip_arca_sync.lpg.normalizers import (
    LPG_FIELDS_TO_COMPARE,
    LSG_FIELDS_TO_COMPARE,
    normalize_lpg,
    normalize_lpg_ajuste,
    normalize_lsg,
)
from afip_arca_sync.lpg.web_login import run_login_and_query
from afip_arca_sync.sheets.client import build_sheets_client
from afip_arca_sync.sheets.sync_engine import SheetSyncEngine, SyncResult

logger = logging.getLogger(__name__)

# Campos adicionales que la version original comparaba solo al sincronizar
# LPG desde HTML (incluyen metadatos de enriquecimiento del HTML de ARCA y
# los campos propios de un ajuste). `LPG_FIELDS_TO_COMPARE` cubre el caso
# comun (consulta directa por COE); para el flujo HTML se extiende con estos.
LPG_HTML_EXTRA_FIELDS_TO_COMPARE = [
    "FUENTE_SYNC",
    "ESTADO_HTML",
    "LIQ_CODIGO_HTML",
    "TIPO_AJUSTE",
    "PTO_EMISION",
    "NRO_ORDEN",
    "NRO_CONTRATO",
    "COE_AJUSTADO",
]


def run_sync_lpg_coe(profile: Profile, coe: int) -> SyncResult:
    """Consulta una LPG real por COE, la normaliza y la sincroniza contra Google Sheets.

    Flujo:
    1. Consulta WSLPG liquidacionXCoeConsultar.
    2. Normaliza la respuesta.
    3. Inserta o actualiza en hoja LPG usando COE como clave.
    """

    wslpg = build_wslpg_client(profile)

    raw_response = wslpg.consultar_lpg_por_coe(coe=coe, pdf="N")

    if raw_response.get("errores"):
        raise ValueError(f"AFIP devolvio errores para LPG COE {coe}: {raw_response.get('errores')}")

    normalized_record = normalize_lpg(raw_response)

    sheets = build_sheets_client(profile)
    engine = SheetSyncEngine(sheets, log_sheet_name=profile.sheet_name("log"))

    result = engine.sync_records(
        sheet_name=profile.sheet_name("lpg"),
        key_field="COE",
        records=[normalized_record],
        fields_to_compare=LPG_FIELDS_TO_COMPARE,
        module_name="SYNC_LPG_COE",
    )

    logger.info("Sincronizacion LPG por COE finalizada. %s", result)
    return result


def run_sync_lsg_coe(profile: Profile, coe: int) -> SyncResult:
    """Consulta una LSG real por COE, la normaliza y la sincroniza contra Google Sheets.

    Flujo:
    1. Consulta WSLPG lsgConsultarXCoe.
    2. Normaliza la respuesta.
    3. Inserta o actualiza en hoja LSG usando COE como clave.
    """

    wslpg = build_wslpg_client(profile)

    raw_response = wslpg.consultar_lsg_por_coe(coe=coe, pdf="N")

    if raw_response.get("errores"):
        raise ValueError(f"AFIP devolvio errores para LSG COE {coe}: {raw_response.get('errores')}")

    normalized_record = normalize_lsg(raw_response)

    sheets = build_sheets_client(profile)
    engine = SheetSyncEngine(sheets, log_sheet_name=profile.sheet_name("log"))

    result = engine.sync_records(
        sheet_name=profile.sheet_name("lsg"),
        key_field="COE",
        records=[normalized_record],
        fields_to_compare=LSG_FIELDS_TO_COMPARE,
        module_name="SYNC_LSG_COE",
    )

    logger.info("Sincronizacion LSG por COE finalizada. %s", result)
    return result


def run_sync_lpg_html(profile: Profile, html_path: str) -> SyncResult | None:
    """Sincroniza Liquidaciones Primarias de Granos recibidas desde un HTML descargado de ARCA.

    Flujo:
    1. Parsear HTML de ARCA buscarLiquidacionesPendientes.do.
    2. Extraer COE de liquidaciones recibidas.
    3. Consultar WSLPG por cada COE.
    4. Normalizar respuesta.
    5. Insertar o actualizar en hoja LPG usando COE como clave.

    Preserva el manejo del error AFIP "1861": cuando `consultar_lpg_por_coe`
    devuelve ese codigo de error significa que el COE en realidad corresponde
    a un ajuste, por lo que hay que reconsultar con
    `consultar_ajuste_lpg_por_coe` y normalizar con `normalize_lpg_ajuste`.
    """

    items = parse_lpg_recibidas_file(html_path)

    logger.info("Iniciando sincronizacion LPG desde HTML ARCA.")
    logger.info("Archivo HTML: %s", html_path)
    logger.info("Liquidaciones detectadas en HTML: %s", len(items))

    sheets = build_sheets_client(profile)

    if not items:
        sheets.write_log(
            log_sheet_name=profile.sheet_name("log"),
            modulo="SYNC_LPG_HTML",
            estado="SIN_DATOS",
            insertados=0,
            actualizados=0,
            errores=0,
            mensaje=f"No se detectaron liquidaciones en HTML: {html_path}",
        )
        logger.info("No se detectaron liquidaciones para sincronizar.")
        return None

    wslpg = build_wslpg_client(profile)

    normalized_records: List[Dict[str, Any]] = []
    consultas_ok = 0
    consultas_error = 0
    coes_con_error: List[Dict[str, Any]] = []

    for item in items:
        coe = item.coe

        try:
            logger.info("Consultando LPG por COE=%s...", coe)

            raw_response = wslpg.consultar_lpg_por_coe(coe=int(coe), pdf="N")

            if raw_response.get("errores"):
                errores = raw_response.get("errores") or {}
                errores_lista = errores.get("error") or []

                if isinstance(errores_lista, dict):
                    errores_lista = [errores_lista]

                codigos_error = {
                    str(error.get("codigo"))
                    for error in errores_lista
                    if isinstance(error, dict)
                }

                # Error 1861: la liquidacion es un ajuste.
                # En ese caso consultamos con ajusteXCoeConsultar.
                if "1861" in codigos_error:
                    logger.info("COE=%s corresponde a ajuste. Consultando ajusteXCoeConsultar...", coe)

                    raw_response = wslpg.consultar_ajuste_lpg_por_coe(coe=int(coe), pdf="N")

                    if raw_response.get("errores"):
                        consultas_error += 1
                        coes_con_error.append(
                            {
                                "coe": coe,
                                "tipo": "AJUSTE",
                                "errores": raw_response.get("errores"),
                            }
                        )
                        logger.error("AFIP devolvio errores para ajuste COE=%s:", coe)
                        logger.error(json.dumps(raw_response.get("errores"), indent=4, ensure_ascii=False))
                        continue

                    normalized_record = normalize_lpg_ajuste(raw_response)

                else:
                    consultas_error += 1
                    coes_con_error.append(
                        {
                            "coe": coe,
                            "errores": raw_response.get("errores"),
                        }
                    )
                    logger.error("AFIP devolvio errores para COE=%s:", coe)
                    logger.error(json.dumps(raw_response.get("errores"), indent=4, ensure_ascii=False))
                    continue

            else:
                normalized_record = normalize_lpg(raw_response)

            # Enriquecimiento con datos resumen provenientes del HTML.
            # Aplica tanto a LPG normal como a ajustes.
            normalized_record["FUENTE_SYNC"] = "ARCA_HTML_RECIBIDAS"
            normalized_record["FECHA_EMISION_HTML"] = item.fecha_emision
            normalized_record["CUIT_EMISOR_HTML"] = item.cuit_emisor
            normalized_record["DENOMINACION_HTML"] = item.denominacion
            normalized_record["ESTADO_HTML"] = item.estado
            normalized_record["TIPO_OPERACION_HTML"] = item.tipo_operacion
            normalized_record["LIQ_CODIGO_HTML"] = item.liq_codigo or ""

            normalized_records.append(normalized_record)
            consultas_ok += 1

            logger.info("LPG consultada correctamente. COE=%s", coe)

        except Exception as exc:
            consultas_error += 1
            coes_con_error.append(
                {
                    "coe": coe,
                    "error": str(exc),
                }
            )
            logger.error("Error consultando COE=%s: %s", coe, exc)
            continue

    if not normalized_records:
        sheets.write_log(
            log_sheet_name=profile.sheet_name("log"),
            modulo="SYNC_LPG_HTML",
            estado="ERROR",
            insertados=0,
            actualizados=0,
            errores=consultas_error,
            mensaje=(
                f"No se pudo sincronizar ninguna LPG desde HTML. "
                f"Archivo={html_path}. Errores={coes_con_error}"
            ),
        )
        logger.warning("No hubo registros LPG sincronizables.")
        return None

    engine = SheetSyncEngine(sheets, log_sheet_name=profile.sheet_name("log"))

    result = engine.sync_records(
        sheet_name=profile.sheet_name("lpg"),
        key_field="COE",
        records=normalized_records,
        fields_to_compare=LPG_FIELDS_TO_COMPARE + LPG_HTML_EXTRA_FIELDS_TO_COMPARE,
        module_name="SYNC_LPG_HTML",
    )

    logger.info("Sincronizacion LPG desde HTML finalizada. %s", result)
    logger.info("Consultas OK: %s", consultas_ok)
    logger.info("Consultas con error: %s", consultas_error)

    if coes_con_error:
        logger.warning("COE con error: %s", json.dumps(coes_con_error, indent=4, ensure_ascii=False))

    return result


def run_sync_lpg_web(
    profile: Profile,
    fecha_desde: str,
    fecha_hasta: str,
    output_html_path: str | Path | None = None,
    coe: str = "",
    cuit_emisor: str = "",
    headless: bool = False,
) -> SyncResult | None:
    """Login/consulta en ARCA Web (Playwright) y sincronizacion del HTML resultante."""

    if output_html_path is None:
        output_html_path = profile.data_dir / "html_lpg_auto.html"

    logger.info("Iniciando sincronizacion LPG Web ARCA.")
    logger.info("Fecha desde: %s", fecha_desde)
    logger.info("Fecha hasta: %s", fecha_hasta)
    logger.info("Modo headless: %s", headless)

    html_path = run_login_and_query(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        output_path=output_html_path,
        debug_dir=str(profile.data_dir),
        profile_dir=str(profile.browser_profile_dir),
        razon_social_candidates=profile.arca_razon_social_candidates,
        coe=coe,
        cuit_emisor=cuit_emisor,
        headless=headless,
    )

    logger.info("HTML obtenido correctamente desde ARCA.")
    logger.info("Archivo HTML: %s", html_path)

    return run_sync_lpg_html(profile, str(html_path))


def run_sync_lpg_web_auto(
    profile: Profile,
    dias_atras: int | None = None,
    output_html_path: str | Path | None = None,
    coe: str = "",
    cuit_emisor: str = "",
    headless: bool = False,
) -> SyncResult | None:
    """Sincroniza LPG recibidas desde ARCA Web usando rango dinamico.

    Calcula:
        fecha_desde = hoy - dias_atras
        fecha_hasta = hoy

    Formato requerido por ARCA:
        dd/mm/yyyy

    `dias_atras` por defecto se toma de `profile.sync_params["dias_atras_lpg"]`.
    """

    if dias_atras is None:
        dias_atras = profile.sync_params.get("dias_atras_lpg", 7)

    if dias_atras < 0:
        raise ValueError("dias_atras no puede ser negativo")

    hoy = datetime.now().date()
    fecha_desde_dt = hoy - timedelta(days=dias_atras)

    fecha_desde = fecha_desde_dt.strftime("%d/%m/%Y")
    fecha_hasta = hoy.strftime("%d/%m/%Y")

    logger.info("Iniciando sincronizacion LPG Web ARCA con rango dinamico.")
    logger.info("Dias atras: %s", dias_atras)
    logger.info("Fecha desde calculada: %s", fecha_desde)
    logger.info("Fecha hasta calculada: %s", fecha_hasta)
    logger.info("Modo headless: %s", headless)

    return run_sync_lpg_web(
        profile,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        output_html_path=output_html_path,
        coe=coe,
        cuit_emisor=cuit_emisor,
        headless=headless,
    )


def run_update_lpg_lector(profile: Profile) -> None:
    """Actualiza la hoja LPG_LECTOR a partir de LPG.

    Flujo:
    1. Lee LPG como base tecnica SOAP.
    2. Lee padron_cuit para convertir CUIT_COMPRADOR en contraparte.
    3. Lee dic_granos para convertir COD_GRANO en nombre de grano.
    4. Genera vista operativa LPG_LECTOR.
    """

    sheets_client = build_sheets_client(profile)

    lpg_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("lpg"))
    logger.info("Registros leidos desde LPG: %s", len(lpg_rows))

    try:
        padron_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("padron_cuit"))
    except Exception:
        padron_rows = []
        logger.warning("No se pudo leer padron_cuit. Se continua usando CUIT como contraparte.")

    try:
        dic_granos_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("dic_granos"))
    except Exception:
        dic_granos_rows = []
        logger.warning("No se pudo leer dic_granos. Se continua usando COD_GRANO como grano.")

    logger.info("Registros leidos desde padron_cuit: %s", len(padron_rows))
    logger.info("Registros leidos desde dic_granos: %s", len(dic_granos_rows))

    lector_rows = build_lpg_lector_rows(
        lpg_rows=lpg_rows,
        padron_rows=padron_rows,
        dic_granos_rows=dic_granos_rows,
    )

    logger.info("Registros generados para LPG_LECTOR: %s", len(lector_rows))

    sheets_client.replace_sheet_values(
        sheet_name=profile.sheet_name("lpg_lector"),
        headers=LPG_LECTOR_COLUMNS,
        rows=lector_rows,
    )

    logger.info("Hoja LPG_LECTOR actualizada correctamente.")


def run_inspect_lpg_raw_fields(profile: Profile, limit: int = 5) -> Path:
    """Inspecciona los RAW_JSON de la hoja LPG para identificar campos disponibles
    en la respuesta SOAP de liquidaciones.

    Herramienta de diagnostico (no forma parte del flujo de sincronizacion
    regular). Genera un archivo de auditoria dentro de `profile.data_dir`.
    """

    sheets_client = build_sheets_client(profile)
    lpg_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("lpg"))

    logger.info("Iniciando inspeccion de RAW_JSON de LPG.")
    logger.info("Registros leidos desde LPG: %s", len(lpg_rows))

    output_path = profile.data_dir / "lpg_raw_field_audit.txt"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    keywords = [
        "fecha", "coe", "grano", "producto", "kilo", "kg", "tn", "neto",
        "precio", "importe", "flete", "dedu", "retenc", "percep", "ganancia",
        "iva", "total", "pagar", "cbu", "condicion", "condiciones", "emisor",
        "comprador", "vendedor", "contraparte", "razon", "cuit",
    ]

    def flatten_json(value: Any, prefix: str = "") -> list[tuple[str, Any]]:
        fields: list[tuple[str, Any]] = []

        if isinstance(value, dict):
            for key, nested_value in value.items():
                path = f"{prefix}.{key}" if prefix else str(key)
                fields.extend(flatten_json(nested_value, path))

        elif isinstance(value, list):
            for index, item in enumerate(value):
                path = f"{prefix}[{index}]"
                fields.extend(flatten_json(item, path))

        else:
            fields.append((prefix, value))

        return fields

    lines: list[str] = []
    inspected = 0

    for row_index, row in enumerate(lpg_rows, start=1):
        raw_json = str(row.get("RAW_JSON", "")).strip()
        coe = str(row.get("COE", "")).strip()

        if not raw_json:
            continue

        try:
            data = json.loads(raw_json)
        except Exception as exc:
            lines.append("=" * 100)
            lines.append(f"FILA LPG: {row_index} | COE: {coe}")
            lines.append(f"ERROR parseando RAW_JSON: {exc}")
            continue

        inspected += 1

        lines.append("=" * 100)
        lines.append(f"FILA LPG: {row_index} | COE: {coe}")
        lines.append("-" * 100)
        lines.append("CAMPOS RELEVANTES DETECTADOS:")
        lines.append("")

        flattened = flatten_json(data)

        relevant_fields = [
            (path, value)
            for path, value in flattened
            if any(keyword in path.lower() for keyword in keywords)
        ]

        for path, value in relevant_fields:
            value_text = str(value)

            if len(value_text) > 300:
                value_text = value_text[:300] + "..."

            lines.append(f"{path} = {value_text}")

        lines.append("")
        lines.append("PRIMER NIVEL DEL JSON:")
        lines.append("")

        if isinstance(data, dict):
            for key in data.keys():
                lines.append(f"- {key}")

        lines.append("")

        if inspected >= limit:
            break

    output_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")

    logger.info("Registros inspeccionados: %s", inspected)
    logger.info("Archivo generado: %s", output_path)

    return output_path
