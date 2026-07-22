"""Normaliza respuestas crudas de WSLPG (LPG, ajustes de LPG y LSG) al
esquema de las hojas `LPG`/`LSG`.

Nota de depuracion: la version original (`src/normalizers.py`) definia
`normalize_lpg()` y `normalize_lsg()` DOS VECES cada una; Python se queda con
la ultima definicion y la primera quedaba muerta (nunca se ejecutaba). Aqui
solo se conserva la version que realmente estaba activa.
"""

from __future__ import annotations

from typing import Any, Dict

from afip_arca_sync.common.text_utils import (
    first_available,
    normalize_date,
    normalize_number,
    normalize_text,
    now_sync,
    to_raw_json,
)


def normalize_lpg(raw_lpg: Dict[str, Any]) -> Dict[str, Any]:
    """Normaliza una Liquidacion Primaria de Granos.

    Estructura real observada en WSLPG:
    {"liquidacion": {...}, "autorizacion": {...}, "pdf": null, "errores": null, ...}
    """

    liquidacion = raw_lpg.get("liquidacion") or {}
    autorizacion = raw_lpg.get("autorizacion") or {}

    coe = first_available(autorizacion, ["coe", "COE", "numeroCOE", "nroCOE"])
    fecha_emision = first_available(autorizacion, ["fechaLiquidacion", "fechaEmision", "fecha"])
    estado = first_available(autorizacion, ["estado", "descripcionEstado"])
    cuit_emisor = first_available(liquidacion, ["cuitVendedor", "cuitEmisor", "cuitRepresentada"])
    cuit_receptor = first_available(liquidacion, ["cuitComprador", "cuitReceptor", "cuitOperador"])
    grano = first_available(liquidacion, ["codGrano", "descripcionGrano", "producto"])

    kg = first_available(autorizacion, ["totalPesoNeto", "pesoNeto", "kilos"]) or first_available(
        liquidacion, ["pesoNetoSinCertificado", "pesoNeto", "kilos"]
    )

    importe_total = first_available(
        autorizacion, ["totalNetoAPagar", "totalPagoSegunCondicion", "operacionConIva", "subTotal", "importeTotal"]
    )

    return {
        "COE": normalize_text(coe),
        "FECHA_EMISION": normalize_date(fecha_emision),
        "ESTADO": normalize_text(estado),
        "TIPO_LIQUIDACION": "LPG",
        "CUIT_EMISOR": normalize_text(cuit_emisor),
        "CUIT_RECEPTOR": normalize_text(cuit_receptor),
        "GRANO": normalize_text(grano),
        "KG": normalize_number(kg),
        "IMPORTE_TOTAL": normalize_number(importe_total),
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(raw_lpg),
    }


def normalize_lpg_ajuste(raw_ajuste: Dict[str, Any]) -> Dict[str, Any]:
    """Normaliza un ajuste de LPG (WSLPG ajusteXCoeConsultar).

    Estructura real observada:
    {"ajusteUnificado": {"ptoEmision":.., "nroOrden":.., "coeAjustado":..,
     "ajusteCredito": null|{...}, "ajusteDebito": null|{...},
     "totalesUnificados": {...}, "coe":.., "estado":..}, "pdf":.., "errores":..}
    """

    ajuste = raw_ajuste.get("ajusteUnificado") or {}
    ajuste_credito = ajuste.get("ajusteCredito") or {}
    ajuste_debito = ajuste.get("ajusteDebito") or {}
    totales = ajuste.get("totalesUnificados") or {}

    if ajuste_debito:
        tipo_ajuste = "DEBITO"
        bloque_importe = ajuste_debito
    elif ajuste_credito:
        tipo_ajuste = "CREDITO"
        bloque_importe = ajuste_credito
    else:
        tipo_ajuste = ""
        bloque_importe = {}

    coe = first_available(ajuste, ["coe", "COE"])
    fecha_emision = first_available(bloque_importe, ["fechaLiquidacion", "fechaEmision", "fecha"])
    estado = first_available(ajuste, ["estado", "descripcionEstado"])
    kg = first_available(bloque_importe, ["totalPesoNeto", "pesoNeto", "kilos"])

    importe_total = first_available(
        totales, ["importeNeto", "pagoSCondicion", "subTotalGeneral"]
    ) or first_available(
        bloque_importe, ["totalNetoAPagar", "totalPagoSegunCondicion", "operacionConIva", "subTotal"]
    )

    return {
        "COE": normalize_text(coe),
        "FECHA_EMISION": normalize_date(fecha_emision),
        "ESTADO": normalize_text(estado),
        "TIPO_LIQUIDACION": "LPG_AJUSTE",
        "CUIT_EMISOR": "",
        "CUIT_RECEPTOR": "",
        "GRANO": "",
        "KG": normalize_number(kg),
        "IMPORTE_TOTAL": normalize_number(importe_total),
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(raw_ajuste),
        "FUENTE_SYNC": "ARCA_HTML_RECIBIDAS",
        "TIPO_AJUSTE": tipo_ajuste,
        "PTO_EMISION": normalize_text(ajuste.get("ptoEmision")),
        "NRO_ORDEN": normalize_text(ajuste.get("nroOrden")),
        "NRO_CONTRATO": normalize_text(ajuste.get("nroContrato")),
        "COE_AJUSTADO": normalize_text(ajuste.get("coeAjustado")),
    }


