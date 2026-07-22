"""Pasos de sincronizacion de Carta de Porte Electronica (CPE Automotor).

Migracion de las funciones `run_sync_cpe_*`, `run_update_cpe_lector`,
`run_sync_dic_granos` y `run_sync_dic_localidades` del monolito original
(`src/sync_engine.py`) al paquete `afip_arca_sync`, con soporte multi-perfil:
cada funcion recibe un `Profile` explicito y construye sus propios clientes
(AFIP, Google Sheets) a partir de ese perfil, sin leer configuracion global.

Este modulo solo consulta informacion en AFIP/ARCA. No emite, no anula, no
confirma, no desvia y no modifica estados en AFIP/ARCA.
"""

from __future__ import annotations

import json
import logging

from afip_arca_sync.afip.wsn_client import build_wscpe_client
from afip_arca_sync.config.defaults import CPE_ESTADOS_ABIERTOS_DEFAULT
from afip_arca_sync.config.profile import Profile
from afip_arca_sync.cpe.diccionarios import (
    DIC_GRANOS_COLUMNS,
    DIC_LOCALIDADES_COLUMNS,
    normalize_granos_response,
    normalize_localidades_response,
    normalize_provincias_response,
)
from afip_arca_sync.cpe.lector import CPE_LECTOR_COLUMNS, build_cpe_lector_rows
from afip_arca_sync.cpe.normalizers import CP_FIELDS_TO_COMPARE, normalize_cp
from afip_arca_sync.sheets.client import build_sheets_client
from afip_arca_sync.sheets.sync_engine import SheetSyncEngine, SyncResult

logger = logging.getLogger(__name__)


def normalize_state_list(states: list[str] | None) -> list[str]:
    """Normaliza una lista de estados CPE.

    Si no se informa lista, usa `CPE_ESTADOS_ABIERTOS_DEFAULT`.
    """

    if not states:
        return CPE_ESTADOS_ABIERTOS_DEFAULT.copy()

    normalized = []

    for state in states:
        clean_state = str(state).strip().upper()

        if clean_state:
            normalized.append(clean_state)

    return normalized or CPE_ESTADOS_ABIERTOS_DEFAULT.copy()


def get_oldest_active_cpe_order(
    profile: Profile,
    sheets,
    tipo_cpe: int,
    sucursal: int,
    active_states: list[str] | None = None,
) -> int | None:
    """Busca en la hoja CP (segun el perfil) el menor NRO_ORDEN de una CPE activa.

    Criterio:
    - Filtra por TIPO_CPE.
    - Filtra por SUCURSAL.
    - Filtra por ESTADO incluido en active_states.
    - Devuelve el NRO_ORDEN mas antiguo.
    - Si no encuentra activas, devuelve None.

    Uso operativo:
    Permite reprocesar desde la carta activa mas antigua hasta el ultimo
    nroOrden informado por AFIP, para detectar cambios de estado posteriores.
    """

    active_states = normalize_state_list(active_states)

    cp_sheet = profile.sheet_name("cp")
    values = sheets.read_range(f"{cp_sheet}!A:ZZ")

    if not values:
        raise ValueError(f"La hoja {cp_sheet} esta vacia o no tiene encabezados.")

    headers = values[0]
    rows = values[1:] if len(values) > 1 else []

    required_columns = [
        "TIPO_CPE",
        "SUCURSAL",
        "NRO_ORDEN",
        "ESTADO",
    ]

    for col in required_columns:
        if col not in headers:
            raise ValueError(
                f"Falta la columna requerida en {cp_sheet}: {col}. "
                "Verificar encabezados de la hoja."
            )

    idx_tipo_cpe = headers.index("TIPO_CPE")
    idx_sucursal = headers.index("SUCURSAL")
    idx_nro_orden = headers.index("NRO_ORDEN")
    idx_estado = headers.index("ESTADO")

    active_orders = []

    for row in rows:
        try:
            row_tipo_cpe = str(row[idx_tipo_cpe]).strip() if idx_tipo_cpe < len(row) else ""
            row_sucursal = str(row[idx_sucursal]).strip() if idx_sucursal < len(row) else ""
            row_nro_orden = str(row[idx_nro_orden]).strip() if idx_nro_orden < len(row) else ""
            row_estado = str(row[idx_estado]).strip().upper() if idx_estado < len(row) else ""

            if not row_nro_orden:
                continue

            if row_tipo_cpe != str(tipo_cpe):
                continue

            if row_sucursal != str(sucursal):
                continue

            if row_estado not in active_states:
                continue

            active_orders.append(int(row_nro_orden))

        except Exception:
            continue

    if not active_orders:
        return None

    return min(active_orders)


