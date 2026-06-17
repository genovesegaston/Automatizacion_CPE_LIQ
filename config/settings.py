"""
Modulo de configuracion del proyecto.

Centraliza la lectura de variables desde .env.
No se deben guardar claves, certificados ni secretos directamente en este archivo.
"""

import os
from dotenv import load_dotenv


# Carga las variables definidas en el archivo .env
load_dotenv()


# ============================================================
# CONFIGURACION GENERAL
# ============================================================

AFIP_ENV = os.getenv("AFIP_ENV", "prod").lower()
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")


# ============================================================
# CUIT REPRESENTADA
# ============================================================

AFIP_CUIT = os.getenv("AFIP_CUIT")


# ============================================================
# CERTIFICADO Y CLAVE PRIVADA AFIP
# ============================================================

AFIP_CERT_PATH = os.getenv("AFIP_CERT_PATH")
AFIP_KEY_PATH = os.getenv("AFIP_KEY_PATH")
AFIP_KEY_PASSPHRASE = os.getenv("AFIP_KEY_PASSPHRASE") or None


# ============================================================
# WSAA
# ============================================================

AFIP_WSAA_WSDL_PROD = os.getenv(
    "AFIP_WSAA_WSDL_PROD",
    "https://wsaa.afip.gov.ar/ws/services/LoginCms?WSDL",
)

AFIP_WSAA_WSDL_HOMO = os.getenv(
    "AFIP_WSAA_WSDL_HOMO",
    "https://wsaahomo.afip.gov.ar/ws/services/LoginCms?WSDL",
)

AFIP_TA_CACHE_PATH = os.getenv(
    "AFIP_TA_CACHE_PATH",
    "cache/wsaa_ta.json",
)


# ============================================================
# WSN - CARTA DE PORTE ELECTRONICA
# ============================================================

AFIP_WSCPE_WSDL_PROD = os.getenv(
    "AFIP_WSCPE_WSDL_PROD",
    "https://cpea-ws.afip.gob.ar/wscpe/services/soap?wsdl",
)

AFIP_WSCPE_WSDL_HOMO = os.getenv(
    "AFIP_WSCPE_WSDL_HOMO",
    "https://cpea-ws-qaext.afip.gob.ar/wscpe/services/soap?wsdl",
)


# ============================================================
# WSN - LIQUIDACION Y CERTIFICACION DE GRANOS
# ============================================================

AFIP_WSLPG_WSDL_PROD = os.getenv(
    "AFIP_WSLPG_WSDL_PROD",
    "https://serviciosjava.afip.gob.ar/wslpg/LpgService?wsdl",
)

AFIP_WSLPG_WSDL_HOMO = os.getenv(
    "AFIP_WSLPG_WSDL_HOMO",
    "https://fwshomo.afip.gob.ar/wslpg/LpgService?wsdl",
)


# ============================================================
# TIMEOUTS
# ============================================================

AFIP_REQUEST_TIMEOUT_SECONDS = int(
    os.getenv("AFIP_REQUEST_TIMEOUT_SECONDS", "60")
)


# ============================================================
# GOOGLE SHEETS
# ============================================================

GOOGLE_SERVICE_ACCOUNT_PATH = os.getenv("GOOGLE_SERVICE_ACCOUNT_PATH")
GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID")


# ============================================================
# NOTIFICACIONES
# ============================================================

GOOGLE_CHAT_WEBHOOK_URL = os.getenv("GOOGLE_CHAT_WEBHOOK_URL")
ALERT_EMAILS = os.getenv("ALERT_EMAILS")

# ============================================================
# PADRON PARA RAZONES SOCIALES POR CUIT
# ============================================================

AFIP_PADRON_A13_WSDL_PROD = os.getenv(
    "AFIP_PADRON_A13_WSDL_PROD",
    "https://aws.afip.gov.ar/sr-padron/webservices/personaServiceA13?WSDL",
)

AFIP_PADRON_A13_WSDL_HOMO = os.getenv(
    "AFIP_PADRON_A13_WSDL_HOMO",
    "https://awshomo.afip.gov.ar/sr-padron/webservices/personaServiceA13?WSDL",
)