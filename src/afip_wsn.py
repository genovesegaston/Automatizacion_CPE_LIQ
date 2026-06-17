"""
Clientes para Web Services de Negocio AFIP/ARCA.

Servicios cubiertos en esta etapa:
- WSCPE: Carta de Porte Electronica.
- WSLPG: Liquidacion y Certificacion de Granos.

Funciones actuales:
- dummy: prueba tecnica sin autenticacion de negocio.
- consultar provincias: prueba autenticada segura con token/sign/cuit.

Importante:
- Este modulo NO emite documentos.
- Este modulo NO anula documentos.
- Este modulo NO confirma documentos.
- Este modulo NO modifica estados.
"""

import argparse
import json
import re
from typing import Any, Dict, List, Optional

import requests
from lxml import etree
from zeep import Client
from zeep.exceptions import Fault
from zeep.helpers import serialize_object
from zeep.plugins import HistoryPlugin
from zeep.settings import Settings
from zeep.transports import Transport

from config import settings
from src.logger import setup_logger
from src.wsaa import WSAAClient

logger = setup_logger()

class AfipWsnError(Exception):
    """
    Error especifico para fallas en Web Services de Negocio AFIP/ARCA.
    """

def zeep_to_dict(value: Any) -> Dict[str, Any]:
    """
    Convierte una respuesta Zeep a un diccionario normal de Python.

    Zeep puede devolver objetos complejos propios.
    Para loguear, inspeccionar y testear conviene normalizarlos.
    """

    serialized = serialize_object(value)

    # Convertimos a JSON y volvemos a dict para eliminar tipos especiales.
    return json.loads(json.dumps(serialized, default=str))

def mask_sensitive_xml(xml_text: str) -> str:
    """
    Enmascara informacion sensible dentro de XML SOAP antes de loguear.

    No debemos dejar token/sign en logs locales porque son credenciales temporales.
    """

    if not xml_text:
        return xml_text

    sensitive_tags = [
        "token",
        "sign",
    ]

    masked = xml_text

    for tag in sensitive_tags:
        pattern = rf"<({tag})>(.*?)</\1>"
        replacement = rf"<\1>***MASKED***</\1>"
        masked = re.sub(
            pattern,
            replacement,
            masked,
            flags=re.IGNORECASE | re.DOTALL,
        )

    return masked