def normalize_lsg(raw_lsg: Dict[str, Any]) -> Dict[str, Any]:
    """Normaliza una Liquidacion Secundaria de Granos.

    Tolera varias formas de respuesta (liquidaciones/liqSecundaria/etc.)
    ya que WSLPG no siempre estructura LSG igual que LPG.
    """

    liquidaciones = raw_lsg.get("liquidaciones")
    base = liquidaciones[0] if isinstance(liquidaciones, list) and liquidaciones else raw_lsg

    liquidacion = base.get("liquidacion") or base.get("liqSecundaria") or base.get("liquidacionSecundaria") or {}
    autorizacion = base.get("autorizacion") or base.get("autorizacionSecundaria") or base.get("cabecera") or {}

    coe = first_available(autorizacion, ["coe", "COE", "numeroCOE", "nroCOE"]) or first_available(
        liquidacion, ["coe", "COE", "numeroCOE", "nroCOE"]
    )
    fecha_emision = first_available(
        autorizacion, ["fechaLiquidacion", "fechaEmision", "fecha"]
    ) or first_available(liquidacion, ["fechaLiquidacion", "fechaEmision", "fecha"])
    estado = first_available(autorizacion, ["estado", "descripcionEstado"]) or first_available(
        liquidacion, ["estado", "descripcionEstado"]
    )
    cuit_emisor = first_available(liquidacion, ["cuitVendedor", "cuitEmisor", "cuitRepresentada", "cuitDepositante"])
    cuit_receptor = first_available(liquidacion, ["cuitComprador", "cuitReceptor", "cuitOperador", "cuitDestinatario"])
    grano = first_available(liquidacion, ["codGrano", "descripcionGrano", "producto", "descripcionProducto"])

    kg = first_available(autorizacion, ["totalPesoNeto", "pesoNeto", "kilos"]) or first_available(
        liquidacion, ["pesoNeto", "pesoNetoSinCertificado", "kilos", "cantidadKg"]
    )
    importe_total = first_available(
        autorizacion, ["totalNetoAPagar", "totalPagoSegunCondicion", "operacionConIva", "subTotal", "importeTotal"]
    ) or first_available(liquidacion, ["importeTotal", "total", "importeNeto"])

    return {
        "COE": normalize_text(coe),
        "FECHA_EMISION": normalize_date(fecha_emision),
        "ESTADO": normalize_text(estado),
        "TIPO_LIQUIDACION": "LSG",
        "CUIT_EMISOR": normalize_text(cuit_emisor),
        "CUIT_RECEPTOR": normalize_text(cuit_receptor),
        "GRANO": normalize_text(grano),
        "KG": normalize_number(kg),
        "IMPORTE_TOTAL": normalize_number(importe_total),
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(raw_lsg),
    }


LPG_FIELDS_TO_COMPARE = [
    "ESTADO",
    "TIPO_LIQUIDACION",
    "CUIT_EMISOR",
    "CUIT_RECEPTOR",
    "GRANO",
    "KG",
    "IMPORTE_TOTAL",
    "FECHA_EMISION",
]

LSG_FIELDS_TO_COMPARE = list(LPG_FIELDS_TO_COMPARE)
