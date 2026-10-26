"""Diccionarios para traducir codigos de certificados a lenguaje comprensible.

- `dic_codigos`: una sola hoja con todas las tablas chicas de codigos
  (TABLA | CODIGO | DESCRIPCION | FUENTE | FECHA_SYNC), para no llenar el
  libro de pestanas. Se carga con tablas fijas (documentadas en el WSDL de
  WSLPG) y con tablas que se sincronizan desde WSLPG. Las filas con
  FUENTE = "USUARIO" las carga el usuario a mano y tienen prioridad: nunca se
  pisan al resincronizar.
- `dic_plantas`: plantas de acopio (NRO_PLANTA -> titular y localidad), que
  se arma automaticamente con los datos de cada certificado consultado.

Este modulo no consulta AFIP ni escribe en Google Sheets: solo transforma datos.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from afip_arca_sync.cert.discovery import codigos_from_response
from afip_arca_sync.common.text_utils import first_available, normalize_key, normalize_text, now_sync

DIC_CODIGOS_COLUMNS = ["TABLA", "CODIGO", "DESCRIPCION", "FUENTE", "FECHA_SYNC"]

DIC_PLANTAS_COLUMNS = [
    "NRO_PLANTA",
    "CUIT_TITULAR",
    "RAZON_SOCIAL_TITULAR",
    "COD_PROVINCIA",
    "COD_LOCALIDAD",
    "NOMBRE_LOCALIDAD",
    "FECHA_SYNC",
]

FUENTE_FIJA = "FIJA"
FUENTE_USUARIO = "USUARIO"

# Tablas fijas. Fuente: documentacion embebida en el WSDL de WSLPG
# (CgTipoCertificadoType, LpgEstadoCertificadoType, LpgTipoCertificadoDepType,
# CgTipoTitularGranoType, CgTipoCtgType). Los estados de CPE vienen del manual
# WSCPE; los que figuran "(verificar)" deben confirmarse contra el manual y
# pueden corregirse en la hoja con FUENTE = USUARIO.
TABLAS_FIJAS: Dict[str, Dict[str, str]] = {
    "TIPO_CERTIFICADO": {
        "P": "Deposito",
        "R": "Retiro",
        "T": "Transferencia",
        "E": "Preexistente",
    },
    "ESTADO_CERTIFICADO": {
        "AC": "Activo",
        "PA": "Pendiente de anulacion",
        "AN": "Anulado",
    },
    "TIPO_CERT_DEPOSITO": {
        "1": "F1116/RT",
        "5": "F1116/A",
        "332": "Certificado electronico de deposito",
    },
    "TITULAR_GRANO": {
        "P": "Propio",
        "T": "Tercero",
    },
    "TIPO_CTG": {
        "CTG": "Codigo de trazabilidad de granos",
        "FC": "Flete corto",
        "CPE": "Carta de porte electronica",
    },
    "TIPO_RUBRO_CALIDAD": {
        "B": "Bonificacion",
        "R": "Rebaja",
    },
    "ESTADO_CPE": {
        "AC": "Activa",
        "AN": "Anulada",
        "BR": "Borrador",
        "CN": "Confirmada",
        "RE": "Rechazada",
        "DE": "Desactivada (verificar)",
        "CF": "Confirmacion de arribo (verificar)",
        "CO": "Contingencia (verificar)",
        "PA": "Pendiente de aceptacion (verificar)",
        "PO": "Pendiente (verificar)",
    },
}

# Tablas que se sincronizan desde WSLPG: tabla -> metodo de WslpgClient.
TABLAS_WSLPG = {
    "TIPO_CERT_DEPOSITO": "consultar_tipos_certificado_deposito",
    "GRADO": "consultar_grados_referencia",
    "CAMPANIA": "consultar_campanias",
    "GRANO_WSLPG": "consultar_tipos_grano",
}


def static_codigos_rows() -> List[Dict[str, Any]]:
    fecha_sync = now_sync()
    return [
        {"TABLA": tabla, "CODIGO": codigo, "DESCRIPCION": descripcion, "FUENTE": FUENTE_FIJA, "FECHA_SYNC": fecha_sync}
        for tabla, codigos in TABLAS_FIJAS.items()
        for codigo, descripcion in codigos.items()
    ]


def codigos_rows_from_response(tabla: str, response: Any) -> List[Dict[str, Any]]:
    fecha_sync = now_sync()
    return [
        {
            "TABLA": tabla,
            "CODIGO": item["codigo"],
            "DESCRIPCION": item["descripcion"],
            "FUENTE": "WSLPG",
            "FECHA_SYNC": fecha_sync,
        }
        for item in codigos_from_response(response)
    ]


def merge_codigos_rows(
    existing_rows: Iterable[Dict[str, Any]], new_rows: Iterable[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Fusiona filas nuevas con las existentes. Las filas FUENTE=USUARIO ganan siempre."""

    merged: Dict[tuple, Dict[str, Any]] = {}

    for row in new_rows:
        key = (normalize_text(row.get("TABLA")).upper(), normalize_key(row.get("CODIGO")))
        merged[key] = row

    for row in existing_rows:
        key = (normalize_text(row.get("TABLA")).upper(), normalize_key(row.get("CODIGO")))
        if not key[0] or not key[1]:
            continue
        if normalize_text(row.get("FUENTE")).upper() == FUENTE_USUARIO or key not in merged:
            merged[key] = {column: row.get(column, "") for column in DIC_CODIGOS_COLUMNS}

    return [merged[key] for key in sorted(merged)]