def get_last_local_cpe_order(
    profile: Profile,
    sheets,
    tipo_cpe: int,
    sucursal: int,
) -> int:
    """Busca en la hoja CP (segun el perfil) el mayor NRO_ORDEN registrado
    para tipoCPE + sucursal.

    Se usa como fallback cuando no hay CPE activas.
    """

    cp_sheet = profile.sheet_name("cp")
    values = sheets.read_range(f"{cp_sheet}!A:ZZ")

    if not values:
        raise ValueError(f"La hoja {cp_sheet} esta vacia o no tiene encabezados.")

    headers = values[0]
    rows = values[1:] if len(values) > 1 else []

    required_columns = [
        "TIPO_CPE",
        "SUCURSAL",
        "NRO_ORDEN",
    ]

    for col in required_columns:
        if col not in headers:
            raise ValueError(
                f"Falta la columna requerida en {cp_sheet}: {col}. "
                "Verificar encabezados de la hoja."
            )

    idx_tipo_cpe = headers.index("TIPO_CPE")
    idx_sucursal = headers.index("SUCURSAL")
    idx_nro_orden = headers.index("NRO_ORDEN")

    local_orders = []

    for row in rows:
        try:
            row_tipo_cpe = str(row[idx_tipo_cpe]).strip() if idx_tipo_cpe < len(row) else ""
            row_sucursal = str(row[idx_sucursal]).strip() if idx_sucursal < len(row) else ""
            row_nro_orden = str(row[idx_nro_orden]).strip() if idx_nro_orden < len(row) else ""

            if not row_nro_orden:
                continue

            if row_tipo_cpe == str(tipo_cpe) and row_sucursal == str(sucursal):
                local_orders.append(int(row_nro_orden))

        except Exception:
            continue

    return max(local_orders) if local_orders else 0


def run_sync_cpe_automotor(
    profile: Profile,
    tipo_cpe: int,
    sucursal: int,
    nro_orden: int,
    nro_ctg: int | None = None,
) -> SyncResult:
    """Consulta una CPE Automotor real, la normaliza y la sincroniza contra Google Sheets.

    Flujo:
    1. Consulta WSCPE consultarCPEAutomotor.
    2. Normaliza la respuesta.
    3. Inserta o actualiza en la hoja CP (segun el perfil) usando CTG como clave.

    Este proceso solo consulta informacion.
    No emite, no anula, no confirma, no desvia y no modifica estados en AFIP/ARCA.
    """

    wscpe = build_wscpe_client(profile)

    raw_response = wscpe.consultar_cpe_automotor(
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
        nro_orden=nro_orden,
        nro_ctg=nro_ctg,
    )

    if raw_response.get("errores"):
        raise ValueError(
            f"AFIP devolvio errores para CPE CTG {nro_ctg}: {raw_response.get('errores')}"
        )

    normalized_record = normalize_cp(raw_response)

    sheets = build_sheets_client(profile)
    engine = SheetSyncEngine(sheets, log_sheet_name=profile.sheet_name("log"))

    result = engine.sync_records(
        sheet_name=profile.sheet_name("cp"),
        key_field="CTG",
        records=[normalized_record],
        fields_to_compare=CP_FIELDS_TO_COMPARE,
        module_name="SYNC_CPE_AUTOMOTOR",
    )

    logger.info("Sincronizacion CPE Automotor finalizada. %s", result)

    return result


