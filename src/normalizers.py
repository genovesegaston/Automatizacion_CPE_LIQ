"""
Normalizadores de respuestas AFIP/ARCA.

Responsabilidades:
- Recibir datos crudos provenientes de Web Services AFIP/ARCA.
- Extraer campos relevantes.
- Convertirlos al formato interno utilizado por Google Sheets.
- Mantener un RAW_JSON para auditoria y trazabilidad.

Este modulo NO consulta AFIP.
Este modulo NO escribe en Google Sheets.
Solo transforma datos.
"""

import json
from datetime import datetime
from typing import Any, Dict


# ============================================================
# FUNCIONES AUXILIARES
# ============================================================

def safe_get(data: Dict[str, Any], *keys: str, default: Any = "") -> Any:
    """
    Obtiene un valor de un diccionario anidado sin romper si falta una clave.

    Ejemplo:
        safe_get(data, "cartaPorte", "estado", default="")

    Equivale a:
        data["cartaPorte"]["estado"]

    Pero si alguna clave no existe, devuelve default.
    """

    current = data

    for key in keys:
        if not isinstance(current, dict):
            return default

        if key not in current:
            return default

        current = current[key]

    if current is None:
        return default

    return current


def first_available(data: Dict[str, Any], *field_names: str, default: Any = "") -> Any:
    """
    Devuelve el primer campo disponible y no vacio dentro de un diccionario.

    Sirve porque AFIP/ARCA puede devolver nombres distintos segun metodo/servicio.

    Ejemplo:
        first_available(data, "ctg", "CTG", "nroCtg")
    """

    for field_name in field_names:
        value = data.get(field_name)

        if value not in (None, ""):
            return value

    return default


def normalize_string(value: Any) -> str:
    """
    Convierte cualquier valor a string limpio.
    """

    if value is None:
        return ""

    return str(value).strip()


def normalize_number(value: Any) -> str:
    """
    Normaliza numeros para escritura en Google Sheets.

    Por ahora devolvemos string limpio.
    Mas adelante podemos convertir a int/float si conviene.
    """

    if value is None:
        return ""

    text = str(value).strip()

    # Evita valores tipo 'None'
    if text.lower() == "none":
        return ""

    return text


def normalize_date(value: Any) -> str:
    """
    Normaliza fechas a string.

    En esta etapa conservamos el valor en formato legible.
    Mas adelante, si AFIP devuelve formatos especificos, podemos convertir a YYYY-MM-DD.
    """

    if value is None:
        return ""

    text = str(value).strip()

    if not text or text.lower() == "none":
        return ""

    return text


def to_raw_json(data: Any) -> str:
    """
    Convierte el dato crudo a JSON para auditoria.

    RAW_JSON permite revisar posteriormente que dato exacto devolvio AFIP/ARCA.
    """

    try:
        return json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
    except Exception:
        return str(data)


def now_sync() -> str:
    """
    Devuelve timestamp local para FECHA_SYNC.
    """

    return datetime.now().isoformat(timespec="seconds")

def deep_find_first(value, keys, default=""):
    wanted = {str(key).lower() for key in keys}

    if isinstance(value, dict):
        for key, nested_value in value.items():
            if str(key).lower() in wanted and nested_value not in (None, ""):
                return nested_value

        for nested_value in value.values():
            found = deep_find_first(nested_value, keys, default=None)
            if found not in (None, ""):
                return found

    elif isinstance(value, list):
        for item in value:
            found = deep_find_first(item, keys, default=None)
            if found not in (None, ""):
                return found

    return default

# ============================================================
# NORMALIZADOR CP
# ============================================================

