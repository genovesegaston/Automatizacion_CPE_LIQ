from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from zeep import Client
from zeep.helpers import serialize_object

from config import settings
from src.wsaa import WSAAClient


PADRON_CUIT_COLUMNS = [
    "CUIT",
    "RAZON_SOCIAL",
    "TIPO_PERSONA",
    "ESTADO",
    "FUENTE",
    "FECHA_CONSULTA",
    "RAW_JSON",
]


def now_sync() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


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


def first_available(row: Dict[str, Any], keys: List[str], default: str = "") -> Any:
    for key in keys:
        if key in row and row.get(key) not in (None, ""):
            return row.get(key)

    return default


def extract_nested_dict(response: Any) -> Dict[str, Any]:
    """
    Busca el primer diccionario útil dentro de una respuesta SOAP.
    Soporta estructuras variables.
    """

    if response is None:
        return {}

    if isinstance(response, dict):
        # Si parece una persona, devolver directo.
        known_keys = {
            "idPersona",
            "tipoPersona",
            "apellido",
            "nombre",
            "razonSocial",
            "denominacion",
            "estadoClave",
            "estado",
        }

        if known_keys.intersection(set(response.keys())):
            return response

        # Buscar recursivamente.
        for value in response.values():
            nested = extract_nested_dict(value)
            if nested:
                return nested

    if isinstance(response, list):
        for item in response:
            nested = extract_nested_dict(item)
            if nested:
                return nested

    return {}


def build_razon_social(persona: Dict[str, Any]) -> str:
    """
    Normaliza razón social / denominación desde estructura de padrón.
    """

    razon_social = normalize_text(
        first_available(
            persona,
            [
                "razonSocial",
                "denominacion",
                "nombreCompleto",
                "descripcion",
            ],
            "",
        )
    )

    if razon_social:
        return razon_social

    apellido = normalize_text(
        first_available(
            persona,
            [
                "apellido",
                "apellidoRazonSocial",
            ],
            "",
        )
    )

    nombre = normalize_text(
        first_available(
            persona,
            [
                "nombre",
                "nombres",
            ],
            "",
        )
    )

    return " ".join(part for part in [apellido, nombre] if part).strip()


class PadronA13Client:
    """
    Cliente SOAP para ws_sr_padron_a13.

    Uso operativo:
    - Consultar datos públicos de contribuyente por CUIT.
    - Cachear razón social en padron_cuit.
    """

    SERVICE_NAME = "ws_sr_padron_a13"

    def __init__(self):
        wsdl = (
            settings.AFIP_PADRON_A13_WSDL_PROD
            if settings.AFIP_ENV == "prod"
            else settings.AFIP_PADRON_A13_WSDL_HOMO
        )

        self.client = Client(wsdl=wsdl)
        self.wsaa = WSAAClient()

    def get_auth_values(self) -> Dict[str, Any]:
        """
        Obtiene token/sign para ws_sr_padron_a13.
        """

        ta = self.wsaa.get_ta(self.SERVICE_NAME)

        return {
            "token": ta.token,
            "sign": ta.sign,
            "cuitRepresentada": int(settings.AFIP_CUIT),
        }   
        
    def consultar_cuit(self, cuit: str | int) -> Dict[str, Any]:
        """
        Consulta padrón A13 por CUIT.

        Método esperado:
            getPersona(token, sign, cuitRepresentada, idPersona)
        """

        auth = self.get_auth_values()
        cuit_int = int(normalize_key(cuit))

        response = self.client.service.getPersona(
            auth["token"],
            auth["sign"],
            auth["cuitRepresentada"],
            cuit_int,
        )

        return serialize_object(response)


def normalize_padron_response(cuit: str | int, response: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normaliza una respuesta de padrón a formato padron_cuit.
    """

    cuit_norm = normalize_key(cuit)

    persona = extract_nested_dict(response)

    razon_social = build_razon_social(persona)

    tipo_persona = normalize_text(
        first_available(
            persona,
            [
                "tipoPersona",
                "tipo",
            ],
            "",
        )
    )

    estado = normalize_text(
        first_available(
            persona,
            [
                "estadoClave",
                "estado",
            ],
            "",
        )
    )

    return {
        "CUIT": cuit_norm,
        "RAZON_SOCIAL": razon_social,
        "TIPO_PERSONA": tipo_persona,
        "ESTADO": estado,
        "FUENTE": "ws_sr_padron_a13",
        "FECHA_CONSULTA": now_sync(),
        "RAW_JSON": json.dumps(response, ensure_ascii=False, default=str),
    }