def run_sync_cpe_rango(
    profile: Profile,
    tipo_cpe: int,
    sucursal: int,
    desde_nro_orden: int,
    hasta_nro_orden: int,
) -> SyncResult | None:
    """Consulta y sincroniza CPE Automotor por rango correlativo de nroOrden.

    Flujo:
    1. Recorre desde_nro_orden hasta hasta_nro_orden.
    2. Consulta cada CPE usando tipoCPE + sucursal + nroOrden, sin CTG.
    3. AFIP devuelve el detalle completo, incluyendo CTG.
    4. Normaliza cada respuesta.
    5. Sincroniza contra la hoja CP (segun el perfil) usando CTG como clave.

    Este proceso solo consulta informacion.
    No emite, no anula, no confirma, no desvia y no modifica estados en AFIP/ARCA.

    Devuelve None si no hubo registros sincronizables (rango sin datos).
    """

    if desde_nro_orden > hasta_nro_orden:
        raise ValueError(
            "El nroOrden inicial no puede ser mayor al nroOrden final."
        )

    wscpe = build_wscpe_client(profile)

    normalized_records = []
    consultas_ok = 0
    consultas_sin_datos = 0
    consultas_error = 0

    logger.info(
        "Iniciando sincronizacion CPE por rango. tipoCPE=%s | sucursal=%s | desde=%s | hasta=%s",
        tipo_cpe, sucursal, desde_nro_orden, hasta_nro_orden,
    )

    for nro_orden in range(desde_nro_orden, hasta_nro_orden + 1):
        try:
            logger.info("Consultando CPE nroOrden=%s...", nro_orden)

            raw_response = wscpe.consultar_cpe_automotor(
                tipo_cpe=tipo_cpe,
                sucursal=sucursal,
                nro_orden=nro_orden,
                nro_ctg=None,
            )

            errores = raw_response.get("errores")

            if errores:
                consultas_sin_datos += 1
                logger.warning(
                    "AFIP devolvio errores/avisos para nroOrden=%s: %s",
                    nro_orden,
                    json.dumps(errores, indent=4, ensure_ascii=False),
                )
                continue

            normalized_record = normalize_cp(raw_response)

            ctg = normalized_record.get("CTG")

            if not ctg:
                consultas_error += 1
                logger.warning(
                    "Respuesta sin CTG para nroOrden=%s. "
                    "Se omite para evitar insertar una fila sin clave.",
                    nro_orden,
                )
                continue

            normalized_records.append(normalized_record)
            consultas_ok += 1

            logger.info("CPE encontrada. nroOrden=%s | CTG=%s", nro_orden, ctg)

        except Exception as exc:
            consultas_error += 1
            logger.warning("Error consultando nroOrden=%s: %s", nro_orden, exc)
            continue

    sheets = build_sheets_client(profile)

    if not normalized_records:
        sheets.write_log(
            log_sheet_name=profile.sheet_name("log"),
            modulo="SYNC_CPE_RANGO",
            estado="SIN_DATOS",
            insertados=0,
            actualizados=0,
            errores=consultas_error,
            mensaje=(
                f"Rango sin CPE sincronizables. "
                f"tipoCPE={tipo_cpe}, sucursal={sucursal}, "
                f"desde={desde_nro_orden}, hasta={hasta_nro_orden}, "
                f"sin_datos={consultas_sin_datos}."
            ),
        )

        logger.info(
            "No hubo CPE para sincronizar. Consultas OK=%s | Sin datos=%s | Con error=%s",
            consultas_ok, consultas_sin_datos, consultas_error,
        )
        return None

    engine = SheetSyncEngine(sheets, log_sheet_name=profile.sheet_name("log"))

    result = engine.sync_records(
        sheet_name=profile.sheet_name("cp"),
        key_field="CTG",
        records=normalized_records,
        fields_to_compare=CP_FIELDS_TO_COMPARE,
        module_name="SYNC_CPE_RANGO",
    )

    logger.info(
        "Sincronizacion CPE por rango finalizada. %s | Consultas OK=%s | Sin datos=%s | Con error=%s",
        result, consultas_ok, consultas_sin_datos, consultas_error,
    )

    return result


