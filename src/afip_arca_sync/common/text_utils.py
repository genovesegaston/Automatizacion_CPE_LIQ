"""Utilidades de normalizacion de texto/estructuras compartidas.

Estas funciones estaban duplicadas (con pequenas variantes) en
cpe_lector.py, cpe_diccionarios.py, lpg_lector.py, normalizers.py y
padron_cuit.py. Se consolidan aqui en una unica version.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List


def normalize_key(value: Any) -> str:
    """Convierte un valor a string limpio, apto para usar como clave.

    Quita el ".0" que suelen dejar los numeros que llegan como float
    (ej. CUIT/CTG/COE que Google Sheets o SOAP entregan como 30708762233.0).
    """

    if value is None:
        return ""

    text = str(value).strip()

    if text.endswith(".0"):
        text = text[:-2]

    return text


def normalize_text(value: Any) -> str:
    """Convierte un valor a string limpio (sin la logica de ".0")."""

    if value is None:
        return ""

    return str(value).strip()


def normalize_comparable(value: Any) -> str:
    """Texto apto para comparar nombres/estados escritos de distinta forma.

    Sin tildes, en mayusculas y con espacios/puntuacion colapsados a un solo
    espacio: "Maíz" -> "MAIZ", "Colza 00 / Canola" -> "COLZA 00 CANOLA".
    """

    text = unicodedata.normalize("NFKD", normalize_text(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[\W_]+", " ", text.upper()).strip()


def normalize_number(value: Any) -> str:
    """Normaliza un numero a string limpio para volcarlo en Google Sheets."""

    if value is None:
        return ""

    text = str(value).strip()

    if text.lower() == "none":
        return ""

    return text


def normalize_date(value: Any) -> str:
    """Normaliza una fecha a string legible (sin reformatear, solo limpieza)."""

    if value is None:
        return ""

    text = str(value).strip()

    if not text or text.lower() == "none":
        return ""

    return text


def first_available(row: Dict[str, Any], keys: List[str], default: Any = "") -> Any:
    """Devuelve el primer valor no vacio de `row` entre las `keys` dadas."""

    for key in keys:
        if key in row and row.get(key) not in (None, ""):
            return row.get(key)

    return default


def deep_find_first(data: Any, target_keys: List[str], _depth: int = 0, _max_depth: int = 25) -> Any:
    """Busca recursivamente la primera coincidencia de alguna de `target_keys`.

    Estructuras SOAP de AFIP (LPG en particular) varian su forma segun el
    tipo de operacion/ajuste, por lo que a veces el unico modo confiable de
    encontrar un campo es recorrer el arbol completo. `_max_depth` evita
    recursion infinita ante estructuras ciclicas o malformadas.
    """

    if _depth > _max_depth:
        return None

    if isinstance(data, dict):
        for key in target_keys:
            if key in data and data.get(key) not in (None, ""):
                return data.get(key)

        for value in data.values():
            found = deep_find_first(value, target_keys, _depth + 1, _max_depth)
            if found not in (None, ""):
                return found

    elif isinstance(data, (list, tuple)):
        for item in data:
            found = deep_find_first(item, target_keys, _depth + 1, _max_depth)
            if found not in (None, ""):
                return found

    return None


def now_sync() -> str:
    """Timestamp local para columnas FECHA_SYNC / FECHA_CONSULTA."""

    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def to_raw_json(data: Any) -> str:
    """Serializa `data` a JSON compacto para columnas de auditoria (RAW_JSON)."""

    return json.dumps(data, ensure_ascii=False, default=str)


def remove_heavy_fields(data: Any, heavy_keys: List[str] | None = None) -> Any:
    """Reemplaza campos pesados (ej. PDF embebido en base64) antes de auditar.

    Recorre dicts/listas y sustituye el valor de cualquier clave en
    `heavy_keys` (case-insensitive) por el marcador "[PDF_OMITIDO]", para
    evitar que RAW_JSON crezca desmedidamente en Google Sheets.
    """

    heavy_keys = heavy_keys or ["pdf", "archivoPdf", "documentoPdf"]
    heavy_keys_lower = {key.lower() for key in heavy_keys}

    if isinstance(data, dict):
        cleaned = {}
        for key, value in data.items():
            if isinstance(key, str) and key.lower() in heavy_keys_lower:
                cleaned[key] = "[PDF_OMITIDO]"
            else:
                cleaned[key] = remove_heavy_fields(value, heavy_keys)
        return cleaned

    if isinstance(data, list):
        return [remove_heavy_fields(item, heavy_keys) for item in data]

    return data
