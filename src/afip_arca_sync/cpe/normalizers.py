"""Normaliza la respuesta cruda de WSCPE (Carta de Porte Electronica Automotor)
al esquema de la hoja `CP`.

Este modulo no consulta AFIP ni escribe en Google Sheets: solo transforma datos.
"""

from __future__ import annotations

from typing import Any, Dict

from afip_arca_sync.common.text_utils import (
    deep_find_first,
    first_available,
    normalize_date,
    normalize_number,
    normalize_text,
    now_sync,
    remove_heavy_fields,
    to_raw_json,
)


def normalize_cp(raw_cp: Dict[str, Any]) -> Dict[str, Any]:
    """Normaliza una CPE Automotor estandar.

    Estructura real observada en WSCPE:
    {"cabecera": {...}, "origen": {...}, "datosCarga": {...},
     "destino": {...}, "destinatario": {...}, "transporte": {...}, "pdf": ...}
    """

    cabecera = raw_cp.get("cabecera") or {}
    origen = raw_cp.get("origen") or {}
    datos_carga = raw_cp.get("datosCarga") or {}
    destino = raw_cp.get("destino") or {}
    destinatario = raw_cp.get("destinatario") or {}
    transporte = raw_cp.get("transporte") or {}

    dominios = transporte.get("dominio") or []
    patente_chasis = dominios[0] if isinstance(dominios, list) and len(dominios) >= 1 else ""
    patente_acoplado = dominios[1] if isinstance(dominios, list) and len(dominios) >= 2 else ""

    peso_bruto = first_available(datos_carga, ["pesoBruto", "PESO_BRUTO"])
    peso_tara = first_available(datos_carga, ["pesoTara", "PESO_TARA"])
    peso_neto = ""
    try:
        if peso_bruto not in ("", None) and peso_tara not in ("", None):
            peso_neto = int(peso_bruto) - int(peso_tara)
    except (TypeError, ValueError):
        peso_neto = ""

    peso_bruto_descarga = first_available(datos_carga, ["pesoBrutoDescarga", "PESO_BRUTO_DESCARGA"])
    peso_tara_descarga = first_available(datos_carga, ["pesoTaraDescarga", "PESO_TARA_DESCARGA"])
    peso_neto_descarga = ""
    try:
        if peso_bruto_descarga not in ("", None) and peso_tara_descarga not in ("", None):
            peso_neto_descarga = int(peso_bruto_descarga) - int(peso_tara_descarga)
    except (TypeError, ValueError):
        peso_neto_descarga = ""

    cleaned_raw = remove_heavy_fields(raw_cp, heavy_keys=["pdf"])
    cosecha = datos_carga.get("cosecha") or deep_find_first(raw_cp, ["cosecha"]) or ""

    return {
        "CTG": normalize_text(cabecera.get("nroCTG")),
        "FECHA_EMISION": normalize_date(cabecera.get("fechaEmision")),
        "ESTADO": normalize_text(cabecera.get("estado")),
        "PESO_BRUTO": normalize_number(peso_bruto),
        "PESO_TARA": normalize_number(peso_tara),
        "PESO_NETO": normalize_number(peso_neto),
        "FECHA_DESCARGA": normalize_date(cabecera.get("fechaInicioEstado")),
        "DESVIO": "",
        "FECHA_SYNC": now_sync(),
        "RAW_JSON": to_raw_json(cleaned_raw),
        "TIPO_CPE": normalize_text(cabecera.get("tipoCartaPorte")),
        "SUCURSAL": normalize_text(cabecera.get("sucursal")),
        "NRO_ORDEN": normalize_text(cabecera.get("nroOrden")),
        "FECHA_VENCIMIENTO": normalize_date(cabecera.get("fechaVencimiento")),
        "PESO_BRUTO_DESCARGA": normalize_number(peso_bruto_descarga),
        "PESO_TARA_DESCARGA": normalize_number(peso_tara_descarga),
        "PESO_NETO_DESCARGA": normalize_number(peso_neto_descarga),
        "CUIT_ORIGEN": normalize_text(origen.get("cuit")),
        "CUIT_DESTINO": normalize_text(destino.get("cuit")),
        "CUIT_DESTINATARIO": normalize_text(destinatario.get("cuit")),
        "CUIT_TRANSPORTISTA": normalize_text(transporte.get("cuitTransportista")),
        "CUIT_CHOFER": normalize_text(transporte.get("cuitChofer")),
        "PATENTE_CHASIS": normalize_text(patente_chasis),
        "PATENTE_ACOPLADO": normalize_text(patente_acoplado),
        "COD_GRANO": normalize_text(datos_carga.get("codGrano")),
        "COSECHA": normalize_text(cosecha),
        "COD_PROV_ORIGEN": normalize_text(origen.get("codProvincia")),
        "COD_LOC_ORIGEN": normalize_text(origen.get("codLocalidad")),
        "COD_PROV_DESTINO": normalize_text(destino.get("codProvincia")),
        "COD_LOC_DESTINO": normalize_text(destino.get("codLocalidad")),
        "PLANTA_DESTINO": normalize_text(destino.get("planta")),
        "FECHA_PARTIDA": normalize_date(transporte.get("fechaHoraPartida")),
    }


CP_FIELDS_TO_COMPARE = [
    "ESTADO",
    "PESO_BRUTO",
    "PESO_TARA",
    "PESO_NETO",
    "FECHA_DESCARGA",
    "DESVIO",
    "PESO_BRUTO_DESCARGA",
    "PESO_TARA_DESCARGA",
    "PESO_NETO_DESCARGA",
    "CUIT_DESTINO",
    "CUIT_DESTINATARIO",
    "CUIT_TRANSPORTISTA",
    "CUIT_CHOFER",
    "PATENTE_CHASIS",
    "PATENTE_ACOPLADO",
    "COD_GRANO",
    "COSECHA",
    "PLANTA_DESTINO",
    "FECHA_PARTIDA",
]