def run_sync_cpe_auto(
    profile: Profile,
    tipo_cpe: int,
    sucursal: int,
    margen_reproceso: int | None = None,
    active_states: list[str] | None = None,
    max_rango_auto: int | None = None,
) -> SyncResult | None:
    """Sincroniza CPE Automotor de forma automatica por numeracion correlativa.

    Regla operativa:
    1. Si existen CPE activas en la hoja CP:
       DESDE = menor NRO_ORDEN activo.
    2. Si no existen CPE activas:
       DESDE = ultimo NRO_ORDEN local - margen_reproceso.
    3. HASTA = ultimo NRO_ORDEN informado por AFIP.

    Esto permite mantener actualizadas cartas viejas que siguen activas
    y pueden cambiar de estado, pesos, descarga o resolucion.

    Si el caller no especifica `margen_reproceso`, `active_states` o
    `max_rango_auto`, se usan los valores configurados en `profile.sync_params`.
    """

    if margen_reproceso is None:
        margen_reproceso = profile.sync_params.get("margen_reproceso", 20)

    if max_rango_auto is None:
        max_rango_auto = profile.sync_params.get("max_rango_auto", 1000)

    if active_states is None:
        active_states = profile.sync_params.get("estados_activos")

    active_states = normalize_state_list(active_states)

    logger.info(
        "Iniciando sincronizacion automatica CPE. tipoCPE=%s | sucursal=%s | "
        "margen_reproceso_fallback=%s | estados_activos=%s | max_rango_auto=%s",
        tipo_cpe, sucursal, margen_reproceso, ", ".join(active_states), max_rango_auto,
    )

    sheets = build_sheets_client(profile)

    oldest_active_order = get_oldest_active_cpe_order(
        profile=profile,
        sheets=sheets,
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
        active_states=active_states,
    )

    ultimo_local = get_last_local_cpe_order(
        profile=profile,
        sheets=sheets,
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
    )

    logger.info("Ultimo nroOrden local detectado en CP: %s", ultimo_local)

    if oldest_active_order is not None:
        logger.info("CPE activa mas antigua detectada: %s", oldest_active_order)
    else:
        logger.info("No se detectaron CPE activas en CP para ese tipoCPE/sucursal.")

    wscpe = build_wscpe_client(profile)

    response = wscpe.consultar_ultimo_nro_orden_cpe(
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
    )

    if response.get("errores"):
        raise ValueError(
            f"AFIP devolvio errores al consultar ultimo nroOrden: {response.get('errores')}"
        )

    ultimo_afip = response.get("nroOrden")

    if ultimo_afip in (None, ""):
        raise ValueError(
            f"AFIP no devolvio nroOrden en consultarUltNroOrden. Respuesta: {response}"
        )

    ultimo_afip = int(ultimo_afip)

    logger.info("Ultimo nroOrden AFIP: %s", ultimo_afip)

    if ultimo_afip == 0:
        logger.info("AFIP devolvio nroOrden 0. No hay CPE para sincronizar.")
        sheets.write_log(
            log_sheet_name=profile.sheet_name("log"),
            modulo="SYNC_CPE_AUTO",
            estado="SIN_DATOS",
            insertados=0,
            actualizados=0,
            errores=0,
            mensaje=(
                f"AFIP devolvio ultimo nroOrden 0 para "
                f"tipoCPE={tipo_cpe}, sucursal={sucursal}."
            ),
        )
        return None

    if oldest_active_order is not None:
        desde = oldest_active_order
        criterio_desde = "CPE_ESTADO_ABIERTO_MAS_ANTIGUA"
    else:
        if ultimo_local == 0:
            desde = max(1, ultimo_afip - margen_reproceso)
            criterio_desde = "PRIMERA_CORRIDA_MARGEN_AFIP"
        else:
            desde = max(1, ultimo_local - margen_reproceso)
            criterio_desde = "ULTIMO_LOCAL_MENOS_MARGEN"

    hasta = ultimo_afip

    if desde > hasta:
        logger.info("No hay rango nuevo para sincronizar.")
        sheets.write_log(
            log_sheet_name=profile.sheet_name("log"),
            modulo="SYNC_CPE_AUTO",
            estado="SIN_NOVEDADES",
            insertados=0,
            actualizados=0,
            errores=0,
            mensaje=(
                f"Sin novedades. tipoCPE={tipo_cpe}, sucursal={sucursal}, "
                f"ultimo_local={ultimo_local}, ultimo_afip={ultimo_afip}, "
                f"oldest_active_order={oldest_active_order}."
            ),
        )
        return None

    cantidad_a_consultar = hasta - desde + 1

    logger.info(
        "Criterio de inicio de rango: %s | Rango automatico definido: %s a %s | "
        "Cantidad de nroOrden a consultar: %s",
        criterio_desde, desde, hasta, cantidad_a_consultar,
    )

    if cantidad_a_consultar > max_rango_auto:
        mensaje = (
            f"Rango automatico demasiado grande: {cantidad_a_consultar} consultas. "
            f"Limite configurado: {max_rango_auto}. "
            f"tipoCPE={tipo_cpe}, sucursal={sucursal}, desde={desde}, hasta={hasta}."
        )

        sheets.write_log(
            log_sheet_name=profile.sheet_name("log"),
            modulo="SYNC_CPE_AUTO",
            estado="RANGO_EXCESIVO",
            insertados=0,
            actualizados=0,
            errores=1,
            mensaje=mensaje,
        )

        raise ValueError(
            mensaje
            + " Ajustar max_rango_auto o revisar CPE activas antiguas."
        )

    sheets.write_log(
        log_sheet_name=profile.sheet_name("log"),
        modulo="SYNC_CPE_AUTO",
        estado="INICIANDO",
        insertados=0,
        actualizados=0,
        errores=0,
        mensaje=(
            f"Iniciando sync automatico CPE. "
            f"tipoCPE={tipo_cpe}, sucursal={sucursal}, "
            f"desde={desde}, hasta={hasta}, "
            f"criterio={criterio_desde}, "
            f"ultimo_local={ultimo_local}, ultimo_afip={ultimo_afip}, "
            f"oldest_active_order={oldest_active_order}, "
            f"active_states={active_states}."
        ),
    )

    return run_sync_cpe_rango(
        profile=profile,
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
        desde_nro_orden=desde,
        hasta_nro_orden=hasta,
    )


