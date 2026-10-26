"""Transforma la hoja tecnica `CERT` en la vista operativa `CERT_LECTOR`:
nombres legibles en lugar de CUIT y codigos AFIP, kilos como numeros, y los
kilos liquidados de cada certificado (cruzando con la hoja LPG).

Este modulo no consulta AFIP ni escribe en Google Sheets: solo transforma datos.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Optional

from afip_arca_sync.cert.diccionarios import (
    build_codigos_index,
    build_plantas_index,
    formatear_campania,
    traducir,
)
from afip_arca_sync.cert.discovery import lpg_cert_links, parse_fecha, to_float
from afip_arca_sync.common.text_utils import normalize_key, normalize_text
from afip_arca_sync.cpe.lector import build_granos_index, build_localidades_index, build_padron_index

CERT_LECTOR_COLUMNS = [
    "FECHA",
    "TIPO",
    "ESTADO",
    "COE",
    "PLANTA",
    "LOCALIDAD_PLANTA",
    "GRANO",
    "CAMPAÑA",
    "KG_CERTIFICADOS",
    "MERMAS_KG",
    "KG_LIQUIDADOS",
    "KG_DISPONIBLES",
    "CANT_CPE",
    "CTGS",
    "COE_DEPOSITO_ORIGEN",
    "RECEPTOR",
    "LIQUIDACIONES",
    "GRADO",
    "FACTOR",
    "SERVICIOS_TOTAL",
]


def build_liquidaciones_index(lpg_rows: Optional[List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """COE certificado -> {"kg": kilos liquidados, "coes": [...], "links": [...]}."""

    index: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"kg": 0.0, "coes": [], "links": []})

    for link in lpg_cert_links(lpg_rows or []):
        entry = index[link["COE_CERTIFICADO"]]
        entry["kg"] += link["KG"]
        entry["links"].append(link)
        if link["COE_LIQUIDACION"] and link["COE_LIQUIDACION"] not in entry["coes"]:
            entry["coes"].append(link["COE_LIQUIDACION"])

    return dict(index)


def nombre_planta(
    row: Dict[str, Any],
    plantas_index: Dict[str, Dict[str, str]],
    padron_index: Dict[str, str],
) -> str:
    nro = normalize_key(row.get("NRO_PLANTA"))
    planta = plantas_index.get(nro, {})
    cuit = normalize_key(row.get("CUIT_TITULAR_PLANTA") or row.get("CUIT_DEPOSITARIO"))

    nombre = (
        normalize_text(row.get("RAZON_SOCIAL_PLANTA"))
        or planta.get("RAZON_SOCIAL_TITULAR", "")
        or padron_index.get(cuit, "")
        or cuit
    )

    if nombre and nro:
        return f"{nombre} (planta {nro})"
    return nombre or (f"Planta {nro}" if nro else "")


def transform_cert_row_to_lector(
    row: Dict[str, Any],
    padron_index: Dict[str, str],
    granos_index: Dict[str, str],
    plantas_index: Dict[str, Dict[str, str]],
    localidades_index: Dict[str, str],
    codigos_index: Dict[str, Dict[str, str]],
    liquidaciones_index: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    coe = normalize_key(row.get("COE"))
    cod_grano = normalize_key(row.get("COD_GRANO"))
    cuit_receptor = normalize_key(row.get("CUIT_RECEPTOR"))
    liquidaciones = liquidaciones_index.get(coe, {})

    nro_planta = normalize_key(row.get("NRO_PLANTA"))
    localidad = plantas_index.get(nro_planta, {}).get("NOMBRE_LOCALIDAD", "") or localidades_index.get(
        f"{normalize_key(row.get('COD_PROVINCIA'))}|{normalize_key(row.get('COD_LOCALIDAD'))}", ""
    )

    output = {
        "FECHA": normalize_text(row.get("FECHA_CERTIFICACION")),
        "TIPO": traducir(codigos_index, "TIPO_CERTIFICADO", row.get("TIPO_CERTIFICADO")),
        "ESTADO": traducir(codigos_index, "ESTADO_CERTIFICADO", row.get("ESTADO")),
        "COE": coe,
        "PLANTA": nombre_planta(row, plantas_index, padron_index),
        "LOCALIDAD_PLANTA": localidad,
        "GRANO": granos_index.get(cod_grano, cod_grano),
        "CAMPAÑA": formatear_campania(row.get("CAMPANIA"), codigos_index),
        "KG_CERTIFICADOS": to_float(row.get("PESO_NETO_CERTIFICADO")),
        "MERMAS_KG": to_float(row.get("MERMAS_KG")),
        "KG_LIQUIDADOS": round(liquidaciones.get("kg", 0.0), 2),
        "KG_DISPONIBLES": to_float(row.get("KILOS_DISPONIBLES")),
        "CANT_CPE": int(to_float(row.get("CANT_CTG"))),
        "CTGS": normalize_text(row.get("CTGS")).replace(";", ", "),
        "COE_DEPOSITO_ORIGEN": normalize_key(row.get("COE_CERT_DEPOSITO_ORIGEN")),
        "RECEPTOR": padron_index.get(cuit_receptor, cuit_receptor),
        "LIQUIDACIONES": ", ".join(liquidaciones.get("coes", [])),
        "GRADO": traducir(codigos_index, "GRADO", row.get("COD_GRADO")),
        "FACTOR": to_float(row.get("VALOR_FACTOR")) or "",
        "SERVICIOS_TOTAL": to_float(row.get("SERVICIOS_TOTAL")),
    }

    return {column: output.get(column, "") for column in CERT_LECTOR_COLUMNS}


def build_cert_lector_rows(
    cert_rows: List[Dict[str, Any]],
    lpg_rows: Optional[List[Dict[str, Any]]] = None,
    padron_rows: Optional[List[Dict[str, Any]]] = None,
    dic_granos_rows: Optional[List[Dict[str, Any]]] = None,
    dic_plantas_rows: Optional[List[Dict[str, Any]]] = None,
    dic_localidades_rows: Optional[List[Dict[str, Any]]] = None,
    dic_codigos_rows: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Genera CERT_LECTOR ordenada por fecha de certificacion (mas reciente primero)."""

    padron_index = build_padron_index(padron_rows)
    granos_index = build_granos_index(dic_granos_rows)
    plantas_index = build_plantas_index(dic_plantas_rows)
    localidades_index = build_localidades_index(dic_localidades_rows)
    codigos_index = build_codigos_index(dic_codigos_rows)
    liquidaciones_index = build_liquidaciones_index(lpg_rows)

    output = [
        transform_cert_row_to_lector(
            row, padron_index, granos_index, plantas_index, localidades_index, codigos_index, liquidaciones_index
        )
        for row in cert_rows
        if normalize_key(row.get("COE"))
    ]

    output.sort(key=lambda r: (parse_fecha(r["FECHA"]) or date.min, r["COE"]), reverse=True)
    return output
