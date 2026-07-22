"""Cliente SOAP para ws_sr_padron_a13 (padron de contribuyentes AFIP).

Se usa para completar la razon social a partir de un CUIT, cacheando el
resultado en la hoja `padron_cuit` para no volver a consultar el mismo CUIT.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from zeep import Client
from zeep.helpers import serialize_object

from afip_arca_sync.afip.wsaa import WSAAClient
from afip_arca_sync.common.text_utils import first_available, normalize_key, normalize_text, now_sync, to_raw_json

logger = logging.getLogger(__name__)

PADRON_CUIT_COLUMNS = [
    "CUIT",
    "RAZON_SOCIAL",
    "TIPO_PERSONA",
    "ESTADO",
    "FUENTE",
    "FECHA_CONSULTA",
    "RAW_JSON",
]


def extract_nested_dict(response: Any) -> Dict[str, Any]:
    """Busca el primer diccionario "de persona" dentro de una respuesta SOAP variable."""

    if response is None:
        return {}

    if isinstance(response, dict):
        known_keys = {
            "idPersona", "tipoPersona", "apellido", "nombre",
            "razonSocial", "denominacion", "estadoClave", "estado",
        }
        if known_keys.intersection(response.keys()):
            return response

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
    razon_social = normalize_text(
        first_available(persona, ["razonSocial", "denominacion", "nombreCompleto", "descripcion"], "")
    )
    if razon_social:
        return razon_social

    apellido = normalize_text(first_available(persona, ["apellido", "apellidoRazonSocial"], ""))
    nombre = normalize_text(first_available(persona, ["nombre", "nombres"], ""))
    return " ".join(part for part in (apellido, nombre) if part).strip()


class PadronA13Client:
    """Cliente SOAP para ws_sr_padron_a13: consulta datos publicos por CUIT."""

    SERVICE_NAME = "ws_sr_padron_a13"

    def __init__(self, wsdl_url: str, wsaa_client: WSAAClient, cuit_representada: str | int):
        self.client = Client(wsdl=wsdl_url)
        self.wsaa_client = wsaa_client
        self.cuit_representada = str(cuit_representada)

    def get_auth_values(self) -> Dict[str, Any]:
        ta = self.wsaa_client.get_ta(self.SERVICE_NAME)
        return {"token": ta.token, "sign": ta.sign, "cuitRepresentada": int(self.cuit_representada)}

    def consultar_cuit(self, cuit: str | int) -> Dict[str, Any]:
        """Consulta padron A13 por CUIT: getPersona(token, sign, cuitRepresentada, idPersona)."""

        auth = self.get_auth_values()
        cuit_int = int(normalize_key(cuit))

        response = self.client.service.getPersona(
            auth["token"], auth["sign"], auth["cuitRepresentada"], cuit_int
        )
        return serialize_object(response)


def build_padron_client(profile, wsaa_client: Optional[WSAAClient] = None) -> PadronA13Client:
    from afip_arca_sync.afip.wsn_client import build_wsaa_client

    return PadronA13Client(
        wsdl_url=profile.wsdl_padron_a13(),
        wsaa_client=wsaa_client or build_wsaa_client(profile),
        cuit_representada=profile.afip_cuit,
    )


def normalize_padron_response(cuit: str | int, response: Dict[str, Any]) -> Dict[str, Any]:
    """Normaliza una respuesta de padron A13 al esquema de la hoja `padron_cuit`."""

    persona = extract_nested_dict(response)

    return {
        "CUIT": normalize_key(cuit),
        "RAZON_SOCIAL": build_razon_social(persona),
        "TIPO_PERSONA": normalize_text(first_available(persona, ["tipoPersona", "tipo"], "")),
        "ESTADO": normalize_text(first_available(persona, ["estadoClave", "estado"], "")),
        "FUENTE": "ws_sr_padron_a13",
        "FECHA_CONSULTA": now_sync(),
        "RAW_JSON": to_raw_json(response),
    }
