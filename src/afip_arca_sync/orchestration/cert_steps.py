"""Pasos de orquestacion para certificados de granos (WSLPG cg*): deposito,
retiro, transferencia y preexistente, y la vista unificada TRAZABILIDAD.

Mismo estilo que `lpg_steps.py`: cada paso recibe un `Profile` explicito y
arma sus propios clientes (AFIP, Google Sheets). La hoja destino (produccion o
test) la decide `build_sheets_client` segun `profile.sheet_target`.

Este modulo solo consulta informacion en AFIP/ARCA. No usa cgAutorizar,
cgInformarCalidad, cgSolicitarAnulacion ni cgConfirmarAnulacion.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from afip_arca_sync.afip.wsn_client import build_wslpg_client
from afip_arca_sync.cert import discovery
from afip_arca_sync.cert.diccionarios import (
    DIC_CODIGOS_COLUMNS,
    DIC_PLANTAS_COLUMNS,
    TABLAS_WSLPG,
    codigos_rows_from_response,
    merge_codigos_rows,
    merge_plantas_rows,
    plantas_from_cert_records,
    static_codigos_rows,
)
from afip_arca_sync.cert.lector import CERT_LECTOR_COLUMNS, build_cert_lector_rows
from afip_arca_sync.cert.normalizers import (
    CERT_COLUMNS,
    CERT_CTG_COLUMNS,
    CERT_CTG_FIELDS_TO_COMPARE,
    CERT_FIELDS_TO_COMPARE,
    get_errores,
    normalize_cert,
    normalize_cert_ctgs,
)
from afip_arca_sync.cert.trazabilidad import TRAZABILIDAD_COLUMNS, build_trazabilidad_rows
from afip_arca_sync.common.text_utils import normalize_comparable, normalize_key, remove_heavy_fields
from afip_arca_sync.config import defaults
from afip_arca_sync.config.profile import Profile
from afip_arca_sync.cpe.lector import build_localidades_index
from afip_arca_sync.sheets.client import build_sheets_client
from afip_arca_sync.sheets.sync_engine import SheetSyncEngine, SyncResult

logger = logging.getLogger(__name__)

# Pausa entre consultas a WSLPG para no saturar AFIP (igual criterio que padron).
PAUSA_ENTRE_CONSULTAS_SEGUNDOS = 0.2


# -- helpers de hojas ---------------------------------------------------------
def _read_optional(sheets, profile: Profile, role: str) -> List[Dict[str, Any]]:
    """Lee una hoja (valores sin formato); si no existe o falla, devuelve []."""

    try:
        return sheets.read_sheet_as_dicts(profile.sheet_name(role), unformatted=True)
    except Exception as exc:  # noqa: BLE001 - una hoja faltante no debe frenar el paso
        logger.warning("No se pudo leer la hoja %s: %s", profile.sheet_name(role), exc)
        return []


def _ensure_sheet(sheets, sheet_name: str, headers: List[str]) -> None:
    sheets.ensure_sheet_exists(sheet_name)
    sheets.ensure_headers(sheet_name, headers)


def _write_log(sheets, profile: Profile, modulo: str, estado: str, mensaje: str, **counts) -> None:
    sheets.write_log(
        log_sheet_name=profile.sheet_name("log"),
        modulo=modulo,
        estado=estado,
        mensaje=mensaje[:45000],
        insertados=counts.get("insertados", 0),
        actualizados=counts.get("actualizados", 0),
        errores=counts.get("errores", 0),
    )


def _describe_errores(errores: List[Dict[str, Any]]) -> str:
    return "; ".join(f"{e.get('codigo')}: {e.get('descripcion')}" for e in errores)


# -- sincronizacion de certificados ------------------------------------------
def _sync_cert_records(
    profile: Profile,
    sheets,
    raw_responses: List[Dict[str, Any]],
    fuentes: Dict[str, str],
    module_name: str,
) -> SyncResult:
    """Normaliza respuestas cgConsultarXCoe y las sincroniza en CERT, CERT_CTG y dic_plantas."""

    existing = {normalize_key(row.get("COE")): row for row in _read_optional(sheets, profile, "cert")}

    cert_records: List[Dict[str, Any]] = []
    ctg_records: List[Dict[str, Any]] = []

    for raw in raw_responses:
        record = normalize_cert(raw)
        coe = record["COE"]
        # Se conserva la fuente con la que se descubrio por primera vez.
        record["FUENTE_DESCUBRIMIENTO"] = (
            str(existing.get(coe, {}).get("FUENTE_DESCUBRIMIENTO", "")).strip() or fuentes.get(coe, "")
        )
        cert_records.append(record)
        ctg_records.extend(normalize_cert_ctgs(raw))

    cert_sheet = profile.sheet_name("cert")
    ctg_sheet = profile.sheet_name("cert_ctg")
    _ensure_sheet(sheets, cert_sheet, CERT_COLUMNS)
    _ensure_sheet(sheets, ctg_sheet, CERT_CTG_COLUMNS)

    engine = SheetSyncEngine(sheets, log_sheet_name=profile.sheet_name("log"))

    result = engine.sync_records(
        sheet_name=cert_sheet,
        key_field="COE",
        records=cert_records,
        fields_to_compare=CERT_FIELDS_TO_COMPARE,
        module_name=module_name,
    )

    if ctg_records:
        engine.sync_records(
            sheet_name=ctg_sheet,
            key_field="CLAVE",
            records=ctg_records,
            fields_to_compare=CERT_CTG_FIELDS_TO_COMPARE,
            module_name=f"{module_name}_CTG",
        )

    _update_dic_plantas(profile, sheets, cert_records)

    return result


def _update_dic_plantas(profile: Profile, sheets, cert_records: List[Dict[str, Any]]) -> None:
    localidades_index = build_localidades_index(_read_optional(sheets, profile, "dic_localidades"))
    nuevas = plantas_from_cert_records(cert_records, localidades_index)

    if not nuevas:
        return

    existentes = _read_optional(sheets, profile, "dic_plantas")
    sheets.replace_sheet_values(
        sheet_name=profile.sheet_name("dic_plantas"),
        headers=DIC_PLANTAS_COLUMNS,
        rows=merge_plantas_rows(existentes, nuevas),
    )
    logger.info("dic_plantas actualizado. Plantas en certificados de esta corrida: %s", len(nuevas))


def _consultar_certificados(
    wslpg,
    coes: List[str],
    fuentes: Dict[str, str],
    max_consultas: int,
) -> Dict[str, Any]:
    """Consulta cada COE con cgConsultarXCoe, siguiendo la cadena retiro/transferencia -> deposito.

    Devuelve {"respuestas": [...], "errores": [...], "pendientes": [...]}.
    """

    cola = list(coes)
    vistos = set(cola)
    respuestas: List[Dict[str, Any]] = []
    errores: List[Dict[str, Any]] = []
    consultas = 0

    while cola and consultas < max_consultas:
        coe = cola.pop(0)
        consultas += 1

        try:
            raw = wslpg.consultar_cert_por_coe(coe=int(coe), pdf="N")
        except Exception as exc:  # noqa: BLE001 - un COE con error no frena el resto
            errores.append({"coe": coe, "fuente": fuentes.get(coe, ""), "error": str(exc)})
            logger.error("Error consultando certificado COE=%s: %s", coe, exc)
            continue
        finally:
            time.sleep(PAUSA_ENTRE_CONSULTAS_SEGUNDOS)

        errores_afip = get_errores(raw)
        if errores_afip or not normalize_key((raw.get("autorizacion") or {}).get("coe")):
            errores.append({"coe": coe, "fuente": fuentes.get(coe, ""), "error": _describe_errores(errores_afip) or "Respuesta sin COE"})
            logger.warning("AFIP no devolvio el certificado COE=%s: %s", coe, _describe_errores(errores_afip))
            continue

        respuestas.append(raw)

        origen = normalize_key(
            ((raw.get("retiroTransferencia") or {}).get("certificadoDeposito") or {}).get("coeCertificadoDeposito")
        )
        if origen and origen not in vistos:
            vistos.add(origen)
            fuentes.setdefault(origen, discovery.FUENTE_ENCADENADO)
            cola.append(origen)

    return {"respuestas": respuestas, "errores": errores, "pendientes": cola, "consultas": consultas}


def run_sync_cert_coe(profile: Profile, coes: List[int]) -> SyncResult | None:
    """Consulta uno o mas certificados puntuales por COE y los sincroniza (CERT, CERT_CTG)."""

    coes_txt = [normalize_key(coe) for coe in coes if normalize_key(coe)]
    fuentes = {coe: discovery.FUENTE_MANUAL for coe in coes_txt}

    wslpg = build_wslpg_client(profile)
    resultado = _consultar_certificados(wslpg, coes_txt, fuentes, max_consultas=len(coes_txt) * 2 + 10)

    sheets = build_sheets_client(profile)

    if resultado["errores"]:
        logger.warning("Certificados con error: %s", json.dumps(resultado["errores"], ensure_ascii=False))

    if not resultado["respuestas"]:
        _write_log(
            sheets, profile, "SYNC_CERT_COE", "ERROR",
            f"No se pudo consultar ningun certificado. Errores={resultado['errores']}",
            errores=len(resultado["errores"]),
        )
        return None

    result = _sync_cert_records(profile, sheets, resultado["respuestas"], fuentes, "SYNC_CERT_COE")
    logger.info("Sincronizacion de certificados por COE finalizada. %s", result)
    return result


def _resolver_campanias(
    profile: Profile, wslpg, cp_rows: List[Dict[str, Any]], cert_rows: List[Dict[str, Any]], fecha_desde: Optional[str]
) -> tuple:
    """Campanias a barrer en la busqueda por saldo y el criterio usado (para el LOG).

    - Con fecha desde explicita (`--fecha-desde` o `cert_fecha_desde` del
      perfil): las campanias desde esa fecha (ver discovery.select_campanias).
    - Si no: las ultimas `cert_campanias_atras` campanias (de campaniasConsultar
      o, si falla, por anio) mas las que ya figuran en CERT y en CP.
    """

    try:
        campanias_ws = [item["codigo"] for item in discovery.codigos_from_response(wslpg.consultar_campanias())]
    except Exception as exc:  # noqa: BLE001 - se generan desde los anios calendario
        logger.warning("No se pudo consultar campaniasConsultar en WSLPG: %s", exc)
        campanias_ws = []

    valor = fecha_desde or profile.sync_params.get("cert_fecha_desde") or ""
    fecha = discovery.parse_fecha(valor) if valor else None

    if fecha:
        origen = "PARAMETRO_FECHA_DESDE" if fecha_desde else "PARAMETRO_CERT_FECHA_DESDE"
        return discovery.select_campanias(fecha, campanias_ws), f"FECHA_DESDE={fecha.isoformat()} ({origen})"

    if valor:
        logger.warning("Fecha desde invalida para certificados: %r. Se usan las ultimas campanias.", valor)

    atras = int(profile.sync_params.get("cert_campanias_atras", defaults.DEFAULT_SYNC_PARAMS["cert_campanias_atras"]))
    recientes = discovery.campanias_recientes(campanias_ws, atras)
    de_cert = discovery.campanias_from_rows(cert_rows, ["CAMPANIA"])
    de_cp = discovery.campanias_from_rows(cp_rows, ["COSECHA"])

    campanias = sorted(set(recientes) | set(de_cert) | set(de_cp), key=discovery.campania_start_year)
    fuente_recientes = "WSLPG" if campanias_ws else "POR_ANIO"
    criterio = f"ULTIMAS_{atras}_CAMPANIAS_{fuente_recientes}={recientes} + CERT={de_cert} + CP={de_cp}"
    return campanias, criterio


def _resolver_granos(profile: Profile, wslpg, sheets, cp_rows, granos: Optional[List[str]]) -> tuple:
    configurados = granos or profile.sync_params.get("cert_granos") or []
    configurados = [normalize_key(g) for g in configurados if normalize_key(g)]
    if configurados:
        return sorted(set(configurados)), "PARAMETRO_CERT_GRANOS"

    try:
        codigos = [item["codigo"] for item in discovery.codigos_from_response(wslpg.consultar_tipos_grano())]
        codigos = [c for c in codigos if c.isdigit()]
        if codigos:
            return sorted(set(codigos), key=int), "WSLPG_TIPO_GRANO"
    except Exception as exc:  # noqa: BLE001 - hay fallback a las hojas
        logger.warning("No se pudo consultar tipoGranoConsultar en WSLPG: %s", exc)

    codigos = discovery.granos_from_rows(_read_optional(sheets, profile, "dic_granos"), ["COD_GRANO"])
    codigos = codigos or discovery.granos_from_rows(cp_rows, ["COD_GRANO"])
    return codigos, "HOJAS_DIC_GRANOS_O_CP"


def run_sync_cert_auto(
    profile: Profile,
    fecha_desde: Optional[str] = None,
    granos: Optional[List[str]] = None,
    max_consultas: Optional[int] = None,
) -> SyncResult | None:
    """Descubre y sincroniza TODOS los certificados disponibles del depositante.

    Flujo:
    1. Campanias a barrer: desde `fecha_desde` / `cert_fecha_desde` si se
       indica; si no, las ultimas `cert_campanias_atras` campanias mas las que
       figuran en CERT y en CP (ver `_resolver_campanias`).
    2. Descubrimiento (ver cert/discovery): COE nuevos desde LPG y desde la
       busqueda por saldo (todos los granos x campanias, sin filtrar por CTG),
       y certificados ya guardados que siguen activos con saldo. Los ya
       guardados que la busqueda informa con el mismo saldo no se consultan.
    3. cgConsultarXCoe por cada COE, siguiendo retiro/transferencia -> deposito.
    4. Sincroniza CERT (clave COE), CERT_CTG (clave COE-CTG) y dic_plantas.
    5. Deja traza en LOG: inicio, resumen de consultas y resultado por hoja.
    """

    if max_consultas is None:
        max_consultas = int(profile.sync_params.get("cert_max_consultas", 2000))

    sheets = build_sheets_client(profile)

    cp_rows = _read_optional(sheets, profile, "cp")
    lpg_rows = _read_optional(sheets, profile, "lpg")
    cert_rows = _read_optional(sheets, profile, "cert")

    wslpg = build_wslpg_client(profile)

    campanias, criterio_campanias = _resolver_campanias(profile, wslpg, cp_rows, cert_rows, fecha_desde)
    codigos_grano, criterio_granos = _resolver_granos(profile, wslpg, sheets, cp_rows, granos)

    _write_log(
        sheets, profile, "SYNC_CERT_AUTO", "INICIANDO",
        f"Campanias={campanias} ({criterio_campanias}). "
        f"Granos={len(codigos_grano)} ({criterio_granos}). Certificados ya en CERT={len(cert_rows)}. "
        f"Tope de consultas={max_consultas}. Hoja destino={profile.sheet_target.upper()}.",
    )

    # -- descubrimiento ---------------------------------------------------
    cert_by_coe = {normalize_key(row.get("COE")): row for row in cert_rows if normalize_key(row.get("COE"))}
    # COE -> kilosDisponibles que informa la busqueda por saldo.
    saldos: Dict[str, Any] = {}

    busquedas_ok = busquedas_sin_datos = busquedas_error = 0
    for cod_grano in codigos_grano:
        for campania in campanias:
            try:
                response = wslpg.buscar_cert_con_saldo_disponible(cod_grano=int(cod_grano), campania=int(campania))
            except Exception as exc:  # noqa: BLE001 - se registra y se sigue con el resto
                busquedas_error += 1
                logger.warning("Error buscando saldo grano=%s campania=%s: %s", cod_grano, campania, exc)
                continue
            finally:
                time.sleep(PAUSA_ENTRE_CONSULTAS_SEGUNDOS)

            certificados = discovery.certificados_from_saldo_response(response)
            if certificados:
                busquedas_ok += 1
            else:
                busquedas_sin_datos += 1
                errores_afip = get_errores(response)
                if errores_afip:
                    logger.info(
                        "Sin certificados con saldo grano=%s campania=%s: %s",
                        cod_grano, campania, _describe_errores(errores_afip),
                    )

            for cert in certificados:
                saldos[normalize_key(cert.get("coe"))] = cert.get("kilosDisponibles")

    # Nuevos (no estan en CERT): se consultan siempre.
    fuentes: Dict[str, str] = {}
    for coe in discovery.cert_coes_from_lpg(lpg_rows):
        if coe not in cert_by_coe:
            fuentes.setdefault(coe, discovery.FUENTE_LPG)
    for coe in saldos:
        if coe not in cert_by_coe:
            fuentes.setdefault(coe, discovery.FUENTE_SALDO)

    # Ya guardados: activos con saldo o que aparecen en la busqueda por saldo,
    # salvo los que la busqueda informa con el mismo saldo que CERT.
    sin_cambios = discovery.coes_con_saldo_sin_cambios(cert_rows, saldos)
    for coe in sorted(set(discovery.existing_coes_to_refresh(cert_rows)) | (set(saldos) & set(cert_by_coe))):
        if coe not in sin_cambios:
            fuentes.setdefault(coe, discovery.FUENTE_EXISTENTE)

    # Los que no se consultan no siguen la cadena en `_consultar_certificados`:
    # si su deposito de origen todavia no esta en CERT, se consulta igual.
    for coe in sin_cambios:
        origen = normalize_key(cert_by_coe[coe].get("COE_CERT_DEPOSITO_ORIGEN"))
        if origen and origen not in cert_by_coe:
            fuentes.setdefault(origen, discovery.FUENTE_ENCADENADO)

    def contar(fuente: str) -> int:
        return sum(1 for f in fuentes.values() if f == fuente)

    coes_lpg = contar(discovery.FUENTE_LPG)
    coes_saldo = contar(discovery.FUENTE_SALDO)
    coes_existentes = contar(discovery.FUENTE_EXISTENTE)

    # Primero los nuevos (no estan en CERT), despues los que se refrescan.
    coes = sorted(fuentes, key=lambda coe: (coe in cert_by_coe, coe))

    logger.info(
        "Certificados a consultar: %s (nuevos LPG=%s, nuevos SALDO=%s, EXISTENTES=%s). Sin cambios de saldo=%s.",
        len(coes), coes_lpg, coes_saldo, coes_existentes, len(sin_cambios),
    )

    if not coes and sin_cambios:
        _write_log(
            sheets, profile, "SYNC_CERT_AUTO", "OK",
            f"Sin certificados nuevos ni cambios de saldo. Sin cambios de saldo (no consultados)={len(sin_cambios)}. "
            f"Busquedas por saldo: con datos={busquedas_ok}, sin datos={busquedas_sin_datos}, "
            f"con error={busquedas_error}.",
            errores=busquedas_error,
        )
        return None

    if not coes:
        _write_log(
            sheets, profile, "SYNC_CERT_AUTO", "SIN_DATOS",
            f"No se encontraron certificados. Busquedas por saldo: con datos={busquedas_ok}, "
            f"sin datos={busquedas_sin_datos}, con error={busquedas_error}.",
            errores=busquedas_error,
        )
        return None

    resultado = _consultar_certificados(wslpg, coes, fuentes, max_consultas=max_consultas)

    estado_resumen = "OK"
    if resultado["pendientes"]:
        estado_resumen = "TOPE_ALCANZADO"
    elif resultado["errores"] or busquedas_error:
        estado_resumen = "OK_CON_ERRORES"

    _write_log(
        sheets, profile, "SYNC_CERT_AUTO", estado_resumen,
        f"Consultas cgConsultarXCoe={resultado['consultas']}. Certificados obtenidos={len(resultado['respuestas'])}. "
        f"Nuevos: LPG={coes_lpg}, SALDO={coes_saldo}. "
        f"ENCADENADOS={contar(discovery.FUENTE_ENCADENADO)}, EXISTENTES={coes_existentes}, "
        f"sin cambios de saldo (no consultados)={len(sin_cambios)}. "
        f"Busquedas por saldo: con datos={busquedas_ok}, sin datos={busquedas_sin_datos}, con error={busquedas_error}. "
        f"Pendientes por tope={len(resultado['pendientes'])}. "
        f"COE con error={json.dumps(resultado['errores'][:50], ensure_ascii=False)}",
        errores=len(resultado["errores"]) + busquedas_error,
    )

    if not resultado["respuestas"]:
        return None

    result = _sync_cert_records(profile, sheets, resultado["respuestas"], fuentes, "SYNC_CERT_AUTO")
    logger.info("Sincronizacion automatica de certificados finalizada. %s", result)
    return result


# -- diccionarios ---------------------------------------------------------------
def run_sync_dic_codigos(profile: Profile) -> None:
    """Sincroniza dic_codigos: tablas fijas + tablas WSLPG, sin pisar filas FUENTE=USUARIO."""

    nuevas = static_codigos_rows()
    tablas_con_error: List[str] = []

    try:
        wslpg = build_wslpg_client(profile)
    except Exception as exc:  # noqa: BLE001 - las tablas fijas alcanzan para traducir
        logger.warning("No se pudo inicializar WSLPG; se cargan solo tablas fijas: %s", exc)
        wslpg = None
        tablas_con_error = list(TABLAS_WSLPG)

    if wslpg is not None:
        for tabla, metodo in TABLAS_WSLPG.items():
            try:
                filas = codigos_rows_from_response(tabla, getattr(wslpg, metodo)())
                logger.info("Tabla %s: %s codigos desde WSLPG.", tabla, len(filas))
                nuevas.extend(filas)
            except Exception as exc:  # noqa: BLE001
                tablas_con_error.append(tabla)
                logger.warning("No se pudo sincronizar la tabla %s desde WSLPG: %s", tabla, exc)

    sheets = build_sheets_client(profile)
    existentes = _read_optional(sheets, profile, "dic_codigos")
    filas = merge_codigos_rows(existentes, nuevas)

    sheets.replace_sheet_values(
        sheet_name=profile.sheet_name("dic_codigos"),
        headers=DIC_CODIGOS_COLUMNS,
        rows=filas,
    )

    _write_log(
        sheets, profile, "SYNC_DIC_CODIGOS", "OK_CON_ERRORES" if tablas_con_error else "OK",
        f"Filas={len(filas)}. Tablas WSLPG sin sincronizar={tablas_con_error}.",
        errores=len(tablas_con_error),
    )
    logger.info("Hoja dic_codigos actualizada. Filas=%s", len(filas))


# -- vistas operativas ----------------------------------------------------------
def run_update_cert_lector(profile: Profile) -> None:
    """Reconstruye CERT_LECTOR desde CERT (+ LPG, padron_cuit y diccionarios)."""

    sheets = build_sheets_client(profile)

    cert_rows = _read_optional(sheets, profile, "cert")
    logger.info("Registros leidos desde CERT: %s", len(cert_rows))

    rows = build_cert_lector_rows(
        cert_rows=cert_rows,
        lpg_rows=_read_optional(sheets, profile, "lpg"),
        padron_rows=_read_optional(sheets, profile, "padron_cuit"),
        dic_granos_rows=_read_optional(sheets, profile, "dic_granos"),
        dic_plantas_rows=_read_optional(sheets, profile, "dic_plantas"),
        dic_localidades_rows=_read_optional(sheets, profile, "dic_localidades"),
        dic_codigos_rows=_read_optional(sheets, profile, "dic_codigos"),
    )

    sheets.replace_sheet_values(sheet_name=profile.sheet_name("cert_lector"), headers=CERT_LECTOR_COLUMNS, rows=rows)

    _write_log(sheets, profile, "UPDATE_CERT_LECTOR", "OK", f"Certificados en CERT={len(cert_rows)}. Filas={len(rows)}.")
    logger.info("Hoja CERT_LECTOR actualizada. Filas=%s", len(rows))


def run_update_trazabilidad(profile: Profile) -> None:
    """Reconstruye TRAZABILIDAD cruzando CP, CERT, CERT_CTG y LPG."""

    sheets = build_sheets_client(profile)

    rows = build_trazabilidad_rows(
        cp_rows=_read_optional(sheets, profile, "cp"),
        cert_rows=_read_optional(sheets, profile, "cert"),
        cert_ctg_rows=_read_optional(sheets, profile, "cert_ctg"),
        lpg_rows=_read_optional(sheets, profile, "lpg"),
        padron_rows=_read_optional(sheets, profile, "padron_cuit"),
        dic_granos_rows=_read_optional(sheets, profile, "dic_granos"),
        dic_localidades_rows=_read_optional(sheets, profile, "dic_localidades"),
        dic_plantas_rows=_read_optional(sheets, profile, "dic_plantas"),
        dic_codigos_rows=_read_optional(sheets, profile, "dic_codigos"),
    )

    sheets.replace_sheet_values(sheet_name=profile.sheet_name("trazabilidad"), headers=TRAZABILIDAD_COLUMNS, rows=rows)

    por_origen: Dict[str, int] = {}
    for row in rows:
        por_origen[row["ORIGEN_FILA"]] = por_origen.get(row["ORIGEN_FILA"], 0) + 1

    _write_log(sheets, profile, "UPDATE_TRAZABILIDAD", "OK", f"Filas={len(rows)}. Por origen={por_origen}.")
    logger.info("Hoja TRAZABILIDAD actualizada. Filas=%s | %s", len(rows), por_origen)


# -- diagnostico (Fase 0) -------------------------------------------------------
def run_inspect_cert_raw(profile: Profile, limit: int = 3) -> Path:
    """Diagnostico previo: verifica contra AFIP real lo que el manual no permitio confirmar.

    a) cgConsultarXCoe sobre certificados tomados de LPG (permiso del depositante).
    b) cgBuscarCertConSaldoDisponible para el grano/campania mas reciente de CP.
    c) Codigos de grano WSLPG vs dic_granos (WSCPE).

    No escribe en las hojas de datos: genera `cert_raw_field_audit.txt` en el
    directorio de datos del perfil y deja una fila en LOG.
    """

    sheets = build_sheets_client(profile)
    wslpg = build_wslpg_client(profile)

    lpg_rows = _read_optional(sheets, profile, "lpg")
    cp_rows = _read_optional(sheets, profile, "cp")
    lines: List[str] = []

    def dump(title: str, value: Any) -> None:
        lines.append("=" * 100)
        lines.append(title)
        lines.append("-" * 100)
        lines.append(json.dumps(remove_heavy_fields(value, ["pdf"]), indent=2, ensure_ascii=False, default=str))

    coes_lpg = discovery.cert_coes_from_lpg(lpg_rows)
    lines.append(f"Certificados (tipo 332) referenciados en LPG: {len(coes_lpg)}")
    ok_coe = 0
    for coe in coes_lpg[:limit]:
        try:
            raw = wslpg.consultar_cert_por_coe(coe=int(coe), pdf="N")
            ok_coe += 0 if get_errores(raw) else 1
            dump(f"a) cgConsultarXCoe COE={coe}", raw)
        except Exception as exc:  # noqa: BLE001
            lines.append(f"a) cgConsultarXCoe COE={coe} -> ERROR: {exc}")

    cp_ordenadas = sorted(cp_rows, key=lambda r: discovery.parse_fecha(r.get("FECHA_EMISION")) or date.min, reverse=True)
    saldo_info = "sin CP para tomar grano/campania"
    if cp_ordenadas:
        cod_grano = normalize_key(cp_ordenadas[0].get("COD_GRANO"))
        campania = normalize_key(cp_ordenadas[0].get("COSECHA"))
        try:
            response = wslpg.buscar_cert_con_saldo_disponible(cod_grano=int(cod_grano), campania=int(campania))
            certificados = discovery.certificados_from_saldo_response(response)
            saldo_info = f"grano={cod_grano} campania={campania} -> {len(certificados)} certificados"
            dump(f"b) cgBuscarCertConSaldoDisponible {saldo_info}", response)
        except Exception as exc:  # noqa: BLE001
            saldo_info = f"grano={cod_grano} campania={campania} -> ERROR: {exc}"
            lines.append(f"b) {saldo_info}")

    diferencias: List[str] = []
    try:
        granos_ws = {i["codigo"]: i["descripcion"] for i in discovery.codigos_from_response(wslpg.consultar_tipos_grano())}
        granos_cpe = {
            normalize_key(r.get("COD_GRANO")): str(r.get("NOMBRE_GRANO", "")).strip()
            for r in _read_optional(sheets, profile, "dic_granos")
        }
        for codigo, nombre in sorted(granos_ws.items()):
            # Sin tildes, mayusculas ni puntuacion: "MAIZ" == "Maíz".
            if codigo in granos_cpe and normalize_comparable(granos_cpe[codigo]) != normalize_comparable(nombre):
                diferencias.append(f"{codigo}: WSLPG={nombre!r} vs dic_granos={granos_cpe[codigo]!r}")
        lines.append("=" * 100)
        lines.append(f"c) Granos WSLPG={len(granos_ws)} | dic_granos={len(granos_cpe)} | diferencias={len(diferencias)}")
        lines.extend(diferencias)
    except Exception as exc:  # noqa: BLE001
        lines.append(f"c) tipoGranoConsultar -> ERROR: {exc}")

    output_path = profile.data_dir / "cert_raw_field_audit.txt"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")

    _write_log(
        sheets, profile, "INSPECT_CERT_RAW", "OK",
        f"a) COE LPG consultados OK={ok_coe}/{min(limit, len(coes_lpg))}. b) {saldo_info}. "
        f"c) diferencias de granos={len(diferencias)}. Archivo={output_path}",
    )
    logger.info("Diagnostico de certificados generado: %s", output_path)
    return output_path
