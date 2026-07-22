"""Cliente WSAA (autenticacion AFIP/ARCA).

Responsabilidades:
- Generar el TRA (Login Ticket Request).
- Firmar el TRA con certificado X.509 y clave privada (via OpenSSL).
- Enviar el CMS firmado al WSAA mediante loginCms.
- Recibir y parsear el TA (Ticket de Acceso).
- Cachear token/sign por servicio mientras este vigente.

Es generico: sirve para pedir un TA para cualquier Web Service de Negocio
(WSCPE, WSLPG, ws_sr_padron_a13, ...) siempre que el certificado este
autorizado para ese servicio. A diferencia de la version original, no lee
configuracion global: recibe certificado/clave/cache/ambiente explicitos,
para poder tener un cliente distinto por perfil/empresa.
"""

from __future__ import annotations

import base64
import json
import logging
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

logger = logging.getLogger(__name__)


@dataclass
class TicketAcceso:
    token: str
    sign: str
    generation_time: str
    expiration_time: str
    service: str
    environment: str


class WSAAClient:
    """Cliente WSAA para obtener Token/Sign de AFIP/ARCA."""

    def __init__(
        self,
        cert_path: str | Path,
        key_path: str | Path,
        cache_dir: str | Path,
        environment: str = "prod",
        key_passphrase: str = "",
        wsdl_url: Optional[str] = None,
    ):
        if environment not in ("prod", "homo"):
            raise ValueError(f"environment debe ser 'prod' o 'homo'. Valor recibido: {environment}")

        self.environment = environment
        self.cert_path = Path(cert_path)
        self.key_path = Path(key_path)
        self.cache_dir = Path(cache_dir)
        self.key_passphrase = key_passphrase

        if wsdl_url is None:
            from afip_arca_sync.config import defaults

            wsdl_url = defaults.AFIP_WSAA_WSDL[environment]
        self.wsdl_url = wsdl_url

        self._validate_local_files()

    def _validate_local_files(self) -> None:
        if not self.cert_path.exists():
            raise FileNotFoundError(f"No se encontro el certificado AFIP: {self.cert_path}")

        if not self.key_path.exists():
            raise FileNotFoundError(f"No se encontro la clave privada AFIP: {self.key_path}")

        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _format_datetime(dt: datetime) -> str:
        return dt.replace(microsecond=0).isoformat()

    @staticmethod
    def _parse_datetime(value: str) -> datetime:
        return datetime.fromisoformat(value)

    def create_tra_xml(self, service: str) -> str:
        """Genera el XML del Login Ticket Request (TRA).

        Se resta un margen de 10 minutos a generationTime para tolerar
        pequenas diferencias de reloj entre esta PC y WSAA.
        """

        now = datetime.now(timezone.utc)
        generation_time = now - timedelta(minutes=10)
        expiration_time = now + timedelta(hours=12)
        unique_id = int(time.time())

        return f"""<?xml version="1.0" encoding="UTF-8"?>
<loginTicketRequest version="1.0">
    <header>
        <uniqueId>{unique_id}</uniqueId>
        <generationTime>{self._format_datetime(generation_time)}</generationTime>
        <expirationTime>{self._format_datetime(expiration_time)}</expirationTime>
    </header>
    <service>{service}</service>
</loginTicketRequest>
"""

    def sign_tra(self, tra_xml: str) -> str:
        """Firma el TRA con OpenSSL (smime/PKCS#7) y devuelve el CMS en Base64."""

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            tra_path = tmp_path / "LoginTicketRequest.xml"
            cms_path = tmp_path / "LoginTicketRequest.cms"

            tra_path.write_text(tra_xml, encoding="utf-8")

            command = [
                "openssl", "smime", "-sign",
                "-in", str(tra_path),
                "-signer", str(self.cert_path),
                "-inkey", str(self.key_path),
                "-out", str(cms_path),
                "-outform", "DER",
                "-nodetach",
            ]

            if self.key_passphrase:
                command.extend(["-passin", f"pass:{self.key_passphrase}"])

            logger.info("Firmando TRA con OpenSSL")

            result = subprocess.run(command, capture_output=True, text=True, check=False)

            if result.returncode != 0:
                raise RuntimeError(
                    f"Error al firmar el TRA con OpenSSL.\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}"
                )

            cms_bytes = cms_path.read_bytes()
            return base64.b64encode(cms_bytes).decode("ascii")

    def call_login_cms(self, cms_base64: str, retries: int = 2, retry_delay_seconds: float = 3.0) -> str:
        """Invoca loginCms contra WSAA, con un par de reintentos ante errores de red."""

        logger.info("Conectando con WSAA: %s", self.wsdl_url)

        last_error: Optional[Exception] = None
        for attempt in range(1, retries + 2):
            try:
                client = Client(wsdl=self.wsdl_url)
                return client.service.loginCms(cms_base64)
            except Fault as exc:
                raise RuntimeError(f"WSAA devolvio un error SOAP: {exc}") from exc
            except Exception as exc:  # noqa: BLE001 - errores de red/transporte variados
                last_error = exc
                if attempt <= retries:
                    logger.warning(
                        "Fallo intento %s/%s contra WSAA (%s). Reintentando en %ss.",
                        attempt, retries + 1, exc, retry_delay_seconds,
                    )
                    time.sleep(retry_delay_seconds)

        raise RuntimeError(f"No se pudo invocar loginCms contra WSAA: {last_error}") from last_error

    def parse_login_ticket_response(self, response_xml: str, service: str) -> TicketAcceso:
        root = ET.fromstring(response_xml.encode("utf-8"))

        nodes = {
            "generationTime": root.find(".//generationTime"),
            "expirationTime": root.find(".//expirationTime"),
            "token": root.find(".//token"),
            "sign": root.find(".//sign"),
        }

        missing = [name for name, node in nodes.items() if node is None or not node.text]
        if missing:
            raise ValueError(f"La respuesta WSAA no contiene todos los campos esperados. Faltan: {missing}")

        return TicketAcceso(
            token=nodes["token"].text,
            sign=nodes["sign"].text,
            generation_time=nodes["generationTime"].text,
            expiration_time=nodes["expirationTime"].text,
            service=service,
            environment=self.environment,
        )

    def _get_cache_path(self, service: str) -> Path:
        safe_service = service.lower().strip()
        return self.cache_dir / f"wsaa_ta_{self.environment}_{safe_service}.json"

    def _load_cached_ta(self, service: str) -> Optional[TicketAcceso]:
        """Reutiliza el TA cacheado si es del mismo ambiente/servicio y no vence en <5 min."""

        cache_path = self._get_cache_path(service)
        if not cache_path.exists():
            return None

        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))

            if data.get("environment") != self.environment or data.get("service") != service:
                return None

            expiration_time = self._parse_datetime(data["expiration_time"])
            now = datetime.now(expiration_time.tzinfo or timezone.utc)
            if expiration_time <= now + timedelta(minutes=5):
                logger.info("TA cacheado vencido o proximo a vencer para %s", service)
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
        except Exception as exc:  # noqa: BLE001 - cache corrupto/incompleto no debe frenar el flujo
            logger.warning("No se pudo leer TA cacheado. Se pedira uno nuevo. Error: %s", exc)
            return None

    def _save_ta_to_cache(self, ta: TicketAcceso) -> None:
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
        cache_path.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
        logger.info("TA guardado en cache: %s", cache_path)

    def get_ta(self, service: str, use_cache: bool = True) -> TicketAcceso:
        """Obtiene un Ticket de Acceso, reutilizando cache vigente si existe."""

        if use_cache:
            cached_ta = self._load_cached_ta(service)
            if cached_ta:
                return cached_ta

        logger.info("Solicitando nuevo TA para servicio: %s", service)

        tra_xml = self.create_tra_xml(service)
        cms_base64 = self.sign_tra(tra_xml)
        response_xml = self.call_login_cms(cms_base64)

        ta = self.parse_login_ticket_response(response_xml=response_xml, service=service)
        self._save_ta_to_cache(ta)

        logger.info("TA obtenido correctamente. Servicio=%s | Vencimiento=%s", service, ta.expiration_time)
        return ta

    def offline_sign_test(self, service: str) -> str:
        """Genera y firma un TRA sin llamar a WSAA (valida cert/clave/OpenSSL)."""

        tra_xml = self.create_tra_xml(service)
        cms_base64 = self.sign_tra(tra_xml)
        logger.info("Prueba offline OK. CMS Base64 de %s caracteres.", len(cms_base64))
        return cms_base64