def run_update_cpe_lector(profile: Profile) -> None:
    """Actualiza la hoja cpe_lector (segun el perfil) a partir de la hoja CP.

    Flujo:
    1. Lee CP como base tecnica.
    2. Lee padron_cuit como cache opcional de razones sociales.
    3. Lee dic_granos como diccionario COD_GRANO -> NOMBRE_GRANO.
    4. Lee dic_localidades como diccionario provincia/localidad.
    5. Transforma los registros a formato operativo.
    6. Reemplaza completamente la hoja cpe_lector.
    """

    logger.info("Iniciando actualizacion de cpe_lector.")

    sheets_client = build_sheets_client(profile)

    cp_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("cp"))
    logger.info("Registros leidos desde CP: %s", len(cp_rows))

    try:
        padron_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("padron_cuit"))
    except Exception:
        padron_rows = []
        logger.warning("No se pudo leer padron_cuit. Se continua sin razones sociales.")

    try:
        dic_granos_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("dic_granos"))
    except Exception:
        dic_granos_rows = []
        logger.warning("No se pudo leer dic_granos. Se continua con COD_GRANO.")

    try:
        dic_localidades_rows = sheets_client.read_sheet_as_dicts(profile.sheet_name("dic_localidades"))
    except Exception:
        dic_localidades_rows = []
        logger.warning("No se pudo leer dic_localidades. Se continua con COD_LOC_ORIGEN.")

    logger.info(
        "Registros leidos. padron_cuit=%s | dic_granos=%s | dic_localidades=%s",
        len(padron_rows), len(dic_granos_rows), len(dic_localidades_rows),
    )

    lector_rows = build_cpe_lector_rows(
        cp_rows=cp_rows,
        padron_rows=padron_rows,
        dic_granos_rows=dic_granos_rows,
        dic_localidades_rows=dic_localidades_rows,
    )

    logger.info("Registros generados para cpe_lector: %s", len(lector_rows))

    sheets_client.replace_sheet_values(
        sheet_name=profile.sheet_name("cpe_lector"),
        headers=CPE_LECTOR_COLUMNS,
        rows=lector_rows,
    )

    logger.info("Hoja cpe_lector actualizada correctamente.")


