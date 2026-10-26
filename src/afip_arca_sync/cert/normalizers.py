"""Normaliza respuestas de WSLPG `cgConsultarXCoe` (certificados de deposito,
retiro, transferencia y preexistentes) a los esquemas de las hojas `CERT`
(una fila por certificado) y `CERT_CTG` (una fila por carta de porte incluida
en un certificado de deposito).

Estructura de la respuesta (contenido de `oReturn`, segun el WSDL de WSLPG):
{"autorizacion": {"coe", "estado", "fechaCertificacion", "pesosResumen",
                  "serviciosResumen", "planta"},
 "cabecera": {"tipoCertificado", "ptoEmision", "nroOrden", "cuitDepositante",
              "codGrano", "campania", ...},
 "primaria": {"ctg": [...], "cartaPorteFerroviaria": [...], "calidad": {...}},
 "retiroTransferencia": {"certificadoDeposito": {"coeCertificadoDeposito",
                         "pesoNeto"}, "cuitReceptor", "nroCartaPorteAUtilizar"},
 "preexistente": {...}, "nroPlanta", "cuitDepositario", "codLocalidad",
 "codProvincia", "kilosDisponible", "pdf", "errores", ...}

Este modulo no consulta AFIP ni escribe en Google Sheets: solo transforma datos.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List

from afip_arca_sync.common.text_utils import (
    first_available,
    normalize_date,
    normalize_key,
    normalize_number,
    normalize_text,
    now_sync,
    remove_heavy_fields,
    to_raw_json,
)

# Google Sheets admite hasta 50.000 caracteres por celda. Por encima de este
# limite el detalle de CTG se omite del RAW_JSON (queda completo en CERT_CTG).
RAW_JSON_MAX_CHARS = 45000

CERT_COLUMNS = [
    "COE",
    "TIPO_CERTIFICADO",
    "ESTADO",
    "FECHA_CERTIFICACION",
    "PTO_EMISION",
    "NRO_ORDEN",
    "CUIT_DEPOSITARIO",
    "NRO_PLANTA",
    "CUIT_TITULAR_PLANTA",
    "RAZON_SOCIAL_PLANTA",
    "COD_PROVINCIA",
    "COD_LOCALIDAD",
    "CUIT_DEPOSITANTE",
    "COD_GRANO",
    "CAMPANIA",
    "PESO_BRUTO_CERTIFICADO",
    "MERMAS_KG",
    "PESO_NETO_CERTIFICADO",
    "KILOS_DISPONIBLES",
    "COE_CERT_DEPOSITO_ORIGEN",
    "CUIT_RECEPTOR",
    "NRO_CARTA_PORTE_A_UTILIZAR",
    "CANT_CTG",
    "CTGS",
    "COD_GRADO",
    "VALOR_FACTOR",
    "SERVICIOS_TOTAL",
    "FUENTE_DESCUBRIMIENTO",
    "FECHA_SYNC",
    "RAW_JSON",
]

CERT_FIELDS_TO_COMPARE = [
    "TIPO_CERTIFICADO",
    "ESTADO",
    "FECHA_CERTIFICACION",
    "PESO_NETO_CERTIFICADO",
    "MERMAS_KG",
    "KILOS_DISPONIBLES",
    "COE_CERT_DEPOSITO_ORIGEN",
    "CUIT_RECEPTOR",
    "CTGS",
    "COD_GRADO",
    "VALOR_FACTOR",
    "SERVICIOS_TOTAL",
]

CERT_CTG_COLUMNS = [
    "CLAVE",
    "COE_CERTIFICADO",
    "TIPO_DOCUMENTO",
    "NRO_CTG",
    "NRO_CARTA_PORTE",
    "PESO_NETO_CONFIRMADO",
    "PORC_HUMEDAD",
    "MERMA_SECADO_KG",
    "MERMA_ZARANDEO_KG",
    "IMPORTE_SECADO",
    "IMPORTE_ZARANDEO",
    "FECHA_SYNC",
]

CERT_CTG_FIELDS_TO_COMPARE = [
    "PESO_NETO_CONFIRMADO",
    "PORC_HUMEDAD",
    "MERMA_SECADO_KG",
    "MERMA_ZARANDEO_KG",
    "IMPORTE_SECADO",
    "IMPORTE_ZARANDEO",
]


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> List[Any]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return value
    return [value]


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value)) if value not in (None, "") else Decimal("0")
    except (InvalidOperation, ValueError):
        return Decimal("0")


def get_errores(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Lista de errores {codigo, descripcion} de una respuesta WSLPG (vacia si no hay)."""

    errores = raw.get("errores") if isinstance(raw, dict) else None
    if not errores:
        return []
    items = errores.get("error") if isinstance(errores, dict) else errores
    return [item for item in _as_list(items) if isinstance(item, dict)]


