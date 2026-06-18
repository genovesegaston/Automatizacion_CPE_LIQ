from __future__ import annotations

from typing import Any, Dict, List, Optional


CPE_LECTOR_COLUMNS = [
    "NOMBRE_GRANO",
    "CAMPAÑA",
    "NOMBRE_LOCALIDAD",
    "CTG",
    "FECHA_EMISION",
    "ESTADO",
    "PESO_BRUTO_DESCARGA",
    "PESO_TARA_DESCARGA",
    "PESO_NETO_DESCARGA",
    "FECHA_DESCARGA",
    "DESVIO",
    "NRO_ORDEN",
    "FECHA_VENCIMIENTO",
    "PESO_BRUTO",
    "PESO_TARA",
    "PESO_NETO",
    "CUIT_DESTINO",
    "RAZON_SOCIAL_DESTINO",
    "CUIT_DESTINATARIO",
    "RAZON_SOCIAL_DESTINATARIO",
    "CUIT_TRANSPORTE",
    "NOMBRE_TRANSPORTE",
    "CUIT_CHOFER",
    "NOMBRE_CHOFER",
    "PATENTE_CHASIS",
    "PATENTE_ACOPLADO",
]


# Diccionario inicial. Luego podemos ampliarlo desde ARCA o desde una hoja dic_granos.
DIC_GRANOS = {
    "19": "SOJA",
    "23": "MAIZ",
    "15": "TRIGO",
    "7": "SORGO",
    "5": "POROTO",
    "6": "GIRASOL",
}


# Diccionario inicial mínimo. Luego podemos ampliarlo desde consulta ARCA o hoja dic_localidades.
DIC_LOCALIDADES = {
    # Completar con códigos reales observados en CP.
    # Ejemplo:
    # "1234": "LAS LAJITAS",
}


def normalize_key(value: Any) -> str:
    if value is None:
        return ""

    text = str(value).strip()

    if text.endswith(".0"):
        text = text[:-2]

    return text


def first_available(row: Dict[str, Any], keys: List[str], default: str = "") -> Any:
    """
    Devuelve el primer valor no vacío encontrado para una lista de posibles nombres de columna.
    Permite tolerar diferencias entre encabezados del SOAP normalizado y la hoja CP.
    """

    for key in keys:
        if key in row and row.get(key) not in (None, ""):
            return row.get(key)

    return default


def get_nombre_grano(
    row: Dict[str, Any],
    granos_index: Optional[Dict[str, str]] = None,
) -> str:
    """
    Devuelve nombre de grano a partir de COD_GRANO usando dic_granos.
    Si no encuentra equivalencia, devuelve el código.
    """

    granos_index = granos_index or {}

    codigo = normalize_key(
        first_available(
            row,
            [
                "COD_GRANO",
                "CODIGO_GRANO",
                "GRANO",
                "codGrano",
                "codigoGrano",
            ],
        )
    )

    if not codigo:
        return ""

    return granos_index.get(codigo, codigo)


def get_nombre_localidad(
    row: Dict[str, Any],
    localidades_index: Optional[Dict[str, str]] = None,
) -> str:
    """
    Devuelve nombre de localidad de origen usando:
        COD_PROV_ORIGEN + COD_LOC_ORIGEN

    Si no encuentra equivalencia, devuelve COD_LOC_ORIGEN.
    """

    localidades_index = localidades_index or {}

    cod_provincia = normalize_key(
        first_available(
            row,
            [
                "COD_PROV_ORIGEN",
                "COD_PROVINCIA_ORIGEN",
                "codProvinciaOrigen",
                "codProvincia",
            ],
        )
    )

    cod_localidad = normalize_key(
        first_available(
            row,
            [
                "COD_LOC_ORIGEN",
                "COD_LOCALIDAD_ORIGEN",
                "codLocalidadOrigen",
                "codLocalidad",
            ],
        )
    )

    if not cod_provincia or not cod_localidad:
        return ""

    key = f"{cod_provincia}|{cod_localidad}"

    return localidades_index.get(key, cod_localidad)

