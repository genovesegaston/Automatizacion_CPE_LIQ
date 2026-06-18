from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional


LPG_LECTOR_COLUMNS = [
    "FECHA",
    "CONTRAPARTE",
    "CUIT_CONTRAPARTE",
    "GRANO",
    "COD_GRANO",
    "COE",
    "KG_NETOS_LIQUIDADOS",
    "TN_NETAS_LIQUIDADAS",
    "PRECIO_VENTA_PROMEDIO",
    "FLETE",
    "DEDUCCIONES",
    "RETENCION_GANANCIAS",
    "RETENCION_IVA",
    "TOTAL_RETENCIONES",
    "TOTAL_PERCEPCIONES",
    "TOTAL_OPERACION",
    "NETO_A_COBRAR",
    "PAGO_CBU",
    "PAGO_CC",
]


NUMERIC_COLUMNS = {
    "KG_NETOS_LIQUIDADOS",
    "TN_NETAS_LIQUIDADAS",
    "PRECIO_VENTA_PROMEDIO",
    "FLETE",
    "DEDUCCIONES",
    "RETENCION_GANANCIAS",
    "RETENCION_IVA",
    "TOTAL_RETENCIONES",
    "TOTAL_PERCEPCIONES",
    "TOTAL_OPERACION",
    "NETO_A_COBRAR",
    "PAGO_CBU",
    "PAGO_CC",
}


def normalize_key(value: Any) -> str:
    if value is None:
        return ""

    text = str(value).strip()

    if text.endswith(".0"):
        text = text[:-2]

    return text


def normalize_text(value: Any) -> str:
    if value is None:
        return ""

    return str(value).strip()


def to_decimal(value: Any) -> Decimal:
    if value is None or value == "":
        return Decimal("0")

    try:
        return Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def to_float(value: Any) -> float:
    """
    Devuelve float real para que Google Sheets lo interprete como numero.
    No devuelve string decimal.
    """

    return float(to_decimal(value))


def safe_tn_from_kg(value: Any) -> float:
    return float(to_decimal(value) / Decimal("1000"))


def get_nested(data: Dict[str, Any], path: str, default: Any = "") -> Any:
    current: Any = data

    for part in path.split("."):
        if not isinstance(current, dict):
            return default

        if part not in current:
            return default

        current = current.get(part)

    return current if current is not None else default


def ensure_list(value: Any) -> List[Any]:
    if value is None or value == "":
        return []

    if isinstance(value, list):
        return value

    return [value]


def first_available(row: Dict[str, Any], keys: List[str], default: Any = "") -> Any:
    for key in keys:
        value = row.get(key)

        if value not in (None, ""):
            return value

    return default


def deep_find_first(data: Any, keys: List[str], default: Any = "") -> Any:
    """
    Busca recursivamente la primera clave coincidente dentro de un JSON.

    Se usa para liquidaciones de ajuste, porque algunas respuestas no traen
    la informacion en las mismas rutas que una LPG normal.
    """

    wanted = {key.lower() for key in keys}

    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).lower() in wanted and value not in (None, ""):
                return value

        for value in data.values():
            found = deep_find_first(value, keys, default=None)
            if found not in (None, ""):
                return found

    elif isinstance(data, list):
        for item in data:
            found = deep_find_first(item, keys, default=None)
            if found not in (None, ""):
                return found

    return default


def parse_raw_json(raw_json: str) -> Dict[str, Any]:
    if not raw_json:
        return {}

    try:
        data = json.loads(raw_json)

        if isinstance(data, dict):
            return data

        return {}

    except Exception:
        return {}