class BaseAfipSoapClient:
    """
    Cliente SOAP base para Web Services de Negocio.

    Responsabilidades:
    - Crear cliente Zeep.
    - Configurar timeout.
    - Ejecutar dummy.
    - Preparar auth para metodos que requieran token/sign/cuit.
    - Listar operaciones disponibles del WSDL.
    """

    service_name: str = ""
    wsdl_url: str = ""

    def __init__(self):
        """
        Inicializa cliente SOAP.

        No llama todavia a ningun metodo remoto.
        """

        if not self.service_name:
            raise ValueError("service_name no definido en la clase hija.")

        if not self.wsdl_url:
            raise ValueError("wsdl_url no definido en la clase hija.")

        self.history = HistoryPlugin()

        session = requests.Session()

        transport = Transport(
            session=session,
            timeout=settings.AFIP_REQUEST_TIMEOUT_SECONDS,
            operation_timeout=settings.AFIP_REQUEST_TIMEOUT_SECONDS,
        )

        zeep_settings = Settings(
            strict=False,
            xml_huge_tree=True,
        )

        logger.info(
            "Inicializando cliente SOAP. Servicio=%s | WSDL=%s",
            self.service_name,
            self.wsdl_url,
        )

        self.client = Client(
            wsdl=self.wsdl_url,
            transport=transport,
            settings=zeep_settings,
            plugins=[self.history],
        )

    def get_auth(self) -> Dict[str, Any]:
        """
        Devuelve el bloque auth para metodos que requieren autenticacion.

        Importante:
        No todos los Web Services de AFIP/ARCA usan exactamente el mismo nombre
        para el campo CUIT dentro del bloque auth.

        - WSLPG usa: cuit
        - WSCPE usa: cuitRepresentada

        Por eso se arma el auth segun el servicio.
        """

        if not settings.AFIP_CUIT:
            raise AfipWsnError(
                "AFIP_CUIT no esta configurado en .env. "
                "Debe cargarse sin puntos ni guiones."
            )

        wsaa = WSAAClient()
        ta = wsaa.get_ta(service=self.service_name)

        auth = {
            "token": ta.token,
            "sign": ta.sign,
        }

        if self.service_name == "wscpe":
            auth["cuitRepresentada"] = int(settings.AFIP_CUIT)

        elif self.service_name == "wslpg":
            auth["cuit"] = int(settings.AFIP_CUIT)

        else:
            raise AfipWsnError(
                f"No esta definido el formato de auth para el servicio {self.service_name}"
            )

        return auth
    def dummy(self) -> Dict[str, Any]:
        """
        Ejecuta el metodo dummy del servicio.

        dummy verifica infraestructura tecnica:
        - servidor de aplicacion,
        - servidor de autenticacion,
        - servidor de base de datos.
        """

        logger.info("Ejecutando dummy. Servicio=%s", self.service_name)

        try:
            response = self.client.service.dummy()
            response_dict = zeep_to_dict(response)

            logger.info(
                "Dummy OK. Servicio=%s | Respuesta=%s",
                self.service_name,
                response_dict,
            )

            return response_dict

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error ejecutando dummy en servicio {self.service_name}: {exc}"
            ) from exc

    def list_operations(self) -> List[Dict[str, str]]:
        """
        Lista operaciones disponibles en el WSDL.

        Esto es util para confirmar nombres reales de metodos expuestos por AFIP/ARCA.
        """

        operations = []

        try:
            binding_operations = self.client.service._binding._operations

            for name, operation in binding_operations.items():
                try:
                    signature = operation.input.signature()
                except Exception:
                    signature = ""

                operations.append(
                    {
                        "name": name,
                        "signature": signature,
                    }
                )

            return operations

        except Exception as exc:
            raise AfipWsnError(
                f"No se pudieron listar operaciones del servicio {self.service_name}: {exc}"
            ) from exc

    def inspect_type(self, type_name: str) -> str:
        """
        Inspecciona un tipo complejo del WSDL.

        Ejemplo:
            ConsultarAutomotorSolicitud
            ConsultarAutomotorDGSolicitud
            LpgAuthType

        Devuelve la firma esperada por Zeep.
        """

        try:
            # Primero intentamos con namespace ns0, que es el habitual en estos WSDL.
            soap_type = self.client.get_type(f"ns0:{type_name}")
            return soap_type.signature()

        except Exception as first_exc:
            try:
                # Si falla, intentamos buscar manualmente en todos los namespaces.
                for prefix, namespace in self.client.namespaces:
                    try:
                        soap_type = self.client.get_type(f"{prefix}:{type_name}")
                        return soap_type.signature()
                    except Exception:
                        continue

                raise first_exc

            except Exception as second_exc:
                raise AfipWsnError(
                    f"No se pudo inspeccionar el tipo {type_name} "
                    f"en el servicio {self.service_name}: {second_exc}"
                ) from second_exc
                
    def call_authenticated_operation(
        self,
        operation_name: str,
        auth: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Ejecuta una operacion SOAP autenticada.

        Intentamos primero con auth nombrado:
            operacion(auth=auth)

        Si el WSDL/Zeep espera otra forma de wrapper, intentamos:
            operacion({"auth": auth})

        Esto mejora compatibilidad entre WSDLs document/literal wrapped.
        """

        logger.info(
            "Ejecutando operacion autenticada. Servicio=%s | Metodo=%s",
            self.service_name,
            operation_name,
        )

        operation = getattr(self.client.service, operation_name)

        try:
            response = operation(auth=auth)
            return zeep_to_dict(response)

        except TypeError as first_exc:
            logger.warning(
                "Primer intento con auth nombrado fallo para %s.%s: %s",
                self.service_name,
                operation_name,
                first_exc,
            )

            try:
                response = operation({"auth": auth})
                return zeep_to_dict(response)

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
            raise AfipWsnError(
                f"Error ejecutando {operation_name} en {self.service_name}: {exc}"
            ) from exc

    def _log_last_soap_messages(self):
        """
        Registra ultimo request/response SOAP si Zeep lo tiene disponible.

        Seguridad:
        - Se enmascaran token/sign antes de escribir logs.
        """

        try:
            if self.history.last_sent:
                envelope = self.history.last_sent.get("envelope")
                xml_text = etree.tostring(
                    envelope,
                    pretty_print=True,
                    encoding="unicode",
                )

                logger.error(
                    "Ultimo request SOAP enviado: %s",
                    mask_sensitive_xml(xml_text),
                )

            if self.history.last_received:
                envelope = self.history.last_received.get("envelope")
                xml_text = etree.tostring(
                    envelope,
                    pretty_print=True,
                    encoding="unicode",
                )

                logger.error(
                    "Ultimo response SOAP recibido: %s",
                    mask_sensitive_xml(xml_text),
                )

        except Exception as exc:
            logger.warning("No se pudo registrar historial SOAP: %s", exc)

class WscpeClient(BaseAfipSoapClient):
    """
    Cliente para Carta de Porte Electronica.
    """

    service_name = "wscpe"

    wsdl_url = (
        settings.AFIP_WSCPE_WSDL_PROD
        if settings.AFIP_ENV == "prod"
        else settings.AFIP_WSCPE_WSDL_HOMO
    )

    def consultar_provincias(self) -> Dict[str, Any]:
        """
        Consulta provincias en WSCPE.

        Metodo AFIP/ARCA:
            consultarProvincias

        Es una consulta segura:
        - Requiere auth.
        - No consulta documentos de Macondo.
        - No modifica informacion.
        """

        auth = self.get_auth()

        return self.call_authenticated_operation(
            operation_name="consultarProvincias",
            auth=auth,
        )

    def consultar_codigos_grano(self) -> Dict[str, Any]:
        """
        Consulta tipos de grano en WSCPE.

        Metodo AFIP/ARCA:
            consultarTiposGrano
        """

        auth = self.get_auth()

        return self.call_authenticated_operation(
            operation_name="consultarTiposGrano",
            auth=auth,
        )

    def consultar_localidades_por_provincia(self, cod_provincia: int) -> Dict[str, Any]:
        """
        Consulta localidades por provincia en WSCPE.

        Metodo SOAP:
            consultarLocalidadesPorProvincia
        """

        from zeep.helpers import serialize_object

        auth = self.get_auth()

        solicitud = {
            "codProvincia": cod_provincia
        }

        logger.info(
            "Consultando localidades por provincia. COD_PROVINCIA=%s",
            cod_provincia,
        )

        response = self.client.service.consultarLocalidadesPorProvincia(
            auth,
            solicitud,
        )

        return serialize_object(response)
   
    def consultar_cpe_automotor(
        self,
        tipo_cpe: int,
        sucursal: int,
        nro_orden: int,
        nro_ctg: int | None = None,
    ) -> Dict[str, Any]:
        """
        Consulta una Carta de Porte Electronica Automotor estandar.

        Metodo AFIP/ARCA:
            consultarCPEAutomotor

        Solicitud requerida por WSDL:
            ConsultarAutomotorSolicitud(
                cuitSolicitante,
                cartaPorte,
                nroCTG
            )

        Donde cartaPorte contiene:
            tipoCPE
            sucursal
            nroOrden

        Criterio tecnico:
            - cartaPorte se envia siempre.
            - nroCTG se envia solo si viene informado.
            - Si nroCTG es None, "", 0 o "0", se omite del request.

        Importante:
            Este metodo solo consulta informacion.
            No emite, no anula, no confirma, no desvia y no modifica estados.

            No usamos metodos DG porque Macondo no trabaja con derivados granarios.
        """

        auth = self.get_auth()

        solicitud = {
            "cuitSolicitante": int(settings.AFIP_CUIT),
            "cartaPorte": {
                "tipoCPE": int(tipo_cpe),
                "sucursal": int(sucursal),
                "nroOrden": int(nro_orden),
            },
        }

        # nroCTG es opcional. Solo lo agregamos si tiene un valor real.
        if nro_ctg not in (None, "", 0, "0"):
            solicitud["nroCTG"] = int(nro_ctg)

        logger.info(
            "Consultando CPE Automotor. tipoCPE=%s | sucursal=%s | nroOrden=%s | CTG=%s",
            tipo_cpe,
            sucursal,
            nro_orden,
            nro_ctg if nro_ctg not in (None, "", 0, "0") else "OMITIDO",
        )

        try:
            response = self.client.service.consultarCPEAutomotor(
                auth=auth,
                solicitud=solicitud,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando CPE Automotor "
                f"tipoCPE={tipo_cpe}, sucursal={sucursal}, "
                f"nroOrden={nro_orden}, CTG={nro_ctg}: {exc}"
            ) from exc

    def consultar_cpe_por_destino(
        self,
        planta: int,
        fecha_desde: str,
        fecha_hasta: str,
        tipo_carta_porte: int = 74,
    ) -> Dict[str, Any]:
        """
        Consulta CPE por destino/planta y rango de fecha de partida.

        Metodo AFIP/ARCA:
            consultarCPEPorDestino

        Solicitud requerida por WSDL:
            ConsultarCPEPorDestinoSolicitud(
                planta,
                fechaPartidaDesde,
                fechaPartidaHasta,
                tipoCartaPorte
            )

        Parametros:
            planta:
                Numero de planta destino.

            fecha_desde:
                Fecha inicial en formato YYYY-MM-DD.

            fecha_hasta:
                Fecha final en formato YYYY-MM-DD.

            tipo_carta_porte:
                Tipo de carta de porte. Para CPE Automotor estandar usamos 74,
                validado previamente con consultarCPEAutomotor.

        Importante:
            Este metodo solo consulta informacion.
            No emite, no anula, no confirma, no desvia y no modifica estados.
        """

        auth = self.get_auth()

        solicitud = {
            "planta": int(planta),
            "fechaPartidaDesde": fecha_desde,
            "fechaPartidaHasta": fecha_hasta,
            "tipoCartaPorte": int(tipo_carta_porte),
        }

        logger.info(
            "Consultando CPE por destino. Planta=%s | Desde=%s | Hasta=%s | Tipo=%s",
            planta,
            fecha_desde,
            fecha_hasta,
            tipo_carta_porte,
        )

        try:
            response = self.client.service.consultarCPEPorDestino(
                auth=auth,
                solicitud=solicitud,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando CPE por destino "
                f"planta={planta}, desde={fecha_desde}, hasta={fecha_hasta}, "
                f"tipoCartaPorte={tipo_carta_porte}: {exc}"
            ) from exc

    def consultar_cpe_pendientes_resolucion(
        self,
        perfil: str,
        planta: int,
    ) -> Dict[str, Any]:
        """
        Consulta CPE pendientes de resolucion.

        Metodo AFIP/ARCA:
            consultarCPEPPendientesDeResolucion

        Solicitud requerida por WSDL:
            ConsultarCPEPPendientesDeResolucionSolicitud(
                perfil,
                planta
            )

        Valores validos de perfil:
            S = Solicitante
            D = Destino

        Importante:
            Este metodo solo consulta informacion.
            No emite, no anula, no confirma, no desvia y no modifica estados.
        """

        auth = self.get_auth()

        perfil = str(perfil).strip().upper()

        if perfil not in ("S", "D"):
            raise ValueError(
                "Perfil invalido. Valores permitidos: S=Solicitante, D=Destino."
            )

        solicitud = {
            "perfil": perfil,
            "planta": int(planta),
        }

        logger.info(
            "Consultando CPE pendientes de resolucion. Perfil=%s | Planta=%s",
            perfil,
            planta,
        )

        try:
            response = self.client.service.consultarCPEPPendientesDeResolucion(
                auth=auth,
                solicitud=solicitud,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando CPE pendientes de resolucion "
                f"perfil={perfil}, planta={planta}: {exc}"
            ) from exc                

    def consultar_ultimo_nro_orden_cpe(
        self,
        tipo_cpe: int,
        sucursal: int,
    ) -> Dict[str, Any]:
        """
        Consulta el ultimo numero de orden autorizado para CPE.

        Metodo AFIP/ARCA:
            consultarUltNroOrden

        Uso operativo:
            Permite saber hasta que nroOrden consultar para una combinacion:
            tipoCPE + sucursal.

        Importante:
            Este metodo solo consulta informacion.
            No emite, no anula, no confirma, no desvia y no modifica estados.
        """

        auth = self.get_auth()

        solicitud = {
            "tipoCPE": int(tipo_cpe),
            "sucursal": int(sucursal),
        }

        logger.info(
            "Consultando ultimo nroOrden CPE. tipoCPE=%s | sucursal=%s",
            tipo_cpe,
            sucursal,
        )

        try:
            response = self.client.service.consultarUltNroOrden(
                auth=auth,
                solicitud=solicitud,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando ultimo nroOrden CPE "
                f"tipoCPE={tipo_cpe}, sucursal={sucursal}: {exc}"
            ) from exc
            
class WslpgClient(BaseAfipSoapClient):
    """
    Cliente para Liquidacion y Certificacion de Granos.

    Este servicio se usara para:
    - LPG.
    - LSG.
    """

    service_name = "wslpg"

    wsdl_url = (
        settings.AFIP_WSLPG_WSDL_PROD
        if settings.AFIP_ENV == "prod"
        else settings.AFIP_WSLPG_WSDL_HOMO
    )

    def consultar_provincias(self) -> Dict[str, Any]:
        """
        Consulta provincias en WSLPG.

        Metodo AFIP/ARCA:
            provinciasConsultar

        Es una consulta segura:
        - Requiere auth.
        - No consulta liquidaciones.
        - No modifica informacion.
        """

        auth = self.get_auth()

        return self.call_authenticated_operation(
            operation_name="provinciasConsultar",
            auth=auth,
        )

    def consultar_lpg_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        """
        Consulta una Liquidacion Primaria de Granos por COE.

        Metodo AFIP/ARCA:
            liquidacionXCoeConsultar

        Parametros:
            coe:
                Codigo de Operacion Electronico de la liquidacion.

            pdf:
                Indica si se solicita PDF.
                Para el MVP usamos "N" para evitar traer archivos binarios.

        Importante:
            Este metodo solo consulta informacion.
            No autoriza, no anula y no modifica liquidaciones.
        """

        auth = self.get_auth()

        logger.info(
            "Consultando LPG por COE. COE=%s | PDF=%s",
            coe,
            pdf,
        )

        try:
            response = self.client.service.liquidacionXCoeConsultar(
                auth=auth,
                coe=int(coe),
                pdf=pdf,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando LPG por COE {coe}: {exc}"
            ) from exc

    def consultar_ajuste_lpg_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        """
        Consulta un ajuste de Liquidacion Primaria de Granos por COE.

        Metodo AFIP/ARCA:
            ajusteXCoeConsultar

        Uso:
            Se utiliza cuando liquidacionXCoeConsultar devuelve error 1861:
            "Esta liquidacion es un ajuste. Utilice una consulta de Ajuste"

        Este metodo solo consulta informacion.
        No autoriza, no anula y no modifica liquidaciones.
        """

        auth = self.get_auth()

        logger.info(
            "Consultando ajuste LPG por COE. COE=%s | PDF=%s",
            coe,
            pdf,
        )

        try:
            response = self.client.service.ajusteXCoeConsultar(
                auth=auth,
                coe=int(coe),
                pdf=pdf,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando ajuste LPG por COE {coe}: {exc}"
            ) from exc

    def consultar_lsg_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        """
        Consulta una Liquidacion Secundaria de Granos por COE.

        Metodo AFIP/ARCA:
            lsgConsultarXCoe

        Parametros:
            coe:
                Codigo de Operacion Electronico de la liquidacion.

            pdf:
                Indica si se solicita PDF.
                Para el MVP usamos "N" para evitar traer archivos binarios.

        Importante:
            Este metodo solo consulta informacion.
            No autoriza, no anula y no modifica liquidaciones.
        """

        auth = self.get_auth()

        logger.info(
            "Consultando LSG por COE. COE=%s | PDF=%s",
            coe,
            pdf,
        )

        try:
            response = self.client.service.lsgConsultarXCoe(
                auth=auth,
                coe=int(coe),
                pdf=pdf,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando LSG por COE {coe}: {exc}"
            ) from exc

    def consultar_ultimo_nro_orden_lpg(self, pto_emision: int) -> Dict[str, Any]:
        """
        Consulta el ultimo numero de orden LPG para un punto de emision.

        Metodo AFIP/ARCA:
            liquidacionUltimoNroOrdenConsultar

        Este metodo solo consulta informacion.
        """

        auth = self.get_auth()

        logger.info(
            "Consultando ultimo nroOrden LPG. Punto emision=%s",
            pto_emision,
        )

        try:
            response = self.client.service.liquidacionUltimoNroOrdenConsultar(
                auth=auth,
                ptoEmision=int(pto_emision),
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando ultimo nroOrden LPG para ptoEmision {pto_emision}: {exc}"
            ) from exc

    def consultar_lpg_por_nro_orden(
        self,
        pto_emision: int,
        nro_orden: int,
    ) -> Dict[str, Any]:
        """
        Consulta una LPG por punto de emision y numero de orden.

        Metodo AFIP/ARCA:
            liquidacionXNroOrdenConsultar

        Este metodo solo consulta informacion.
        """

        auth = self.get_auth()

        logger.info(
            "Consultando LPG por nroOrden. Punto emision=%s | NroOrden=%s",
            pto_emision,
            nro_orden,
        )

        try:
            response = self.client.service.liquidacionXNroOrdenConsultar(
                auth=auth,
                ptoEmision=int(pto_emision),
                nroOrden=int(nro_orden),
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando LPG ptoEmision={pto_emision}, nroOrden={nro_orden}: {exc}"
            ) from exc

    def consultar_ultimo_nro_orden_lsg(self, pto_emision: int) -> Dict[str, Any]:
        """
        Consulta el ultimo numero de orden LSG para un punto de emision.

        Metodo AFIP/ARCA:
            lsgConsultarUltimoNroOrden

        Este metodo solo consulta informacion.
        """

        auth = self.get_auth()

        logger.info(
            "Consultando ultimo nroOrden LSG. Punto emision=%s",
            pto_emision,
        )

        try:
            response = self.client.service.lsgConsultarUltimoNroOrden(
                auth=auth,
                ptoEmision=int(pto_emision),
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando ultimo nroOrden LSG para ptoEmision {pto_emision}: {exc}"
            ) from exc

    def consultar_lsg_por_nro_orden(
        self,
        pto_emision: int,
        nro_orden: int,
    ) -> Dict[str, Any]:
        """
        Consulta una LSG por punto de emision y numero de orden.

        Metodo AFIP/ARCA:
            lsgConsultarXNroOrden

        Este metodo solo consulta informacion.
        """

        auth = self.get_auth()

        logger.info(
            "Consultando LSG por nroOrden. Punto emision=%s | NroOrden=%s",
            pto_emision,
            nro_orden,
        )

        try:
            response = self.client.service.lsgConsultarXNroOrden(
                auth=auth,
                ptoEmision=int(pto_emision),
                nroOrden=int(nro_orden),
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando LSG ptoEmision={pto_emision}, nroOrden={nro_orden}: {exc}"
            ) from exc
    
    def consultar_ajuste_lpg_por_coe(self, coe: int, pdf: str = "N") -> Dict[str, Any]:
        """
        Consulta un ajuste de Liquidacion Primaria de Granos por COE.

        Metodo AFIP/ARCA:
            ajusteXCoeConsultar
        """

        auth = self.get_auth()

        logger.info(
            "Consultando ajuste LPG por COE. COE=%s | PDF=%s",
            coe,
            pdf,
        )

        try:
            response = self.client.service.ajusteXCoeConsultar(
                auth=auth,
                coe=int(coe),
                pdf=pdf,
            )

            return zeep_to_dict(response)

        except Exception as exc:
            self._log_last_soap_messages()
            raise AfipWsnError(
                f"Error consultando ajuste LPG por COE {coe}: {exc}"
            ) from exc
                        
def build_client(service: str) -> BaseAfipSoapClient:
    """
    Construye el cliente correspondiente segun el servicio solicitado.
    """

    if service == "wscpe":
        return WscpeClient()

    if service == "wslpg":
        return WslpgClient()

    raise ValueError("Servicio no soportado. Valores validos: wscpe, wslpg")

def run_dummy(service: str):
    """
    Ejecuta dummy segun el servicio solicitado desde consola.
    """

    client = build_client(service)
    response = client.dummy()

    print("\nDummy ejecutado correctamente.")
    print(f"Servicio: {service}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_list_operations(service: str):
    """
    Lista operaciones disponibles para inspeccion tecnica del WSDL.
    """

    client = build_client(service)
    operations = client.list_operations()

    print("\nOperaciones disponibles.")
    print(f"Servicio: {service}")

    for operation in operations:
        name = operation.get("name", "")
        signature = operation.get("signature", "")
        print(f"- {name}: {signature}")

def run_inspect_type(service: str, type_name: str):
    """
    Inspecciona un tipo complejo del WSDL.
    """

    client = build_client(service)

    signature = client.inspect_type(type_name)

    print("\nTipo inspeccionado.")
    print(f"Servicio: {service}")
    print(f"Tipo: {type_name}")
    print("Firma:")
    print(signature)

def run_provincias(service: str):
    """
    Ejecuta consulta autenticada de provincias.
    """

    client = build_client(service)
    response = client.consultar_provincias()

    print("\nConsulta autenticada ejecutada correctamente.")
    print(f"Servicio: {service}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_tipos_grano(service: str):
    """
    Ejecuta consulta autenticada de tipos de grano.
    """

    if service != "wscpe":
        raise ValueError("--tipos-grano solo corresponde al servicio wscpe")

    client = build_client(service)
    response = client.consultar_tipos_grano()

    print("\nConsulta tipos de grano ejecutada correctamente.")
    print(f"Servicio: {service}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_localidades_por_provincia(service: str, cod_provincia: int):
    """
    Ejecuta consulta autenticada de localidades por provincia.
    """

    if service != "wscpe":
        raise ValueError("--localidades-provincia solo corresponde al servicio wscpe")

    client = build_client(service)
    response = client.consultar_localidades_por_provincia(
        cod_provincia=cod_provincia,
    )

    print("\nConsulta localidades por provincia ejecutada correctamente.")
    print(f"Servicio: {service}")
    print(f"Provincia: {cod_provincia}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_lpg_por_coe(coe: int):
    """
    Ejecuta consulta real de LPG por COE.
    """

    client = WslpgClient()

    response = client.consultar_lpg_por_coe(
        coe=coe,
        pdf="N",
    )

    print("\nConsulta LPG por COE ejecutada correctamente.")
    print(f"COE: {coe}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_lsg_por_coe(coe: int):
    """
    Ejecuta consulta real de LSG por COE.
    """

    client = WslpgClient()

    response = client.consultar_lsg_por_coe(
        coe=coe,
        pdf="N",
    )

    print("\nConsulta LSG por COE ejecutada correctamente.")
    print(f"COE: {coe}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))
 
def run_lpg_ultimo_nro_orden(pto_emision: int):
    """
    Consulta ultimo nroOrden LPG para un punto de emision.
    """

    client = WslpgClient()

    response = client.consultar_ultimo_nro_orden_lpg(
        pto_emision=pto_emision,
    )

    print("\nConsulta ultimo nroOrden LPG ejecutada correctamente.")
    print(f"Punto de emision: {pto_emision}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_lpg_por_nro_orden(pto_emision: int, nro_orden: int):
    """
    Consulta LPG por punto de emision y nroOrden.
    """

    client = WslpgClient()

    response = client.consultar_lpg_por_nro_orden(
        pto_emision=pto_emision,
        nro_orden=nro_orden,
    )

    print("\nConsulta LPG por nroOrden ejecutada correctamente.")
    print(f"Punto de emision: {pto_emision}")
    print(f"NroOrden: {nro_orden}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_lsg_ultimo_nro_orden(pto_emision: int):
    """
    Consulta ultimo nroOrden LSG para un punto de emision.
    """

    client = WslpgClient()

    response = client.consultar_ultimo_nro_orden_lsg(
        pto_emision=pto_emision,
    )

    print("\nConsulta ultimo nroOrden LSG ejecutada correctamente.")
    print(f"Punto de emision: {pto_emision}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_lsg_por_nro_orden(pto_emision: int, nro_orden: int):
    """
    Consulta LSG por punto de emision y nroOrden.
    """

    client = WslpgClient()

    response = client.consultar_lsg_por_nro_orden(
        pto_emision=pto_emision,
        nro_orden=nro_orden,
    )

    print("\nConsulta LSG por nroOrden ejecutada correctamente.")
    print(f"Punto de emision: {pto_emision}")
    print(f"NroOrden: {nro_orden}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_scan_lpg_ptos(desde: int, hasta: int):
    """
    Escanea puntos de emision LPG para detectar si alguno tiene nroOrden > 0.

    Uso:
        python -m src.afip_wsn --service wslpg --scan-lpg-ptos 0 20
    """

    client = WslpgClient()

    print("\nEscaneo de puntos de emision LPG")
    print(f"Rango: {desde} a {hasta}")

    resultados = []

    for pto in range(desde, hasta + 1):
        try:
            response = client.consultar_ultimo_nro_orden_lpg(pto)

            nro_orden = response.get("nroOrden", "")

            resultados.append(
                {
                    "ptoEmision": pto,
                    "nroOrden": nro_orden,
                    "errores": response.get("errores"),
                }
            )

            print(f"PTO {pto} -> nroOrden={nro_orden} | errores={response.get('errores')}")

        except Exception as exc:
            resultados.append(
                {
                    "ptoEmision": pto,
                    "nroOrden": None,
                    "errores": str(exc),
                }
            )

            print(f"PTO {pto} -> ERROR: {exc}")

    print("\nResumen:")
    print(json.dumps(resultados, indent=4, ensure_ascii=False))

def run_cpe_automotor(
    tipo_cpe: int,
    sucursal: int,
    nro_orden: int,
    nro_ctg: int | None = None,
):
    """
    Ejecuta consulta real de CPE Automotor estandar.

    Permite consultar:
        - con CTG
        - sin CTG

    Ejemplos:
        python -m src.afip_wsn --service wscpe --cpe-automotor 74 0 5828
        python -m src.afip_wsn --service wscpe --cpe-automotor 74 0 5828 10132500551
    """

    client = WscpeClient()

    response = client.consultar_cpe_automotor(
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
        nro_orden=nro_orden,
        nro_ctg=nro_ctg,
    )

    print("\nConsulta CPE Automotor ejecutada correctamente.")
    print(f"Tipo CPE: {tipo_cpe}")
    print(f"Sucursal: {sucursal}")
    print(f"Nro Orden: {nro_orden}")
    print(f"CTG: {nro_ctg if nro_ctg not in (None, '', 0, '0') else 'OMITIDO'}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))
          

def run_cpe_por_destino(
    planta: int,
    fecha_desde: str,
    fecha_hasta: str,
    tipo_carta_porte: int,
):
    """
    Ejecuta consulta CPE por destino/planta y rango de fechas.
    """

    client = WscpeClient()

    response = client.consultar_cpe_por_destino(
        planta=planta,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tipo_carta_porte=tipo_carta_porte,
    )

    print("\nConsulta CPE por destino ejecutada correctamente.")
    print(f"Planta: {planta}")
    print(f"Fecha desde: {fecha_desde}")
    print(f"Fecha hasta: {fecha_hasta}")
    print(f"Tipo carta porte: {tipo_carta_porte}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_cpe_pendientes_resolucion(
    perfil: str,
    planta: int,
):
    """
    Ejecuta consulta CPE pendientes de resolucion.
    """

    client = WscpeClient()

    response = client.consultar_cpe_pendientes_resolucion(
        perfil=perfil,
        planta=planta,
    )

    print("\nConsulta CPE pendientes de resolucion ejecutada correctamente.")
    print(f"Perfil: {perfil}")
    print(f"Planta: {planta}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))       

def run_cpe_ultimo_nro_orden(
    tipo_cpe: int,
    sucursal: int,
):
    """
    Ejecuta consulta de ultimo nroOrden CPE por tipoCPE y sucursal.
    """

    client = WscpeClient()

    response = client.consultar_ultimo_nro_orden_cpe(
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
    )

    print("\nConsulta ultimo nroOrden CPE ejecutada correctamente.")
    print(f"Tipo CPE: {tipo_cpe}")
    print(f"Sucursal: {sucursal}")
    print("Respuesta:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_ajuste_lpg_por_coe(coe: int):
    """
    Ejecuta consulta real de ajuste LPG por COE.
    """

    client = WslpgClient()

    response = client.consultar_ajuste_lpg_por_coe(
        coe=coe,
        pdf="N",
    )

    print("\nConsulta ajuste LPG por COE ejecutada correctamente.")
    print(f"COE: {coe}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))

def run_ajuste_lpg_por_coe(coe: int):
    """
    Ejecuta consulta real de ajuste LPG por COE.
    """

    client = WslpgClient()

    response = client.consultar_ajuste_lpg_por_coe(
        coe=coe,
        pdf="N",
    )

    print("\nConsulta ajuste LPG por COE ejecutada correctamente.")
    print(f"COE: {coe}")
    print("Respuesta normalizada:")
    print(json.dumps(response, indent=4, ensure_ascii=False))
    
def main():
    """
    Permite ejecutar pruebas y consultas desde PowerShell.

    Ejemplos:
        python -m src.afip_wsn --service wscpe --dummy
        python -m src.afip_wsn --service wslpg --dummy

        python -m src.afip_wsn --service wslpg --lpg-coe 330131351678
        python -m src.afip_wsn --service wslpg --lpg-ultimo-nro-orden 0
        python -m src.afip_wsn --service wslpg --lpg-nro-orden 0 123
    """

    parser = argparse.ArgumentParser(
        description="Cliente WSN AFIP/ARCA"
    )

    parser.add_argument(
        "--service",
        required=True,
        choices=["wscpe", "wslpg"],
        help="Servicio a probar: wscpe o wslpg",
    )

    parser.add_argument(
        "--dummy",
        action="store_true",
        help="Ejecuta metodo dummy",
    )

    parser.add_argument(
        "--list-operations",
        action="store_true",
        help="Lista operaciones disponibles en el WSDL",
    )

    parser.add_argument(
        "--provincias",
        action="store_true",
        help="Ejecuta consulta autenticada de provincias",
    )

    parser.add_argument(
        "--type",
        dest="type_name",
        help="Inspecciona un tipo complejo del WSDL. Ejemplo: ConsultarAutomotorSolicitud",
    )

    parser.add_argument(
        "--lpg-coe",
        type=int,
        help="Consulta una Liquidacion Primaria de Granos por COE.",
    )

    parser.add_argument(
        "--lsg-coe",
        type=int,
        help="Consulta una Liquidacion Secundaria de Granos por COE.",
    )

    parser.add_argument(
        "--lpg-ultimo-nro-orden",
        type=int,
        help="Consulta ultimo nroOrden LPG para el punto de emision indicado.",
    )

    parser.add_argument(
        "--lpg-nro-orden",
        nargs=2,
        metavar=("PTO_EMISION", "NRO_ORDEN"),
        help="Consulta LPG por punto de emision y numero de orden.",
    )

    parser.add_argument(
        "--lsg-ultimo-nro-orden",
        type=int,
        help="Consulta ultimo nroOrden LSG para el punto de emision indicado.",
    )

    parser.add_argument(
        "--lsg-nro-orden",
        nargs=2,
        metavar=("PTO_EMISION", "NRO_ORDEN"),
        help="Consulta LSG por punto de emision y numero de orden.",
    )

    parser.add_argument(
        "--scan-lpg-ptos",
        nargs=2,
        metavar=("DESDE", "HASTA"),
        help="Escanea puntos de emision LPG entre DESDE y HASTA.",
    )

    parser.add_argument(
        "--cpe-automotor",
        nargs="+",
        metavar="PARAM",
        help=(
            "Consulta CPE Automotor estandar. "
            "Uso: --cpe-automotor TIPO_CPE SUCURSAL NRO_ORDEN [NRO_CTG]."
        ),
    )

    parser.add_argument(
    "--cpe-por-destino",
    nargs=4,
    metavar=("PLANTA", "FECHA_DESDE", "FECHA_HASTA", "TIPO_CARTA_PORTE"),
    help=(
        "Consulta CPE por planta destino, fecha desde, fecha hasta y tipoCartaPorte. "
        "Fechas en formato YYYY-MM-DD."
        ),
    )        

    parser.add_argument(
        "--cpe-pendientes-resolucion",
        nargs=2,
        metavar=("PERFIL", "PLANTA"),
        help=(
            "Consulta CPE pendientes de resolucion por perfil y planta. "
            "PERFIL debe ser S=Solicitante o D=Destino."
        ),
    )  

    parser.add_argument(
        "--cpe-ultimo-nro-orden",
        nargs=2,
        metavar=("TIPO_CPE", "SUCURSAL"),
        help="Consulta ultimo nroOrden CPE por tipoCPE y sucursal.",
    )    
    
    parser.add_argument(
    "--ajuste-lpg-coe",
    type=int,
    help="Consulta un ajuste de Liquidacion Primaria de Granos por COE.",
)

    parser.add_argument(
        "--tipos-grano",
        action="store_true",
        help="Consulta tipos de grano WSCPE.",
    )

    parser.add_argument(
        "--localidades-provincia",
        type=int,
        help="Consulta localidades WSCPE para una provincia.",
    )

    args = parser.parse_args()

    if args.dummy:
        run_dummy(args.service)
        return

    if args.list_operations:
        run_list_operations(args.service)
        return

    if args.type_name:
        run_inspect_type(args.service, args.type_name)
        return

    if args.provincias:
        run_provincias(args.service)
        return

    if args.lpg_coe:
        if args.service != "wslpg":
            raise ValueError("--lpg-coe solo corresponde al servicio wslpg")

        run_lpg_por_coe(args.lpg_coe)
        return

    if args.lsg_coe:
        if args.service != "wslpg":
            raise ValueError("--lsg-coe solo corresponde al servicio wslpg")

        run_lsg_por_coe(args.lsg_coe)
        return

    if args.lpg_ultimo_nro_orden is not None:
        if args.service != "wslpg":
            raise ValueError("--lpg-ultimo-nro-orden solo corresponde al servicio wslpg")

        run_lpg_ultimo_nro_orden(args.lpg_ultimo_nro_orden)
        return

    if args.lpg_nro_orden:
        if args.service != "wslpg":
            raise ValueError("--lpg-nro-orden solo corresponde al servicio wslpg")

        pto_emision, nro_orden = args.lpg_nro_orden

        run_lpg_por_nro_orden(
            pto_emision=int(pto_emision),
            nro_orden=int(nro_orden),
        )
        return

    if args.lsg_ultimo_nro_orden is not None:
        if args.service != "wslpg":
            raise ValueError("--lsg-ultimo-nro-orden solo corresponde al servicio wslpg")

        run_lsg_ultimo_nro_orden(args.lsg_ultimo_nro_orden)
        return

    if args.lsg_nro_orden:
        if args.service != "wslpg":
            raise ValueError("--lsg-nro-orden solo corresponde al servicio wslpg")

        pto_emision, nro_orden = args.lsg_nro_orden

        run_lsg_por_nro_orden(
            pto_emision=int(pto_emision),
            nro_orden=int(nro_orden),
        )
        return
   
    if args.scan_lpg_ptos:
        if args.service != "wslpg":
            raise ValueError("--scan-lpg-ptos solo corresponde al servicio wslpg")

        desde, hasta = args.scan_lpg_ptos

        run_scan_lpg_ptos(
            desde=int(desde),
            hasta=int(hasta),
        )
        return
    
    if args.cpe_automotor:
        if args.service != "wscpe":
            raise ValueError("--cpe-automotor solo corresponde al servicio wscpe")

        if len(args.cpe_automotor) not in (3, 4):
            raise ValueError(
                "Uso correcto: --cpe-automotor TIPO_CPE SUCURSAL NRO_ORDEN [NRO_CTG]"
            )

        tipo_cpe = int(args.cpe_automotor[0])
        sucursal = int(args.cpe_automotor[1])
        nro_orden = int(args.cpe_automotor[2])

        nro_ctg = None
        if len(args.cpe_automotor) == 4:
            nro_ctg = int(args.cpe_automotor[3])

        run_cpe_automotor(
            tipo_cpe=tipo_cpe,
            sucursal=sucursal,
            nro_orden=nro_orden,
            nro_ctg=nro_ctg,
        )
        return  

    if args.cpe_por_destino:
        if args.service != "wscpe":
            raise ValueError("--cpe-por-destino solo corresponde al servicio wscpe")

        planta, fecha_desde, fecha_hasta, tipo_carta_porte = args.cpe_por_destino

        run_cpe_por_destino(
            planta=int(planta),
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            tipo_carta_porte=int(tipo_carta_porte),
        )
        return

    if args.cpe_pendientes_resolucion:
        if args.service != "wscpe":
            raise ValueError("--cpe-pendientes-resolucion solo corresponde al servicio wscpe")

        perfil, planta = args.cpe_pendientes_resolucion

        run_cpe_pendientes_resolucion(
            perfil=str(perfil).strip().upper(),
            planta=int(planta),
        )
        return
    
    if args.cpe_ultimo_nro_orden:
        if args.service != "wscpe":
            raise ValueError("--cpe-ultimo-nro-orden solo corresponde al servicio wscpe")

        tipo_cpe, sucursal = args.cpe_ultimo_nro_orden

        run_cpe_ultimo_nro_orden(
            tipo_cpe=int(tipo_cpe),
            sucursal=int(sucursal),
        )
        return    
    
    if args.ajuste_lpg_coe:
        if args.service != "wslpg":
            raise ValueError("--ajuste-lpg-coe solo corresponde al servicio wslpg")

        run_ajuste_lpg_por_coe(args.ajuste_lpg_coe)
        return
    
    if args.ajuste_lpg_coe:
        if args.service != "wslpg":
            raise ValueError("--ajuste-lpg-coe solo corresponde al servicio wslpg")

        run_ajuste_lpg_por_coe(args.ajuste_lpg_coe)
        return
 
    if args.tipos_grano:
        run_tipos_grano(args.service)
        return

    if args.localidades_provincia:
        run_localidades_por_provincia(
            service=args.service,
            cod_provincia=args.localidades_provincia,
        )
        return
    
    parser.print_help()

if __name__ == "__main__":
    main()