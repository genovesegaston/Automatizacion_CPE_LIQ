"""
Valida la existencia de los archivos necesarios para autenticacion AFIP WSAA.
"""

from pathlib import Path
from config.settings import AFIP_CERT_PATH, AFIP_KEY_PATH


def check_afip_credentials():
    cert_path = Path(AFIP_CERT_PATH)
    key_path = Path(AFIP_KEY_PATH)

    if not cert_path.exists():
        raise FileNotFoundError(f"No se encontro el certificado AFIP: {cert_path}")

    if not key_path.exists():
        raise FileNotFoundError(f"No se encontro la clave privada AFIP: {key_path}")

    print("Credenciales AFIP encontradas correctamente.")
    print(f"Certificado: {cert_path}")
    print(f"Clave privada: {key_path}")


if __name__ == "__main__":
    check_afip_credentials()