def remove_heavy_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Elimina campos pesados o binarios antes de guardar RAW_JSON.

    En CPE, AFIP puede devolver el PDF embebido.
    No conviene guardarlo en Google Sheets.
    """

    if not isinstance(data, dict):
        return data

    cleaned = {}

    for key, value in data.items():
        if key.lower() == "pdf":
            cleaned[key] = "[PDF_OMITIDO]"
        elif isinstance(value, dict):
            cleaned[key] = remove_heavy_fields(value)
        else:
            cleaned[key] = value

    return cleaned


def normalize_cp(raw_cp: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normaliza una Carta de Porte Electronica Automotor estandar.

    Estructura real observada en WSCPE:
    {
        "cabecera": {...},
        "origen": {...},
        "datosCarga": {...},
        "destino": {...},
        "destinatario": {...},
        "transporte": {...},
        "pdf": ...
    }
    """

    cabecera = raw_cp.get("cabecera") or {}
    origen = raw_cp.get("origen") or {}
    datos_carga = raw_cp.get("datosCarga") or {}
    destino = raw_cp.get("destino") or {}
    destinatario = raw_cp.get("destinatario") or {}
    transporte = raw_cp.get("transporte") or {}

    dominios = transporte.get("dominio") or []

    patente_chasis = ""
    patente_acoplado = ""

    if isinstance(dominios, list):
        if len(dominios) >= 1:
            patente_chasis = dominios[0]
        if len(dominios) >= 2:
            patente_acoplado = dominios[1]

    peso_bruto = first_available(
        datos_carga,
        "pesoBruto",
        "PESO_BRUTO",
    )

    peso_tara = first_available(
        datos_carga,
        "pesoTara",
        "PESO_TARA",
    )

    peso_neto = ""

    try:
        if peso_bruto not in ("", None) and peso_tara not in ("", None):
            peso_neto = int(peso_bruto) - int(peso_tara)
    except Exception:
        peso_neto = ""

    peso_bruto_descarga = first_available(
        datos_carga,
        "pesoBrutoDescarga",
        "PESO_BRUTO_DESCARGA",
    )

    peso_tara_descarga = first_available(
        datos_carga,
        "pesoTaraDescarga",
        "PESO_TARA_DESCARGA",
    )

    peso_neto_descarga = ""

    try:
        if peso_bruto_descarga not in ("", None) and peso_tara_descarga not in ("", None):
            peso_neto_descarga = int(peso_bruto_descarga) - int(peso_tara_descarga)
    except Exception:
        peso_neto_descarga = ""

    cleaned_raw = remove_heavy_fields(raw_cp)

    return {
        "CTG": normalize_string(cabecera.get("nroCTG")),
        "FECHA_EMISION": normalize_date(cabecera.get("fechaEmision")),
        "ESTADO": normalize_string(cabecera.get("estado")),
        "PESO_BRUTO": normalize_number(peso_bruto),
        "PESO_TARA": normalize_number(peso_tara),
        "PESO_NETO": normalize_number(peso_neto),
        "FECHA_DESCARGA": normalize_date(cabecera.get("fechaInicioEstado")),
        "DESVIO": "",
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(cleaned_raw),
        "TIPO_CPE": normalize_string(cabecera.get("tipoCartaPorte")),
        "SUCURSAL": normalize_string(cabecera.get("sucursal")),
        "NRO_ORDEN": normalize_string(cabecera.get("nroOrden")),
        "FECHA_VENCIMIENTO": normalize_date(cabecera.get("fechaVencimiento")),
        "PESO_BRUTO_DESCARGA": normalize_number(peso_bruto_descarga),
        "PESO_TARA_DESCARGA": normalize_number(peso_tara_descarga),
        "PESO_NETO_DESCARGA": normalize_number(peso_neto_descarga),
        "CUIT_ORIGEN": normalize_string(origen.get("cuit")),
        "CUIT_DESTINO": normalize_string(destino.get("cuit")),
        "CUIT_DESTINATARIO": normalize_string(destinatario.get("cuit")),
        "CUIT_TRANSPORTISTA": normalize_string(transporte.get("cuitTransportista")),
        "CUIT_CHOFER": normalize_string(transporte.get("cuitChofer")),
        "PATENTE_CHASIS": normalize_string(patente_chasis),
        "PATENTE_ACOPLADO": normalize_string(patente_acoplado),
        "COD_GRANO": normalize_string(datos_carga.get("codGrano")),
        "COSECHA": normalize_string(
                datos_carga.get("cosecha")
                or deep_find_first(raw_cp, ["cosecha"], "")
            ),
        "COD_PROV_ORIGEN": normalize_string(origen.get("codProvincia")),
        "COD_LOC_ORIGEN": normalize_string(origen.get("codLocalidad")),
        "COD_PROV_DESTINO": normalize_string(destino.get("codProvincia")),
        "COD_LOC_DESTINO": normalize_string(destino.get("codLocalidad")),
        "PLANTA_DESTINO": normalize_string(destino.get("planta")),
        "FECHA_PARTIDA": normalize_date(transporte.get("fechaHoraPartida")),
    }

