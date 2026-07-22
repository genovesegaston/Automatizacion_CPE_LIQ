"""Normaliza respuestas SOAP de catalogos WSCPE (granos, provincias, localidades)
a los esquemas de las hojas `dic_granos` / `dic_localidades`.

Este modulo no consulta AFIP ni escribe en Google Sheets: solo transforma datos.
"""

from __future__ import annotations

from typing import Any, Dict, List

from afip_arca_sync.common.text_utils import (
    first_available,
    normalize_key,
    normalize_text,
    now_sync,
)


DIC_GRANOS_COLUMNS = [
    "COD_GRANO",
    "NOMBRE_GRANO",
    "FECHA_SYNC",
]


DIC_LOCALIDADES_COLUMNS = [
    "COD_PROVINCIA",
    "NOMBRE_PROVINCIA",
    "COD_LOCALIDAD",
    "NOMBRE_LOCALIDAD",
    "FECHA_SYNC",
]


def extract_list_from_response(response: Any) -> List[Dict[str, Any]]:
    """
    Extrae una lista de diccionarios desde respuestas SOAP con estructuras variables.

    Soporta respuestas del tipo:
    - {"array": [...]}
    - {"return": [...]}
    - {"respuesta": {"array": [...]}}
    - {"provincias": [...]}
    - {"localidades": [...]}
    - {"tiposGrano": [...]}
    """

    if response is None:
        return []

    if isinstance(response, list):
        return [item for item in response if isinstance(item, dict)]

    if not isinstance(response, dict):
        return []

    direct_list_keys = [
        "array",
        "return",
        "provincias",
        "provincia",
        "localidades",
        "localidad",
        "tiposGrano",
        "tipoGrano",
        "granos",
        "grano",
        "datos",
        "items",
        "item",
    ]

    for key in direct_list_keys:
        value = response.get(key)

        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

        if isinstance(value, dict):
            return [value]

    for value in response.values():
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

        if isinstance(value, dict):
            nested = extract_list_from_response(value)

            if nested:
                return nested

    return []


def normalize_granos_response(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Normaliza respuesta de consultarTiposGrano a dic_granos.
    """

    rows = extract_list_from_response(response)
    fecha_sync = now_sync()

    output: List[Dict[str, Any]] = []

    for row in rows:
        cod_grano = normalize_key(
            first_available(
                row,
                [
                    "codGrano",
                    "codigoGrano",
                    "codigo",
                    "codTipoGrano",
                    "id",
                    "COD_GRANO",
                ],
            )
        )

        nombre_grano = normalize_text(
            first_available(
                row,
                [
                    "descripcion",
                    "descripcionGrano",
                    "nombre",
                    "nombreGrano",
                    "detalle",
                    "NOMBRE_GRANO",
                ],
            )
        )

        if not cod_grano:
            continue

        output.append(
            {
                "COD_GRANO": cod_grano,
                "NOMBRE_GRANO": nombre_grano,
                "FECHA_SYNC": fecha_sync,
            }
        )

    return output


def normalize_provincias_response(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Normaliza respuesta de consultarProvincias.
    Devuelve filas con COD_PROVINCIA y NOMBRE_PROVINCIA.
    """

    rows = extract_list_from_response(response)

    output: List[Dict[str, Any]] = []

    for row in rows:
        cod_provincia = normalize_key(
            first_available(
                row,
                [
                    "codProvincia",
                    "codigoProvincia",
                    "codigo",
                    "id",
                    "COD_PROVINCIA",
                ],
            )
        )

        nombre_provincia = normalize_text(
            first_available(
                row,
                [
                    "descripcion",
                    "nombreProvincia",
                    "nombre",
                    "detalle",
                    "NOMBRE_PROVINCIA",
                ],
            )
        )

        if not cod_provincia:
            continue

        output.append(
            {
                "COD_PROVINCIA": cod_provincia,
                "NOMBRE_PROVINCIA": nombre_provincia,
            }
        )

    return output


def normalize_localidades_response(
    response: Dict[str, Any],
    cod_provincia: str,
    nombre_provincia: str = "",
) -> List[Dict[str, Any]]:
    """
    Normaliza respuesta de consultarLocalidadesPorProvincia a dic_localidades.
    """

    rows = extract_list_from_response(response)
    fecha_sync = now_sync()

    output: List[Dict[str, Any]] = []

    for row in rows:
        cod_localidad = normalize_key(
            first_available(
                row,
                [
                    "codLocalidad",
                    "codigoLocalidad",
                    "codigo",
                    "id",
                    "COD_LOCALIDAD",
                ],
            )
        )

        nombre_localidad = normalize_text(
            first_available(
                row,
                [
                    "descripcion",
                    "nombreLocalidad",
                    "nombre",
                    "detalle",
                    "NOMBRE_LOCALIDAD",
                ],
            )
        )

        if not cod_localidad:
            continue

        output.append(
            {
                "COD_PROVINCIA": normalize_key(cod_provincia),
                "NOMBRE_PROVINCIA": normalize_text(nombre_provincia),
                "COD_LOCALIDAD": cod_localidad,
                "NOMBRE_LOCALIDAD": nombre_localidad,
                "FECHA_SYNC": fecha_sync,
            }
        )

    return output