def get_campania(row: Dict[str, Any]) -> str:
    """
    CAMPAÑA se toma directamente desde COSECHA devuelto por SOAP.
    No se calcula por fecha ni se estima.
    """

    return str(
        first_available(
            row,
            [
                "COSECHA",
                "cosecha",
            ],
            "",
        )
    ).strip()

def build_padron_index(padron_rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, str]:
    """
    Construye índice CUIT -> razón social desde una hoja/cache padron_cuit.
    Si todavía no existe padron_cuit, devuelve índice vacío.
    """

    index: Dict[str, str] = {}

    if not padron_rows:
        return index

    for row in padron_rows:
        cuit = normalize_key(
            first_available(
                row,
                [
                    "CUIT",
                    "cuit",
                    "CUIT_CONTRIBUYENTE",
                ],
            )
        )

        razon_social = str(
            first_available(
                row,
                [
                    "RAZON_SOCIAL",
                    "razon_social",
                    "DENOMINACION",
                    "denominacion",
                    "NOMBRE",
                    "nombre",
                ],
                "",
            )
        ).strip()

        if cuit and razon_social:
            index[cuit] = razon_social

    return index

def build_granos_index(
    dic_granos_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """
    Construye índice COD_GRANO -> NOMBRE_GRANO desde la hoja dic_granos.
    """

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
            )
        )

        nombre_grano = str(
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
        ).strip()

        if cod_grano and nombre_grano:
            index[cod_grano] = nombre_grano

    return index