# ============================================================
# NORMALIZADOR LPG
# ============================================================

def normalize_lpg(raw_lpg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normaliza una Liquidacion Primaria de Granos.

    Salida compatible con hoja LPG:
    - COE
    - FECHA_EMISION
    - ESTADO
    - TIPO_LIQUIDACION
    - CUIT_EMISOR
    - CUIT_RECEPTOR
    - GRANO
    - KG
    - IMPORTE_TOTAL
    - FECHA_SYNC
    - RAW_JSON
    """

    coe = first_available(
        raw_lpg,
        "COE",
        "coe",
        "nroCOE",
        "numeroCOE",
    )

    fecha_emision = first_available(
        raw_lpg,
        "FECHA_EMISION",
        "fechaEmision",
        "fechaLiquidacion",
        "fecha",
    )

    estado = first_available(
        raw_lpg,
        "ESTADO",
        "estado",
        "descripcionEstado",
    )

    cuit_emisor = first_available(
        raw_lpg,
        "CUIT_EMISOR",
        "cuitEmisor",
        "cuitVendedor",
        "cuitRepresentada",
    )

    cuit_receptor = first_available(
        raw_lpg,
        "CUIT_RECEPTOR",
        "cuitReceptor",
        "cuitComprador",
        "cuitOperador",
    )

    grano = first_available(
        raw_lpg,
        "GRANO",
        "grano",
        "producto",
        "descripcionGrano",
        "descripcionProducto",
    )

    kg = first_available(
        raw_lpg,
        "KG",
        "kg",
        "kilos",
        "pesoNeto",
        "cantidadKg",
    )

    importe_total = first_available(
        raw_lpg,
        "IMPORTE_TOTAL",
        "importeTotal",
        "total",
        "importeNeto",
    )

    return {
        "COE": normalize_string(coe),
        "FECHA_EMISION": normalize_date(fecha_emision),
        "ESTADO": normalize_string(estado),
        "TIPO_LIQUIDACION": "LPG",
        "CUIT_EMISOR": normalize_string(cuit_emisor),
        "CUIT_RECEPTOR": normalize_string(cuit_receptor),
        "GRANO": normalize_string(grano),
        "KG": normalize_number(kg),
        "IMPORTE_TOTAL": normalize_number(importe_total),
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(raw_lpg),
    }

def normalize_lpg_ajuste(raw_ajuste: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normaliza un ajuste de Liquidacion Primaria de Granos.

    Estructura real observada en WSLPG ajusteXCoeConsultar:
    {
        "ajusteUnificado": {
            "ptoEmision": 1,
            "nroOrden": 265639,
            "nroContrato": ...,
            "coeAjustado": 0,
            "ajusteCredito": null,
            "ajusteDebito": {...},
            "totalesUnificados": {...},
            "coe": 330131540695,
            "estado": "AC"
        },
        "pdf": null,
        "errores": null
    }
    """

    ajuste = raw_ajuste.get("ajusteUnificado") or {}
    ajuste_credito = ajuste.get("ajusteCredito") or {}
    ajuste_debito = ajuste.get("ajusteDebito") or {}
    totales = ajuste.get("totalesUnificados") or {}

    # Determinamos si el ajuste es credito o debito.
    if ajuste_debito:
        tipo_ajuste = "DEBITO"
        bloque_importe = ajuste_debito
    elif ajuste_credito:
        tipo_ajuste = "CREDITO"
        bloque_importe = ajuste_credito
    else:
        tipo_ajuste = ""
        bloque_importe = {}

    coe = first_available(
        ajuste,
        "coe",
        "COE",
    )

    fecha_emision = first_available(
        bloque_importe,
        "fechaLiquidacion",
        "fechaEmision",
        "fecha",
    )

    estado = first_available(
        ajuste,
        "estado",
        "descripcionEstado",
    )

    kg = first_available(
        bloque_importe,
        "totalPesoNeto",
        "pesoNeto",
        "kilos",
    )

    importe_total = first_available(
        totales,
        "importeNeto",
        "pagoSCondicion",
        "subTotalGeneral",
        default=first_available(
            bloque_importe,
            "totalNetoAPagar",
            "totalPagoSegunCondicion",
            "operacionConIva",
            "subTotal",
        ),
    )

    return {
        "COE": normalize_string(coe),
        "FECHA_EMISION": normalize_date(fecha_emision),
        "ESTADO": normalize_string(estado),
        "TIPO_LIQUIDACION": "LPG_AJUSTE",
        "CUIT_EMISOR": "",
        "CUIT_RECEPTOR": "",
        "GRANO": "",
        "KG": normalize_number(kg),
        "IMPORTE_TOTAL": normalize_number(importe_total),
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(raw_ajuste),

        # Campos adicionales si existen en hoja LPG
        "FUENTE_SYNC": "ARCA_HTML_RECIBIDAS",
        "TIPO_AJUSTE": tipo_ajuste,
        "PTO_EMISION": normalize_string(ajuste.get("ptoEmision")),
        "NRO_ORDEN": normalize_string(ajuste.get("nroOrden")),
        "NRO_CONTRATO": normalize_string(ajuste.get("nroContrato")),
        "COE_AJUSTADO": normalize_string(ajuste.get("coeAjustado")),
    }

# ============================================================
# NORMALIZADOR LSG
# ============================================================

def normalize_lsg(raw_lsg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normaliza una Liquidacion Secundaria de Granos.

    La estructura de salida es equivalente a LPG, pero TIPO_LIQUIDACION = LSG.
    """

    normalized = normalize_lpg(raw_lsg)
    normalized["TIPO_LIQUIDACION"] = "LSG"

    return normalized


# ============================================================
# PRUEBAS LOCALES
# ============================================================

def test_normalize_cp() -> Dict[str, Any]:
    """
    Prueba local de normalizacion CP con datos ficticios.
    """

    raw = {
        "ctg": "TEST-CTG-003",
        "fechaEmision": "2026-05-21",
        "estado": "ACTIVA",
        "pesoBruto": 30000,
        "pesoTara": 10000,
        "pesoNeto": 20000,
        "fechaDescarga": "",
        "desvio": "NO",
    }

    return normalize_cp(raw)


def normalize_lpg(raw_lpg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normaliza una Liquidacion Primaria de Granos.

    Estructura real observada en WSLPG:
    {
        "liquidacion": {...},
        "autorizacion": {...},
        "pdf": null,
        "errores": null,
        "erroresFormato": null,
        "eventos": null
    }

    Salida compatible con hoja LPG:
    - COE
    - FECHA_EMISION
    - ESTADO
    - TIPO_LIQUIDACION
    - CUIT_EMISOR
    - CUIT_RECEPTOR
    - GRANO
    - KG
    - IMPORTE_TOTAL
    - FECHA_SYNC
    - RAW_JSON
    """

    liquidacion = raw_lpg.get("liquidacion") or {}
    autorizacion = raw_lpg.get("autorizacion") or {}

    coe = first_available(
        autorizacion,
        "coe",
        "COE",
        "numeroCOE",
        "nroCOE",
    )

    fecha_emision = first_available(
        autorizacion,
        "fechaLiquidacion",
        "fechaEmision",
        "fecha",
    )

    estado = first_available(
        autorizacion,
        "estado",
        "descripcionEstado",
    )

    cuit_emisor = first_available(
        liquidacion,
        "cuitVendedor",
        "cuitEmisor",
        "cuitRepresentada",
    )

    cuit_receptor = first_available(
        liquidacion,
        "cuitComprador",
        "cuitReceptor",
        "cuitOperador",
    )

    grano = first_available(
        liquidacion,
        "codGrano",
        "descripcionGrano",
        "producto",
    )

    kg = first_available(
        autorizacion,
        "totalPesoNeto",
        "pesoNeto",
        "kilos",
        default=first_available(
            liquidacion,
            "pesoNetoSinCertificado",
            "pesoNeto",
            "kilos",
        ),
    )

    importe_total = first_available(
        autorizacion,
        "totalNetoAPagar",
        "totalPagoSegunCondicion",
        "operacionConIva",
        "subTotal",
        "importeTotal",
    )

    return {
        "COE": normalize_string(coe),
        "FECHA_EMISION": normalize_date(fecha_emision),
        "ESTADO": normalize_string(estado),
        "TIPO_LIQUIDACION": "LPG",
        "CUIT_EMISOR": normalize_string(cuit_emisor),
        "CUIT_RECEPTOR": normalize_string(cuit_receptor),
        "GRANO": normalize_string(grano),
        "KG": normalize_number(kg),
        "IMPORTE_TOTAL": normalize_number(importe_total),
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(raw_lpg),
    }


def normalize_lsg(raw_lsg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normaliza una Liquidacion Secundaria de Granos.

    La estructura real de LSG puede venir en una clave llamada:
    - liquidaciones
    - liqSecundaria
    - liquidacion
    - autorizacion

    Esta funcion esta preparada para soportar distintos formatos y se ajustara
    cuando obtengamos una respuesta real exitosa de lsgConsultarXCoe.
    """

    # Algunas respuestas pueden traer una lista en "liquidaciones".
    liquidaciones = raw_lsg.get("liquidaciones")

    if isinstance(liquidaciones, list) and liquidaciones:
        base = liquidaciones[0]
    else:
        base = raw_lsg

    liquidacion = (
        base.get("liquidacion")
        or base.get("liqSecundaria")
        or base.get("liquidacionSecundaria")
        or {}
    )

    autorizacion = (
        base.get("autorizacion")
        or base.get("autorizacionSecundaria")
        or base.get("cabecera")
        or {}
    )

    coe = first_available(
        autorizacion,
        "coe",
        "COE",
        "numeroCOE",
        "nroCOE",
        default=first_available(
            liquidacion,
            "coe",
            "COE",
            "numeroCOE",
            "nroCOE",
        ),
    )

    fecha_emision = first_available(
        autorizacion,
        "fechaLiquidacion",
        "fechaEmision",
        "fecha",
        default=first_available(
            liquidacion,
            "fechaLiquidacion",
            "fechaEmision",
            "fecha",
        ),
    )

    estado = first_available(
        autorizacion,
        "estado",
        "descripcionEstado",
        default=first_available(
            liquidacion,
            "estado",
            "descripcionEstado",
        ),
    )

    cuit_emisor = first_available(
        liquidacion,
        "cuitVendedor",
        "cuitEmisor",
        "cuitRepresentada",
        "cuitDepositante",
    )

    cuit_receptor = first_available(
        liquidacion,
        "cuitComprador",
        "cuitReceptor",
        "cuitOperador",
        "cuitDestinatario",
    )

    grano = first_available(
        liquidacion,
        "codGrano",
        "descripcionGrano",
        "producto",
        "descripcionProducto",
    )

    kg = first_available(
        autorizacion,
        "totalPesoNeto",
        "pesoNeto",
        "kilos",
        default=first_available(
            liquidacion,
            "pesoNeto",
            "pesoNetoSinCertificado",
            "kilos",
            "cantidadKg",
        ),
    )

    importe_total = first_available(
        autorizacion,
        "totalNetoAPagar",
        "totalPagoSegunCondicion",
        "operacionConIva",
        "subTotal",
        "importeTotal",
        default=first_available(
            liquidacion,
            "importeTotal",
            "total",
            "importeNeto",
        ),
    )

    return {
        "COE": normalize_string(coe),
        "FECHA_EMISION": normalize_date(fecha_emision),
        "ESTADO": normalize_string(estado),
        "TIPO_LIQUIDACION": "LSG",
        "CUIT_EMISOR": normalize_string(cuit_emisor),
        "CUIT_RECEPTOR": normalize_string(cuit_receptor),
        "GRANO": normalize_string(grano),
        "KG": normalize_number(kg),
        "IMPORTE_TOTAL": normalize_number(importe_total),
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(raw_lsg),
    }

if __name__ == "__main__":
    print("CP normalizada:")
    print(json.dumps(test_normalize_cp(), indent=4, ensure_ascii=False))

    print("\nLPG normalizada:")
    print(json.dumps(test_normalize_lpg(), indent=4, ensure_ascii=False))

    print("\nLSG normalizada:")
    print(json.dumps(test_normalize_lsg(), indent=4, ensure_ascii=False))