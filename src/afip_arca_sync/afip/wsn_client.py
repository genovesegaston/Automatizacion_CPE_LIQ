"""Clientes SOAP para los Web Services de Negocio AFIP/ARCA.

Servicios cubiertos:
- WSCPE: Carta de Porte Electronica.
- WSLPG: Liquidacion y Certificacion de Granos (LPG, LSG y certificados cg*).

Estos clientes solo consultan informacion: no emiten, anulan, confirman ni
modifican estados de ningun documento.

Nota sobre limpieza: la version original (`src/afip_wsn.py`) tenia
`WslpgClient.consultar_ajuste_lpg_por_coe()` definida dos veces (la segunda
pisaba a la primera) y una funcion+bloque de CLI `run_ajuste_lpg_por_coe()`
duplicados letra por letra. Aqui queda una unica version de cada uno.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Optional

import requests
from lxml import etree
from zeep import Client
from zeep.exceptions import Fault
from zeep.helpers import serialize_object
from zeep.plugins import HistoryPlugin
from zeep.settings import Settings
from zeep.transports import Transport

from afip_arca_sync.afip.wsaa import WSAAClient

logger = logging.getLogger(__name__)


class AfipWsnError(Exception):
    """Error especifico para fallas en Web Services de Negocio AFIP/ARCA."""


def zeep_to_dict(value: Any) -> Dict[str, Any]:
    """Convierte una respuesta Zeep a un dict plano de Python (sin tipos Zeep)."""

    serialized = serialize_object(value)
    return json.loads(json.dumps(serialized, default=str))


def mask_sensitive_xml(xml_text: str) -> str:
    """Enmascara token/sign en un XML SOAP antes de loguearlo."""

    if not xml_text:
        return xml_text

    masked = xml_text
    for tag in ("token", "sign"):
        pattern = rf"<({tag})>(.*?)</\1>"
        masked = re.sub(pattern, r"<\1>***MASKED***</\1>", masked, flags=re.IGNORECASE | re.DOTALL)

    return masked


class BaseAfipSoapClient:
    """Cliente SOAP base: maneja transporte, timeout, dummy() y autenticacion."""

    service_name: str = ""

    def __init__(self, wsdl_url: str, wsaa_client: WSAAClient, cuit: str | int, timeout: int = 60):
        if not self.service_name:
            raise ValueError("service_name no definido en la clase hija.")

        self.wsdl_url = wsdl_url
        self.wsaa_client = wsaa_client
        self.cuit = str(cuit)

        self.history = HistoryPlugin()
        session = requests.Session()
        transport = Transport(session=session, timeout=timeout, operation_timeout=timeout)
        zeep_settings = Settings(strict=False, xml_huge_tree=True)

        logger.info("Inicializando cliente SOAP. Servicio=%s | WSDL=%s", self.service_name, self.wsdl_url)

        self.client = Client(wsdl=self.wsdl_url, transport=transport, settings=zeep_settings, plugins=[self.history])

    def get_auth(self) -> Dict[str, Any]:
        """Arma el bloque auth (token/sign/cuit) segun el servicio.

        WSLPG usa el campo `cuit`; WSCPE usa `cuitRepresentada`.
        """

        if not self.cuit:
            raise AfipWsnError("El CUIT representado no esta configurado en el perfil activo.")

        ta = self.wsaa_client.get_ta(service=self.service_name)
        auth: Dict[str, Any] = {"token": ta.token, "sign": ta.sign}

        if self.service_name == "wscpe":
            auth["cuitRepresentada"] = int(self.cuit)
        elif self.service_name == "wslpg":
            auth["cuit"] = int(self.cuit)
        else:
            raise AfipWsnError(f"No esta definido el formato de auth para el servicio {self.service_name}")

        return auth

    def dummy(self) -> Dict[str, Any]:
        """Ejecuta el metodo dummy (verifica infraestructura tecnica de AFIP)."""

        logger.info("Ejecutando dummy. Servicio=%s", self.service_name)
        try:
            response = zeep_to_dict(self.client.service.dummy())
            logger.info("Dummy OK. Servicio=%s | Respuesta=%s", self.service_name, response)
            return response
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error ejecutando dummy en servicio {self.service_name}: {exc}") from exc

    def call_authenticated_operation(self, operation_name: str, auth: Dict[str, Any]) -> Dict[str, Any]:
        """Ejecuta una operacion SOAP autenticada, tolerando dos formas de wrapper."""

        logger.info("Ejecutando operacion autenticada. Servicio=%s | Metodo=%s", self.service_name, operation_name)
        operation = getattr(self.client.service, operation_name)

        try:
            return zeep_to_dict(operation(auth=auth))
        except TypeError as first_exc:
            try:
                return zeep_to_dict(operation({"auth": auth}))
            except Exception as second_exc:
                self._log_last_soap_messages()
                raise AfipWsnError(
                    f"No se pudo ejecutar {operation_name} en {self.service_name}. "
                    f"Primer error: {first_exc}. Segundo error: {second_exc}"
                ) from second_exc
        except Fault as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"AFIP/ARCA devolvio un SOAP Fault en {self.service_name}.{operation_name}: {exc}"
            ) from exc
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error ejecutando {operation_name} en {self.service_name}: {exc}") from exc

    def _log_last_soap_messages(self) -> None:
        try:
            if self.history.last_sent:
                xml_text = etree.tostring(self.history.last_sent.get("envelope"), pretty_print=True, encoding="unicode")
                logger.error("Ultimo request SOAP enviado: %s", mask_sensitive_xml(xml_text))

            if self.history.last_received:
                xml_text = etree.tostring(self.history.last_received.get("envelope"), pretty_print=True, encoding="unicode")
                logger.error("Ultimo response SOAP recibido: %s", mask_sensitive_xml(xml_text))
        except Exception as exc:  # noqa: BLE001 - el historial SOAP es solo diagnostico
            logger.warning("No se pudo registrar historial SOAP: %s", exc)


class WscpeClient(BaseAfipSoapClient):
    """Cliente para Carta de Porte Electronica (WSCPE)."""

    service_name = "wscpe"

    def consultar_provincias(self) -> Dict[str, Any]:
        return self.call_authenticated_operation("consultarProvincias", self.get_auth())

    def consultar_codigos_grano(self) -> Dict[str, Any]:
        return self.call_authenticated_operation("consultarTiposGrano", self.get_auth())

    def consultar_localidades_por_provincia(self, cod_provincia: int) -> Dict[str, Any]:
        auth = self.get_auth()
        solicitud = {"codProvincia": cod_provincia}
        logger.info("Consultando localidades por provincia. COD_PROVINCIA=%s", cod_provincia)
        response = self.client.service.consultarLocalidadesPorProvincia(auth, solicitud)
        return serialize_object(response)

    def consultar_cpe_automotor(
        self, tipo_cpe: int, sucursal: int, nro_orden: int, nro_ctg: Optional[int] = None
    ) -> Dict[str, Any]:
        """Consulta una CPE Automotor. `nro_ctg` es opcional; se omite si no viene informado."""

        auth = self.get_auth()
        solicitud: Dict[str, Any] = {
            "cuitSolicitante": int(self.cuit),
            "cartaPorte": {"tipoCPE": int(tipo_cpe), "sucursal": int(sucursal), "nroOrden": int(nro_orden)},
        }
        if nro_ctg not in (None, "", 0, "0"):
            solicitud["nroCTG"] = int(nro_ctg)

        logger.info(
            "Consultando CPE Automotor. tipoCPE=%s | sucursal=%s | nroOrden=%s | CTG=%s",
            tipo_cpe, sucursal, nro_orden, nro_ctg if nro_ctg not in (None, "", 0, "0") else "OMITIDO",
        )

        try:
            response = self.client.service.consultarCPEAutomotor(auth=auth, solicitud=solicitud)
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando CPE Automotor tipoCPE={tipo_cpe}, sucursal={sucursal}, "
                f"nroOrden={nro_orden}, CTG={nro_ctg}: {exc}"
            ) from exc

    def consultar_cpe_por_destino(
        self, planta: int, fecha_desde: str, fecha_hasta: str, tipo_carta_porte: int = 74
    ) -> Dict[str, Any]:
        auth = self.get_auth()
        solicitud = {
            "planta": int(planta),
            "fechaPartidaDesde": fecha_desde,
            "fechaPartidaHasta": fecha_hasta,
            "tipoCartaPorte": int(tipo_carta_porte),
        }
        try:
            response = self.client.service.consultarCPEPorDestino(auth=auth, solicitud=solicitud)
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando CPE por destino planta={planta}, desde={fecha_desde}, "
                f"hasta={fecha_hasta}, tipoCartaPorte={tipo_carta_porte}: {exc}"
            ) from exc

    def consultar_cpe_pendientes_resolucion(self, perfil: str, planta: int) -> Dict[str, Any]:
        auth = self.get_auth()
        perfil = str(perfil).strip().upper()
        if perfil not in ("S", "D"):
            raise ValueError("Perfil invalido. Valores permitidos: S=Solicitante, D=Destino.")

        solicitud = {"perfil": perfil, "planta": int(planta)}
        try:
            response = self.client.service.consultarCPEPPendientesDeResolucion(auth=auth, solicitud=solicitud)
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando CPE pendientes de resolucion perfil={perfil}, planta={planta}: {exc}"
            ) from exc

    def consultar_ultimo_nro_orden_cpe(self, tipo_cpe: int, sucursal: int) -> Dict[str, Any]:
        auth = self.get_auth()
        solicitud = {"tipoCPE": int(tipo_cpe), "sucursal": int(sucursal)}
        try:
            response = self.client.service.consultarUltNroOrden(auth=auth, solicitud=solicitud)
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando ultimo nroOrden CPE tipoCPE={tipo_cpe}, sucursal={sucursal}: {exc}"
            ) from exc


class WslpgClient(BaseAfipSoapClient):
    """Cliente para Liquidacion y Certificacion de Granos (WSLPG): LPG, LSG y certificados."""

    service_name = "wslpg"

    def consultar_provincias(self) -> Dict[str, Any]:
        return self.call_authenticated_operation("provinciasConsultar", self.get_auth())

    def consultar_lpg_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        auth = self.get_auth()
        try:
            response = self.client.service.liquidacionXCoeConsultar(auth=auth, coe=int(coe), pdf=pdf)
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando LPG por COE {coe}: {exc}") from exc

    def consultar_ajuste_lpg_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        """Se usa cuando `consultar_lpg_por_coe` devuelve el error 1861 (es un ajuste)."""

        auth = self.get_auth()
        try:
            response = self.client.service.ajusteXCoeConsultar(auth=auth, coe=int(coe), pdf=pdf)
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando ajuste LPG por COE {coe}: {exc}") from exc

    def consultar_lsg_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        auth = self.get_auth()
        try:
            response = self.client.service.lsgConsultarXCoe(auth=auth, coe=int(coe), pdf=pdf)
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando LSG por COE {coe}: {exc}") from exc

    def consultar_ultimo_nro_orden_lpg(self, pto_emision: int) -> Dict[str, Any]:
        auth = self.get_auth()
        try:
            response = self.client.service.liquidacionUltimoNroOrdenConsultar(auth=auth, ptoEmision=int(pto_emision))
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando ultimo nroOrden LPG para ptoEmision {pto_emision}: {exc}") from exc

    def consultar_lpg_por_nro_orden(self, pto_emision: int, nro_orden: int) -> Dict[str, Any]:
        auth = self.get_auth()
        try:
            response = self.client.service.liquidacionXNroOrdenConsultar(
                auth=auth, ptoEmision=int(pto_emision), nroOrden=int(nro_orden)
            )
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando LPG ptoEmision={pto_emision}, nroOrden={nro_orden}: {exc}") from exc

    def consultar_ultimo_nro_orden_lsg(self, pto_emision: int) -> Dict[str, Any]:
        auth = self.get_auth()
        try:
            response = self.client.service.lsgConsultarUltimoNroOrden(auth=auth, ptoEmision=int(pto_emision))
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando ultimo nroOrden LSG para ptoEmision {pto_emision}: {exc}") from exc

    def consultar_lsg_por_nro_orden(self, pto_emision: int, nro_orden: int) -> Dict[str, Any]:
        auth = self.get_auth()
        try:
            response = self.client.service.lsgConsultarXNroOrden(
                auth=auth, ptoEmision=int(pto_emision), nroOrden=int(nro_orden)
            )
            return zeep_to_dict(response)
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando LSG ptoEmision={pto_emision}, nroOrden={nro_orden}: {exc}") from exc

    # -- Certificacion primaria de granos (solo metodos de consulta cg*) -----
    # No se exponen cgAutorizar, cgInformarCalidad, cgSolicitarAnulacion ni
    # cgConfirmarAnulacion: modifican datos en AFIP/ARCA.

    def consultar_cert_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        """cgConsultarXCoe: detalle completo de un certificado (deposito, retiro,
        transferencia o preexistente). Devuelve el contenido de `oReturn`."""

        auth = self.get_auth()
        try:
            response = self.client.service.cgConsultarXCoe(auth=auth, coe=int(coe), pdf=pdf)
            return unwrap_return(zeep_to_dict(response), "oReturn")
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(f"Error consultando certificado por COE {coe}: {exc}") from exc

    def buscar_cert_con_saldo_disponible(
        self,
        cod_grano: int,
        campania: int,
        cuit_depositante: str | int | None = None,
        fecha_emision_desde: Optional[str] = None,
        fecha_emision_hasta: Optional[str] = None,
    ) -> Dict[str, Any]:
        """cgBuscarCertConSaldoDisponible: certificados del depositante con saldo.

        `codGrano` y `campania` son obligatorios en el WSDL. Si no se informa
        `cuit_depositante` se usa el CUIT representado del perfil. Las fechas
        van en formato ISO (YYYY-MM-DD).
        """

        auth = self.get_auth()
        params: Dict[str, Any] = {
            "auth": auth,
            "cuitDepositante": int(cuit_depositante or self.cuit),
            "codGrano": int(cod_grano),
            "campania": int(campania),
        }
        if fecha_emision_desde:
            params["fechaEmisionDes"] = fecha_emision_desde
        if fecha_emision_hasta:
            params["fechaEmisionHas"] = fecha_emision_hasta

        try:
            response = self.client.service.cgBuscarCertConSaldoDisponible(**params)
            return unwrap_return(zeep_to_dict(response), "oReturn")
        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error buscando certificados con saldo. codGrano={cod_grano}, campania={campania}: {exc}"
            ) from exc

    def consultar_tipos_grano(self) -> Dict[str, Any]:
        return self.call_authenticated_operation("tipoGranoConsultar", self.get_auth())

    def consultar_campanias(self) -> Dict[str, Any]:
        return self.call_authenticated_operation("campaniasConsultar", self.get_auth())

    def consultar_tipos_certificado_deposito(self) -> Dict[str, Any]:
        return self.call_authenticated_operation("tipoCertificadoDepositoConsultar", self.get_auth())

    def consultar_grados_referencia(self) -> Dict[str, Any]:
        return self.call_authenticated_operation("codigoGradoReferenciaConsultar", self.get_auth())


def unwrap_return(response: Any, key: str) -> Dict[str, Any]:
    """Devuelve `response[key]` si Zeep no desenvolvio el wrapper (ej. `oReturn`)."""

    if isinstance(response, dict) and isinstance(response.get(key), dict):
        return response[key]
    return response if isinstance(response, dict) else {}


def build_wsaa_client(profile) -> WSAAClient:
    return WSAAClient(
        cert_path=profile.afip_cert_path,
        key_path=profile.afip_key_path,
        cache_dir=profile.cache_dir,
        environment=profile.afip_environment,
        key_passphrase=profile.afip_key_passphrase,
        wsdl_url=profile.wsdl_wsaa(),
    )


def build_wscpe_client(profile, wsaa_client: Optional[WSAAClient] = None) -> WscpeClient:
    return WscpeClient(
        wsdl_url=profile.wsdl_wscpe(),
        wsaa_client=wsaa_client or build_wsaa_client(profile),
        cuit=profile.afip_cuit,
        timeout=profile.request_timeout_seconds,
    )


def build_wslpg_client(profile, wsaa_client: Optional[WSAAClient] = None) -> WslpgClient:
    return WslpgClient(
        wsdl_url=profile.wsdl_wslpg(),
        wsaa_client=wsaa_client or build_wsaa_client(profile),
        cuit=profile.afip_cuit,
        timeout=profile.request_timeout_seconds,
    )
