"""
Modulo WSAA - AFIP / ARCA.

Responsabilidades:
- Generar el TRA (Login Ticket Request).
- Firmar el TRA con certificado X.509 y clave privada.
- Enviar el CMS firmado al WSAA mediante loginCms.
- Recibir y parsear el TA (Ticket de Acceso).
- Cachear token/sign para reutilizarlo mientras este vigente.

Este modulo es generico: sirve para pedir un TA para cualquier Web Service
de Negocio, siempre que el certificado este autorizado para ese servicio.
"""

import argparse
import base64
import json
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from zeep import Client
from zeep.exceptions import Fault

from config import settings
from src.logger import setup_logger


logger = setup_logger()


@dataclass
class TicketAcceso:
    """
    Representa el Ticket de Acceso devuelto por WSAA.

    token:
        Credencial temporal que se envia luego al Web Service de Negocio.

    sign:
        Firma asociada al token.

    generation_time:
        Fecha/hora de generacion del TA.

    expiration_time:
        Fecha/hora de vencimiento del TA.

    service:
        Nombre tecnico del Web Service de Negocio para el cual se pidio el TA.

    environment:
        Ambiente usado: prod u homo.
    """

    token: str
    sign: str
    generation_time: str
    expiration_time: str
    service: str
    environment: str


class WSAAClient:
    """
    Cliente WSAA para obtener Token/Sign de AFIP/ARCA.
    """

    def __init__(self):
        """
        Inicializa el cliente con rutas, ambiente y cache.
        """

        self.environment = settings.AFIP_ENV

        if self.environment not in ("prod", "homo"):
            raise ValueError(
                "AFIP_ENV debe ser 'prod' o 'homo'. "
                f"Valor recibido: {self.environment}"
            )

        self.cert_path = Path(settings.AFIP_CERT_PATH)
        self.key_path = Path(settings.AFIP_KEY_PATH)
        self.base_cache_path = Path(settings.AFIP_TA_CACHE_PATH)

        self.wsdl_url = (
            settings.AFIP_WSAA_WSDL_PROD
            if self.environment == "prod"
            else settings.AFIP_WSAA_WSDL_HOMO
        )

        self._validate_local_files()

    def _validate_local_files(self):
        """
        Valida que existan certificado, clave privada y carpeta cache.
        """

        if not self.cert_path.exists():
            raise FileNotFoundError(
                f"No se encontro el certificado AFIP: {self.cert_path}"
            )

        if not self.key_path.exists():
            raise FileNotFoundError(
                f"No se encontro la clave privada AFIP: {self.key_path}"
            )

        self.base_cache_path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _format_datetime(dt: datetime) -> str:
        """
        Formatea fechas en ISO 8601.

        WSAA requiere generationTime y expirationTime.
        Usamos UTC para evitar ambiguedades de zona horaria.
        """

        return dt.replace(microsecond=0).isoformat()

    @staticmethod
    def _parse_datetime(value: str) -> datetime:
        """
        Convierte un string ISO 8601 a datetime.

        ARCA suele responder fechas con zona horaria.
        Python puede parsear correctamente formatos como:
        2026-05-15T10:00:00-03:00
        """

        return datetime.fromisoformat(value)

    def create_tra_xml(self, service: str) -> str:
        """
        Crea el XML del Login Ticket Request (TRA).

        service:
            Nombre tecnico del Web Service de Negocio.
            Ejemplos posibles: wsfe, wsmtxca, etc.
            Para CP/LPG/LSG lo definiremos cuando analicemos los manuales.

        Nota:
            Se resta un margen de 10 minutos a generationTime para reducir
            problemas por pequenas diferencias de reloj entre la PC y WSAA.
        """

        now = datetime.now(timezone.utc)

        generation_time = now - timedelta(minutes=10)
        expiration_time = now + timedelta(hours=12)

        unique_id = int(time.time())

        tra_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<loginTicketRequest version="1.0">
    <header>
        <uniqueId>{unique_id}</uniqueId>
        <generationTime>{self._format_datetime(generation_time)}</generationTime>
        <expirationTime>{self._format_datetime(expiration_time)}</expirationTime>
    </header>
    <service>{service}</service>