def build_padron_index(
    padron_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    index: Dict[str, str] = {}

    if not padron_rows:
        return index

    for row in padron_rows:
        cuit = normalize_key(row.get("CUIT", ""))
        razon_social = normalize_text(
            first_available(
                row,
                [
                    "RAZON_SOCIAL",
                    "razonSocial",
                    "razon_social",
                    "NOMBRE",
                ],
                "",
            )
        )

        if cuit and razon_social:
            index[cuit] = razon_social

    return index


def build_granos_index(
    dic_granos_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    index: Dict[str, str] = {}

    if not dic_granos_rows:
        return index

    for row in dic_granos_rows:
        cod_grano = normalize_key(
            first_available(
                row,
                [
                    "COD_GRANO",
                    "codGrano",
                    "codigoGrano",
                    "codigo",
                ],
                "",
            )
        )

        nombre_grano = normalize_text(
            first_available(
                row,
                [
                    "NOMBRE_GRANO",
                    "nombreGrano",
                    "descripcion",
                    "nombre",
                ],
                "",
            )
        )

        if cod_grano and nombre_grano:
            index[cod_grano] = nombre_grano

    return index


def get_retenciones(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    retenciones = get_nested(
        data,
        "autorizacion.retenciones.retencionReturn",
        [],
    )

    output: List[Dict[str, Any]] = []

    for item in ensure_list(retenciones):
        if isinstance(item, dict):
            output.append(item)

    # Fallback por si una liquidacion de ajuste trae retenciones en otra rama.
    if not output:
        possible = deep_find_first(
            data,
            [
                "retencionReturn",
                "retenciones",
            ],
            [],
        )

        for item in ensure_list(possible):
            if isinstance(item, dict):
                output.append(item)

    return output


def sum_retenciones_by_codigo(data: Dict[str, Any], codigo: str) -> float:
    codigo = codigo.upper().strip()
    total = Decimal("0")

    for item in get_retenciones(data):
        importe = to_decimal(item.get("importeRetencion", 0))
        retencion = item.get("retencion", {})

        if not isinstance(retencion, dict):
            codigo_concepto = normalize_key(item.get("codigoConcepto", "")).upper()
        else:
            codigo_concepto = normalize_key(retencion.get("codigoConcepto", "")).upper()

        if codigo_concepto == codigo:
            total += importe

    return float(total)


def get_fecha(data: Dict[str, Any], row: Dict[str, Any]) -> str:
    value = (
        get_nested(data, "autorizacion.fechaLiquidacion", "")
        or deep_find_first(
            data,
            [
                "fechaLiquidacion",
                "fechaAjuste",
                "fechaEmision",
                "fecha",
            ],
            "",
        )
        or row.get("FECHA_LIQUIDACION", "")
        or row.get("FECHA", "")
    )

    return normalize_text(value)


def get_coe(data: Dict[str, Any], row: Dict[str, Any]) -> str:
    value = (
        get_nested(data, "autorizacion.coe", "")
        or deep_find_first(data, ["coe"], "")
        or row.get("COE", "")
    )

    return normalize_key(value)


def get_cuit_contraparte(data: Dict[str, Any], row: Dict[str, Any]) -> str:
    """
    Para Macondo como vendedor, la contraparte operativa es el comprador/emisor.
    En ajustes puede venir fuera de liquidacion.cuitComprador, por eso hay fallback recursivo.
    """

    value = (
        get_nested(data, "liquidacion.cuitComprador", "")
        or deep_find_first(
            data,
            [
                "cuitComprador",
                "cuitEmisor",
                "cuitLiquidador",
                "cuitContraparte",
            ],
            "",
        )
        or row.get("CUIT_COMPRADOR", "")
        or row.get("CUIT_CONTRAPARTE", "")
    )

    return normalize_key(value)


def get_cod_grano(data: Dict[str, Any], row: Dict[str, Any]) -> str:
    value = (
        get_nested(data, "liquidacion.codGrano", "")
        or deep_find_first(
            data,
            [
                "codGrano",
                "codigoGrano",
                "grano",
            ],
            "",
        )
        or row.get("COD_GRANO", "")
    )

    return normalize_key(value)


def get_kg_netos(data: Dict[str, Any], row: Dict[str, Any]) -> Any:
    return (
        get_nested(data, "autorizacion.totalPesoNeto", "")
        or get_nested(data, "liquidacion.pesoNetoSinCertificado", "")
        or deep_find_first(
            data,
            [
                "totalPesoNeto",
                "pesoNeto",
                "pesoNetoSinCertificado",
                "kgNetos",
                "kilosNetos",
            ],
            "",
        )
        or row.get("KG_NETOS_LIQUIDADOS", "")
    )


def get_total_operacion(data: Dict[str, Any], row: Dict[str, Any]) -> Any:
    return (
        get_nested(data, "autorizacion.operacionConIva", "")
        or deep_find_first(
            data,
            [
                "operacionConIva",
                "totalOperacion",
                "importeTotalOperacion",
                "total",
                "subTotal",
            ],
            "",
        )
        or row.get("TOTAL_OPERACION", "")
    )


def transform_lpg_row_to_lpg_lector(
    row: Dict[str, Any],
    padron_index: Optional[Dict[str, str]] = None,
    granos_index: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    padron_index = padron_index or {}
    granos_index = granos_index or {}

    raw_json = normalize_text(row.get("RAW_JSON", ""))
    data = parse_raw_json(raw_json)

    autorizacion = data.get("autorizacion", {})
    liquidacion = data.get("liquidacion", {})

    if not isinstance(autorizacion, dict):
        autorizacion = {}

    if not isinstance(liquidacion, dict):
        liquidacion = {}

    fecha = get_fecha(data, row)
    coe = get_coe(data, row)

    cuit_contraparte = get_cuit_contraparte(data, row)
    contraparte = padron_index.get(cuit_contraparte, cuit_contraparte)

    cod_grano = get_cod_grano(data, row)
    grano = granos_index.get(cod_grano, cod_grano)

    kg_netos = get_kg_netos(data, row)

    total_operacion = get_total_operacion(data, row)

    return {
        "FECHA": fecha,
        "CONTRAPARTE": contraparte,
        "CUIT_CONTRAPARTE": cuit_contraparte,
        "GRANO": grano,
        "COD_GRANO": cod_grano,
        "COE": coe,
        "KG_NETOS_LIQUIDADOS": to_float(kg_netos),
        "TN_NETAS_LIQUIDADAS": safe_tn_from_kg(kg_netos),
        "PRECIO_VENTA_PROMEDIO": to_float(
            autorizacion.get("precioOperacion")
            or deep_find_first(data, ["precioOperacion", "precioPromedio"], "")
        ),
        "FLETE": to_float(
            liquidacion.get("precioFleteTn")
            or deep_find_first(data, ["precioFleteTn", "flete"], "")
        ),
        "DEDUCCIONES": to_float(
            autorizacion.get("totalDeduccion")
            or deep_find_first(data, ["totalDeduccion", "deducciones"], "")
        ),
        "RETENCION_GANANCIAS": sum_retenciones_by_codigo(data, "RG"),
        "RETENCION_IVA": sum_retenciones_by_codigo(data, "RI"),
        "TOTAL_RETENCIONES": to_float(
            autorizacion.get("totalRetencion")
            or deep_find_first(data, ["totalRetencion", "totalRetenciones"], "")
        ),
        "TOTAL_PERCEPCIONES": to_float(
            autorizacion.get("totalPercepcion")
            or deep_find_first(data, ["totalPercepcion", "totalPercepciones"], "")
        ),
        "TOTAL_OPERACION": to_float(total_operacion),
        "NETO_A_COBRAR": to_float(
            autorizacion.get("totalNetoAPagar")
            or deep_find_first(data, ["totalNetoAPagar", "netoAPagar"], "")
        ),
        "PAGO_CBU": to_float(
            autorizacion.get("totalIvaRg4310_18")
            or deep_find_first(data, ["totalIvaRg4310_18", "ivaRg4310", "pagoCbu"], "")
        ),
        "PAGO_CC": to_float(
            autorizacion.get("totalPagoSegunCondicion")
            or deep_find_first(data, ["totalPagoSegunCondicion", "pagoSegunCondicion"], "")
        ),
    }


def build_lpg_lector_rows(
    lpg_rows: List[Dict[str, Any]],
    padron_rows: Optional[List[Dict[str, Any]]] = None,
    dic_granos_rows: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    padron_index = build_padron_index(padron_rows)
    granos_index = build_granos_index(dic_granos_rows)

    output_rows: List[Dict[str, Any]] = []

    for row in lpg_rows:
        lector_row = transform_lpg_row_to_lpg_lector(
            row=row,
            padron_index=padron_index,
            granos_index=granos_index,
        )

        if any(str(value).strip() for value in lector_row.values()):
            output_rows.append(lector_row)

    return output_rows