def run_sync_dic_granos(profile: Profile) -> None:
    """Sincroniza dic_granos (segun el perfil) desde WSCPE consultarTiposGrano."""

    logger.info("Iniciando sincronizacion de dic_granos.")

    client = build_wscpe_client(profile)
    response = client.consultar_codigos_grano()

    rows = normalize_granos_response(response)

    logger.info("Granos normalizados: %s", len(rows))

    sheets_client = build_sheets_client(profile)
    sheets_client.replace_sheet_values(
        sheet_name=profile.sheet_name("dic_granos"),
        headers=DIC_GRANOS_COLUMNS,
        rows=rows,
    )

    logger.info("Hoja dic_granos actualizada correctamente.")


def run_sync_dic_localidades(profile: Profile, cod_provincia: int | None = None) -> None:
    """Sincroniza dic_localidades (segun el perfil) desde WSCPE.

    Si cod_provincia viene informado:
        consulta solo esa provincia.

    Si cod_provincia es None:
        consulta todas las provincias desde consultarProvincias
        y luego consulta localidades por cada una.
    """

    logger.info("Iniciando sincronizacion de dic_localidades.")

    client = build_wscpe_client(profile)

    if cod_provincia is not None:
        provincias = [
            {
                "COD_PROVINCIA": str(cod_provincia),
                "NOMBRE_PROVINCIA": "",
            }
        ]
        logger.info("Modo provincia unica. COD_PROVINCIA=%s", cod_provincia)
    else:
        logger.info("Consultando provincias WSCPE...")
        provincias_response = client.consultar_provincias()
        provincias = normalize_provincias_response(provincias_response)
        logger.info("Provincias detectadas: %s", len(provincias))

    all_rows = []

    for provincia in provincias:
        cod = str(provincia.get("COD_PROVINCIA", "")).strip()
        nombre = str(provincia.get("NOMBRE_PROVINCIA", "")).strip()

        if not cod:
            continue

        logger.info("Consultando localidades. Provincia=%s %s", cod, nombre)

        response = client.consultar_localidades_por_provincia(
            cod_provincia=int(cod),
        )

        localidad_rows = normalize_localidades_response(
            response=response,
            cod_provincia=cod,
            nombre_provincia=nombre,
        )

        logger.info("Localidades normalizadas para provincia %s: %s", cod, len(localidad_rows))

        all_rows.extend(localidad_rows)

    logger.info("Total localidades normalizadas: %s", len(all_rows))

    sheets_client = build_sheets_client(profile)
    sheets_client.replace_sheet_values(
        sheet_name=profile.sheet_name("dic_localidades"),
        headers=DIC_LOCALIDADES_COLUMNS,
        rows=all_rows,
    )

    logger.info("Hoja dic_localidades actualizada correctamente.")