def build_codigos_index(dic_codigos_rows: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Dict[str, str]]:
    """Indice TABLA -> {CODIGO -> DESCRIPCION}. Sin hoja, usa las tablas fijas."""

    index: Dict[str, Dict[str, str]] = {tabla: dict(codigos) for tabla, codigos in TABLAS_FIJAS.items()}

    for row in dic_codigos_rows or []:
        tabla = normalize_text(row.get("TABLA")).upper()
        codigo = normalize_key(row.get("CODIGO"))
        descripcion = normalize_text(row.get("DESCRIPCION"))
        if tabla and codigo and descripcion:
            index.setdefault(tabla, {})[codigo] = descripcion

    return index


def traducir(index: Dict[str, Dict[str, str]], tabla: str, codigo: Any) -> str:
    """Descripcion del codigo; si no esta en el diccionario devuelve el codigo."""

    codigo = normalize_key(codigo)
    if not codigo:
        return ""
    return index.get(tabla, {}).get(codigo, codigo)


def formatear_campania(codigo: Any, index: Optional[Dict[str, Dict[str, str]]] = None) -> str:
    """2425 -> "2024/2025" (o la descripcion que informe WSLPG en dic_codigos)."""

    codigo = normalize_key(codigo)
    if not codigo:
        return ""

    if index and codigo in index.get("CAMPANIA", {}):
        return index["CAMPANIA"][codigo]

    if codigo.isdigit() and len(codigo) in (3, 4):
        first, second = int(codigo[:-2]), int(codigo[-2:])
        century = 1900 if first > 80 else 2000
        return f"{century + first}/{(1900 if second > 80 else 2000) + second}"

    return codigo


# -- plantas ------------------------------------------------------------------
def plantas_from_cert_records(
    cert_records: Iterable[Dict[str, Any]],
    localidades_index: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    localidades_index = localidades_index or {}
    fecha_sync = now_sync()
    rows: Dict[str, Dict[str, Any]] = {}

    for record in cert_records:
        nro_planta = normalize_key(record.get("NRO_PLANTA"))
        if not nro_planta:
            continue

        cod_provincia = normalize_key(record.get("COD_PROVINCIA"))
        cod_localidad = normalize_key(record.get("COD_LOCALIDAD"))

        rows[nro_planta] = {
            "NRO_PLANTA": nro_planta,
            "CUIT_TITULAR": normalize_key(record.get("CUIT_TITULAR_PLANTA") or record.get("CUIT_DEPOSITARIO")),
            "RAZON_SOCIAL_TITULAR": normalize_text(record.get("RAZON_SOCIAL_PLANTA")),
            "COD_PROVINCIA": cod_provincia,
            "COD_LOCALIDAD": cod_localidad,
            "NOMBRE_LOCALIDAD": localidades_index.get(f"{cod_provincia}|{cod_localidad}", ""),
            "FECHA_SYNC": fecha_sync,
        }

    return list(rows.values())


def merge_plantas_rows(
    existing_rows: Iterable[Dict[str, Any]], new_rows: Iterable[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Fusiona por NRO_PLANTA. Un dato nuevo vacio no pisa un dato existente."""

    merged: Dict[str, Dict[str, Any]] = {}

    for row in existing_rows:
        nro = normalize_key(row.get("NRO_PLANTA"))
        if nro:
            merged[nro] = {column: row.get(column, "") for column in DIC_PLANTAS_COLUMNS}

    for row in new_rows:
        nro = normalize_key(row.get("NRO_PLANTA"))
        if not nro:
            continue
        current = merged.setdefault(nro, {column: "" for column in DIC_PLANTAS_COLUMNS})
        for column in DIC_PLANTAS_COLUMNS:
            value = row.get(column, "")
            if normalize_text(value):
                current[column] = value

    return [merged[nro] for nro in sorted(merged, key=lambda value: (len(value), value))]


def build_plantas_index(dic_plantas_rows: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Dict[str, str]]:
    """Indice NRO_PLANTA -> {RAZON_SOCIAL_TITULAR, CUIT_TITULAR, NOMBRE_LOCALIDAD}."""

    index: Dict[str, Dict[str, str]] = {}
    for row in dic_plantas_rows or []:
        nro = normalize_key(first_available(row, ["NRO_PLANTA", "nroPlanta"]))
        if nro:
            index[nro] = {
                "RAZON_SOCIAL_TITULAR": normalize_text(row.get("RAZON_SOCIAL_TITULAR")),
                "CUIT_TITULAR": normalize_key(row.get("CUIT_TITULAR")),
                "NOMBRE_LOCALIDAD": normalize_text(row.get("NOMBRE_LOCALIDAD")),
            }
    return index