</loginTicketRequest>
"""

        return tra_xml

    def sign_tra(self, tra_xml: str) -> str:
        """
        Firma el TRA usando OpenSSL y devuelve el CMS en Base64.

        WSAA no recibe el XML plano, sino un CMS/PKCS#7 firmado.
        Este metodo:
        1. Guarda el TRA temporalmente como XML.
        2. Ejecuta OpenSSL para firmarlo.
        3. Lee el archivo CMS resultante en formato DER.
        4. Lo codifica en Base64.
        5. Devuelve ese Base64 para enviarlo a loginCms.
        """

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)

            tra_path = tmp_path / "LoginTicketRequest.xml"
            cms_path = tmp_path / "LoginTicketRequest.cms"

            tra_path.write_text(tra_xml, encoding="utf-8")

            command = [
                "openssl",
                "smime",
                "-sign",
                "-in",
                str(tra_path),
                "-signer",
                str(self.cert_path),
                "-inkey",
                str(self.key_path),
                "-out",
                str(cms_path),
                "-outform",
                "DER",
                "-nodetach",
            ]

            # Si en el futuro la clave privada tiene passphrase,
            # agregamos el parametro -passin.
            if settings.AFIP_KEY_PASSPHRASE:
                command.extend(
                    [
                        "-passin",
                        f"pass:{settings.AFIP_KEY_PASSPHRASE}",
                    ]
                )

            logger.info("Firmando TRA con OpenSSL")

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
            )

            if result.returncode != 0:
                raise RuntimeError(
                    "Error al firmar el TRA con OpenSSL.\n"
                    f"STDOUT: {result.stdout}\n"
                    f"STDERR: {result.stderr}"
                )

            cms_bytes = cms_path.read_bytes()
            cms_base64 = base64.b64encode(cms_bytes).decode("ascii")

            return cms_base64

    def call_login_cms(self, cms_base64: str) -> str:
        """
        Llama al metodo loginCms del WSAA.

        cms_base64:
            CMS firmado y codificado en Base64.

        Devuelve:
            XML LoginTicketResponse como texto.
        """

        logger.info("Conectando con WSAA: %s", self.wsdl_url)

        try:
            client = Client(wsdl=self.wsdl_url)
            response_xml = client.service.loginCms(cms_base64)
            return response_xml

        except Fault as exc:
            raise RuntimeError(
                f"WSAA devolvio un error SOAP: {exc}"
            ) from exc

        except Exception as exc:
            raise RuntimeError(
                f"No se pudo invocar loginCms contra WSAA: {exc}"
            ) from exc

    def parse_login_ticket_response(
        self,
        response_xml: str,
        service: str,
    ) -> TicketAcceso:
        """
        Parsea el XML devuelto por WSAA y extrae token/sign.
        """

        root = ET.fromstring(response_xml.encode("utf-8"))

        generation_time_node = root.find(".//generationTime")
        expiration_time_node = root.find(".//expirationTime")
        token_node = root.find(".//token")
        sign_node = root.find(".//sign")

        required_nodes = {
            "generationTime": generation_time_node,
            "expirationTime": expiration_time_node,
            "token": token_node,
            "sign": sign_node,
        }

        missing = [
            name
            for name, node in required_nodes.items()
            if node is None or not node.text
        ]

        if missing:
            raise ValueError(
                "La respuesta WSAA no contiene todos los campos esperados. "
                f"Faltan: {missing}"
            )

        return TicketAcceso(
            token=token_node.text,
            sign=sign_node.text,
            generation_time=generation_time_node.text,
            expiration_time=expiration_time_node.text,
            service=service,
            environment=self.environment,
        )

    def _load_cached_ta(self, service: str) -> Optional[TicketAcceso]:
        """
        Lee el TA cacheado si existe y sigue vigente.

        Reglas:
        - Debe corresponder al mismo ambiente.
        - Debe corresponder al mismo servicio.
        - Debe vencer dentro de mas de 5 minutos.
        """

        cache_path = self._get_cache_path(service)

        if not cache_path.exists():
            return None

        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))

            if data.get("environment") != self.environment:
                return None

            if data.get("service") != service:
                return None

            expiration_time = self._parse_datetime(data["expiration_time"])

            # Margen operativo: no usamos un TA que vence en menos de 5 minutos.
            now = datetime.now(expiration_time.tzinfo or timezone.utc)
            if expiration_time <= now + timedelta(minutes=5):
                logger.info("TA cacheado vencido o proximo a vencer")
                return None

            logger.info("Usando TA cacheado vigente para servicio: %s", service)

            return TicketAcceso(
                token=data["token"],
                sign=data["sign"],
                generation_time=data["generation_time"],
                expiration_time=data["expiration_time"],
                service=data["service"],
                environment=data["environment"],
            )

        except Exception as exc:
            logger.warning("No se pudo leer TA cacheado. Se pedira uno nuevo. Error: %s", exc)
            return None

    def _save_ta_to_cache(self, ta: TicketAcceso):
        """
        Guarda el TA en cache/wsaa_ta.json.

        No se guarda informacion de negocio.
        Solo credenciales temporales para evitar pedir TA innecesariamente.
        """

        data = {
            "token": ta.token,
            "sign": ta.sign,
            "generation_time": ta.generation_time,
            "expiration_time": ta.expiration_time,
            "service": ta.service,
            "environment": ta.environment,
            "cached_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }

        cache_path = self._get_cache_path(ta.service)

        cache_path.write_text(
            json.dumps(data, indent=4, ensure_ascii=False),
            encoding="utf-8",
        )

        logger.info("TA guardado en cache: %s", cache_path)

    def get_ta(self, service: str, use_cache: bool = True) -> TicketAcceso:
        """
        Obtiene un Ticket de Acceso para un servicio.

        Si hay cache vigente, lo reutiliza.
        Si no hay cache, genera TRA, firma CMS, llama WSAA y guarda la respuesta.
        """

        if use_cache:
            cached_ta = self._load_cached_ta(service)
            if cached_ta:
                return cached_ta

        logger.info("Solicitando nuevo TA para servicio: %s", service)

        tra_xml = self.create_tra_xml(service)
        cms_base64 = self.sign_tra(tra_xml)
        response_xml = self.call_login_cms(cms_base64)

        ta = self.parse_login_ticket_response(
            response_xml=response_xml,
            service=service,
        )

        self._save_ta_to_cache(ta)

        logger.info(
            "TA obtenido correctamente. Servicio=%s | Vencimiento=%s",
            service,
            ta.expiration_time,
        )

        return ta

    def offline_sign_test(self, service: str):
        """
        Prueba local sin conectarse a WSAA.

        Sirve para validar:
        - existencia de certificado,
        - existencia de clave privada,
        - funcionamiento de OpenSSL,
        - generacion del TRA,
        - firma CMS.

        No valida autorizacion en AFIP/ARCA.
        """

        logger.info("Ejecutando prueba offline de firma WSAA")

        tra_xml = self.create_tra_xml(service)
        cms_base64 = self.sign_tra(tra_xml)

        logger.info("TRA generado correctamente")
        logger.info("CMS firmado correctamente")
        logger.info("Longitud CMS Base64: %s caracteres", len(cms_base64))

        print("\nPrueba offline OK.")
        print("TRA generado y firmado correctamente.")
        print(f"Servicio usado para la prueba: {service}")
        print(f"Longitud CMS Base64: {len(cms_base64)} caracteres")

    def _get_cache_path(self, service: str) -> Path:
        """
        Devuelve la ruta de cache para un servicio y ambiente.

        Ejemplo:
        cache/wsaa_ta_prod_wscpe.json
        cache/wsaa_ta_prod_wslpg.json

        Esto evita que un Ticket de Acceso de un servicio pise al de otro.
        """

        safe_service = service.lower().strip()
        file_name = f"wsaa_ta_{self.environment}_{safe_service}.json"

        return self.base_cache_path.parent / file_name
    
def main():
    """
    Permite ejecutar este modulo desde PowerShell.

    Ejemplos:

    Prueba offline:
        python -m src.wsaa --service dummy --offline

    Prueba real contra WSAA:
        python -m src.wsaa --service NOMBRE_DEL_SERVICIO
    """

    parser = argparse.ArgumentParser(
        description="Cliente WSAA AFIP/ARCA"
    )

    parser.add_argument(
        "--service",
        required=True,
        help="Nombre tecnico del Web Service de Negocio",
    )

    parser.add_argument(
        "--offline",
        action="store_true",
        help="Solo genera y firma TRA. No llama a WSAA.",
    )

    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Ignora cache y pide un nuevo TA.",
    )

    args = parser.parse_args()

    client = WSAAClient()

    if args.offline:
        client.offline_sign_test(args.service)
        return

    ta = client.get_ta(
        service=args.service,
        use_cache=not args.no_cache,
    )

    print("\nTA obtenido correctamente.")
    print(f"Servicio: {ta.service}")
    print(f"Ambiente: {ta.environment}")
    print(f"Generado: {ta.generation_time}")
    print(f"Vence: {ta.expiration_time}")
    print("\nToken y Sign no se imprimen por seguridad.")


if __name__ == "__main__":
    main()