def build_localidades_index(
    dic_localidades_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """
    Construye índice COD_PROVINCIA|COD_LOCALIDAD -> NOMBRE_LOCALIDAD
    desde la hoja dic_localidades.
    """

    index: Dict[str, str] = {}

    if not dic_localidades_rows:
        return index

    for row in dic_localidades_rows:
        cod_provincia = normalize_key(
            first_available(
                row,
                [
                    "COD_PROVINCIA",
                    "codProvincia",
                    "codigoProvincia",
                ],
            )
        )

        cod_localidad = normalize_key(
            first_available(
                row,
                [
                    "COD_LOCALIDAD",
                    "codLocalidad",
                    "codigoLocalidad",
                ],
            )
        )

        nombre_localidad = str(
            first_available(
                row,
                [
                    "NOMBRE_LOCALIDAD",
                    "nombreLocalidad",
                    "descripcion",
                    "nombre",
                ],
                "",
            )
        ).strip()

        if cod_provincia and cod_localidad and nombre_localidad:
            index[f"{cod_provincia}|{cod_localidad}"] = nombre_localidad

    return index

def transform_cp_row_to_cpe_lector(
    row: Dict[str, Any],
    padron_index: Optional[Dict[str, str]] = None,
    granos_index: Optional[Dict[str, str]] = None,
    localidades_index: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Transforma un registro técnico de CP en un registro operativo de cpe_lector.
    """

    padron_index = padron_index or {}
    granos_index = granos_index or {}
    localidades_index = localidades_index or {}
    cuit_destino = normalize_key(
        first_available(
            row,
            [
                "CUIT_DESTINO",
                "cuitDestino",
                "cuit_destino",
            ],
        )
    )

    cuit_destinatario = normalize_key(
        first_available(
            row,
            [
                "CUIT_DESTINATARIO",
                "cuitDestinatario",
                "cuit_destinatario",
            ],
        )
    )
    cuit_transporte = normalize_key(
        first_available(
            row,
            [
                "CUIT_TRANSPORTISTA",
                "CUIT_TRANSPORTE",
                "cuitTransportista",
                "cuitTransporte",
            ],
        )
    )

    cuit_chofer = normalize_key(
        first_available(
            row,
            [
                "CUIT_CHOFER",
                "cuitChofer",
            ],
        )
    )

    output = {
        "NOMBRE_GRANO": get_nombre_grano(row, granos_index),
        "CAMPAÑA": get_campania(row),
        "NOMBRE_LOCALIDAD": get_nombre_localidad(row, localidades_index),
        "CTG": first_available(row, ["CTG", "NRO_CTG", "nroCTG", "ctg"]),
        "FECHA_EMISION": first_available(row, ["FECHA_EMISION", "fechaEmision", "fecha_emision"]),
        "ESTADO": first_available(row, ["ESTADO", "estado"]),
        "PESO_BRUTO_DESCARGA": first_available(row, ["PESO_BRUTO_DESCARGA", "pesoBrutoDescarga"]),
        "PESO_TARA_DESCARGA": first_available(row, ["PESO_TARA_DESCARGA", "pesoTaraDescarga"]),
        "PESO_NETO_DESCARGA": first_available(row, ["PESO_NETO_DESCARGA", "pesoNetoDescarga"]),
        "FECHA_DESCARGA": first_available(row, ["FECHA_DESCARGA", "fechaDescarga"]),
        "DESVIO": first_available(row, ["DESVIO", "desvio"]),
        "NRO_ORDEN": first_available(row, ["NRO_ORDEN", "nroOrden", "nro_orden"]),
        "FECHA_VENCIMIENTO": first_available(row, ["FECHA_VENCIMIENTO", "fechaVencimiento"]),
        "PESO_BRUTO": first_available(row, ["PESO_BRUTO", "pesoBruto"]),
        "PESO_TARA": first_available(row, ["PESO_TARA", "pesoTara"]),
        "PESO_NETO": first_available(row, ["PESO_NETO", "pesoNeto"]),
        "CUIT_DESTINO": cuit_destino,
        "RAZON_SOCIAL_DESTINO": padron_index.get(cuit_destino, ""),
        "CUIT_DESTINATARIO": cuit_destinatario,
        "RAZON_SOCIAL_DESTINATARIO": padron_index.get(cuit_destinatario, ""),
        "CUIT_TRANSPORTE": cuit_transporte,
        "NOMBRE_TRANSPORTE": padron_index.get(cuit_transporte, ""),
        "CUIT_CHOFER": cuit_chofer,
        "NOMBRE_CHOFER": padron_index.get(cuit_chofer, ""),
        "PATENTE_CHASIS": first_available(row,["PATENTE_CHASIS","patenteChasis","dominioChasis"],"",),
        "PATENTE_ACOPLADO": first_available(row,["PATENTE_ACOPLADO","patenteAcoplado","dominioAcoplado",],"",),
    }

    return {column: output.get(column, "") for column in CPE_LECTOR_COLUMNS}

def build_cpe_lector_rows(
    cp_rows: List[Dict[str, Any]],
    padron_rows: Optional[List[Dict[str, Any]]] = None,
    dic_granos_rows: Optional[List[Dict[str, Any]]] = None,
    dic_localidades_rows: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Genera todos los registros de cpe_lector desde CP.

    Usa:
    - padron_cuit para razones sociales, si existe.
    - dic_granos para COD_GRANO -> NOMBRE_GRANO.
    - dic_localidades para COD_PROV_ORIGEN + COD_LOC_ORIGEN -> NOMBRE_LOCALIDAD.
    """

    padron_index = build_padron_index(padron_rows)
    granos_index = build_granos_index(dic_granos_rows)
    localidades_index = build_localidades_index(dic_localidades_rows)

    output_rows: List[Dict[str, Any]] = []

    for row in cp_rows:
        lector_row = transform_cp_row_to_cpe_lector(
            row=row,
            padron_index=padron_index,
            granos_index=granos_index,
            localidades_index=localidades_index,
        )

        if any(str(value).strip() for value in lector_row.values()):
            output_rows.append(lector_row)

    return output_rows