def get_ctg_items(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """CTG/CPE y cartas de porte ferroviarias incluidas en un certificado de deposito.

    Se ordenan por numero: AFIP devuelve `primaria.ctg` en distinto orden en
    cada consulta y, sin ordenar, la columna CTGS cambiaria sin cambios reales.
    """

    primaria = _as_dict(raw.get("primaria"))
    ctgs = [{**ctg, "_tipo": "CTG"} for ctg in _as_list(primaria.get("ctg")) if isinstance(ctg, dict)]
    cartas = [
        {**carta, "_tipo": "FERROVIARIA"}
        for carta in _as_list(primaria.get("cartaPorteFerroviaria"))
        if isinstance(carta, dict)
    ]

    return sorted(ctgs, key=_ctg_sort_key) + sorted(cartas, key=_ctg_sort_key)


def get_coe(raw: Dict[str, Any]) -> str:
    return normalize_key(_as_dict(raw.get("autorizacion")).get("coe"))


def get_coe_deposito_origen(raw: Dict[str, Any]) -> str:
    retiro = _as_dict(raw.get("retiroTransferencia"))
    return normalize_key(_as_dict(retiro.get("certificadoDeposito")).get("coeCertificadoDeposito"))


def _ctg_number(item: Dict[str, Any]) -> str:
    return normalize_key(first_available(item, ["nroCTG", "nroCtg", "nroCartaPorte", "nroCartaDePorte"]))


def _ctg_sort_key(item: Dict[str, Any]) -> tuple:
    """Orden numerico de CTG/cartas de porte; los numeros no numericos van al final."""

    nro = _ctg_number(item)
    return (0, int(nro), "") if nro.isdigit() else (1, 0, nro)


def _compact_raw_json(raw: Dict[str, Any]) -> str:
    cleaned = remove_heavy_fields(raw, heavy_keys=["pdf"])
    text = to_raw_json(cleaned)

    if len(text) <= RAW_JSON_MAX_CHARS:
        return text

    primaria = _as_dict(cleaned.get("primaria"))
    if primaria:
        cleaned = dict(cleaned)
        cleaned["primaria"] = {
            **primaria,
            "ctg": "[DETALLE_EN_HOJA_CERT_CTG]",
            "cartaPorteFerroviaria": "[DETALLE_EN_HOJA_CERT_CTG]",
        }
        text = to_raw_json(cleaned)

    return text[:RAW_JSON_MAX_CHARS]


def normalize_cert(raw: Dict[str, Any], fuente: str = "") -> Dict[str, Any]:
    """Normaliza un certificado (cualquier tipo) a una fila de la hoja CERT."""

    autorizacion = _as_dict(raw.get("autorizacion"))
    cabecera = _as_dict(raw.get("cabecera"))
    primaria = _as_dict(raw.get("primaria"))
    retiro = _as_dict(raw.get("retiroTransferencia"))
    preexistente = _as_dict(raw.get("preexistente"))
    pesos = _as_dict(autorizacion.get("pesosResumen"))
    servicios = _as_dict(autorizacion.get("serviciosResumen"))
    planta = _as_dict(autorizacion.get("planta"))
    calidad = _as_dict(primaria.get("calidad"))
    deposito_origen = _as_dict(retiro.get("certificadoDeposito"))

    tipo = normalize_text(cabecera.get("tipoCertificado")).upper()

    # Kilos netos del documento segun su tipo: en retiro/transferencia los
    # kilos que salen del deposito de origen; en preexistente el peso
    # declarado; en deposito (o si falta el dato propio) el neto certificado.
    peso_neto = first_available(deposito_origen, ["pesoNeto"]) or first_available(preexistente, ["pesoNeto"])
    if peso_neto in ("", None):
        peso_neto = first_available(pesos, ["pesoNetoCertificado"])

    mermas = (
        _decimal(pesos.get("pesoMermaVolatil"))
        + _decimal(pesos.get("pesoMermaSecado"))
        + _decimal(pesos.get("pesoMermaZarandeo"))
    )

    ctgs = [ctg for ctg in (_ctg_number(item) for item in get_ctg_items(raw)) if ctg]

    nro_planta = first_available(raw, ["nroPlanta"]) or first_available(planta, ["nroPlanta"]) or first_available(
        preexistente, ["nroPlanta"]
    )

    return {
        "COE": get_coe(raw),
        "TIPO_CERTIFICADO": tipo,
        "ESTADO": normalize_text(autorizacion.get("estado")).upper(),
        "FECHA_CERTIFICACION": normalize_date(autorizacion.get("fechaCertificacion")),
        "PTO_EMISION": normalize_key(first_available(autorizacion, ["ptoEmision"]) or cabecera.get("ptoEmision")),
        "NRO_ORDEN": normalize_key(first_available(autorizacion, ["nroOrden"]) or cabecera.get("nroOrden")),
        "CUIT_DEPOSITARIO": normalize_key(raw.get("cuitDepositario")),
        "NRO_PLANTA": normalize_key(nro_planta),
        "CUIT_TITULAR_PLANTA": normalize_key(planta.get("cuitTitularPlanta")),
        "RAZON_SOCIAL_PLANTA": normalize_text(planta.get("razonSocialTitularPlanta")),
        "COD_PROVINCIA": normalize_key(raw.get("codProvincia")),
        "COD_LOCALIDAD": normalize_key(raw.get("codLocalidad")),
        "CUIT_DEPOSITANTE": normalize_key(cabecera.get("cuitDepositante")),
        "COD_GRANO": normalize_key(cabecera.get("codGrano")),
        "CAMPANIA": normalize_key(cabecera.get("campania")),
        "PESO_BRUTO_CERTIFICADO": normalize_number(pesos.get("pesoBrutoCertificado")),
        "MERMAS_KG": normalize_number(mermas) if pesos else "",
        "PESO_NETO_CERTIFICADO": normalize_number(peso_neto),
        "KILOS_DISPONIBLES": normalize_number(raw.get("kilosDisponible")),
        "COE_CERT_DEPOSITO_ORIGEN": get_coe_deposito_origen(raw),
        "CUIT_RECEPTOR": normalize_key(retiro.get("cuitReceptor")),
        "NRO_CARTA_PORTE_A_UTILIZAR": normalize_text(retiro.get("nroCartaPorteAUtilizar")),
        "CANT_CTG": len(ctgs),
        "CTGS": ";".join(ctgs),
        "COD_GRADO": normalize_text(calidad.get("codGrado")),
        "VALOR_FACTOR": normalize_number(calidad.get("valorFactor")),
        "SERVICIOS_TOTAL": normalize_number(servicios.get("servicioTotal")),
        "FUENTE_DESCUBRIMIENTO": fuente,
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": _compact_raw_json(raw),
    }


def normalize_cert_ctgs(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Una fila de CERT_CTG por cada carta de porte incluida en el certificado."""

    coe = get_coe(raw)
    rows: List[Dict[str, Any]] = []

    if not coe:
        return rows

    for item in get_ctg_items(raw):
        nro = _ctg_number(item)
        if not nro:
            continue

        rows.append({
            "CLAVE": f"{coe}-{nro}",
            "COE_CERTIFICADO": coe,
            "TIPO_DOCUMENTO": item["_tipo"],
            "NRO_CTG": nro if item["_tipo"] == "CTG" else "",
            "NRO_CARTA_PORTE": normalize_text(
                first_available(item, ["nroCartaDePorte", "nroCartaPorte"])
            ),
            "PESO_NETO_CONFIRMADO": normalize_number(item.get("pesoNetoConfirmadoDefinitivo")),
            "PORC_HUMEDAD": normalize_number(item.get("porcentajeSecadoHumedad")),
            "MERMA_SECADO_KG": normalize_number(item.get("pesoNetoMermaSecado")),
            "MERMA_ZARANDEO_KG": normalize_number(item.get("pesoNetoMermaZarandeo")),
            "IMPORTE_SECADO": normalize_number(item.get("importeSecado")),
            "IMPORTE_ZARANDEO": normalize_number(item.get("importeZarandeo")),
            "FECHA_SYNC": now_sync(),
        })

    return rows
