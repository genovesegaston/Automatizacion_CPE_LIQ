"""
Cliente web ARCA LPG - consulta de Liquidaciones Primarias Recibidas.

Modo:
1. Usa headers equivalentes a Chrome.
2. Usa COOKIE cruda desde variable ARCA_LPG_COOKIE_HEADER.
3. Hace GET inicial para obtener HTTP_SAVED_ID vigente.
4. Hace POST a buscarLiquidacionesPendientes.do.
5. Guarda HTML resultante para parser/sync.

No guardar cookies reales en GitHub.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional
import os
import re
import requests


class ArcaWebLpgError(Exception):
    pass


BASE_URL = "https://serviciosjava2.afip.gob.ar/lpg/jsp"
ENDPOINT = f"{BASE_URL}/buscarLiquidacionesPendientes.do"


def save_html(html: str, output_path: str | Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8", errors="replace")
    return output_path


def build_headers(cookie_header: str) -> dict[str, str]:
    """
    Headers equivalentes a los capturados desde Chrome DevTools.
    """

    return {
        "accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/avif,image/webp,image/apng,*/*;q=0.8,"
            "application/signed-exchange;v=b3;q=0.7"
        ),
        "accept-encoding": "gzip, deflate, br, zstd",
        "accept-language": "es-ES,es;q=0.9",
        "cache-control": "no-cache",
        "content-type": "application/x-www-form-urlencoded",
        "cookie": cookie_header,
        "origin": "https://serviciosjava2.afip.gob.ar",
        "pragma": "no-cache",
        "referer": ENDPOINT,
        "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest": "document",
        "sec-fetch-mode": "navigate",
        "sec-fetch-site": "same-origin",
        "sec-fetch-user": "?1",
        "upgrade-insecure-requests": "1",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/149.0.0.0 Safari/537.36"
        ),
    }


def extract_http_saved_id(html: str) -> str:
    """
    Extrae HTTP_SAVED_ID vigente desde el HTML.
    """

    patterns = [
        r'name=["\']HTTP_SAVED_ID["\']\s+value=["\']([^"\']+)["\']',
        r'value=["\']([^"\']+)["\']\s+name=["\']HTTP_SAVED_ID["\']',
    ]

    for pattern in patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE)
        if match:
            return match.group(1)

    raise ArcaWebLpgError("No se pudo extraer HTTP_SAVED_ID desde el HTML inicial.")


def validate_lpg_html(html: str) -> None:
    """
    Valida que el HTML recibido corresponda a la pantalla LPG.
    """

    html_lower = html.lower()

    if "login" in html_lower and "clave fiscal" in html_lower:
        raise ArcaWebLpgError("La respuesta parece pantalla de login. Sesion vencida o cookie invalida.")

    if (
        "consulta liquidaciones recibidas" not in html_lower
        and "liquidación primaria de granos" not in html_lower
        and "liquidacion primaria de granos" not in html_lower
    ):
        raise ArcaWebLpgError("La respuesta no parece corresponder a LPG recibidas.")


def obtener_html_lpg_recibidas(
    fecha_desde: str,
    fecha_hasta: str,
    output_path: str | Path,
    coe: Optional[str] = None,
    cuit_emisor: Optional[str] = None,
) -> Path:
    """
    Obtiene HTML de liquidaciones recibidas por rango de fechas.

    Version POST directo:
    - No ejecuta GET previo porque ARCA responde 403 al GET.
    - Usa HTTP_SAVED_ID vigente desde variable ARCA_LPG_HTTP_SAVED_ID.
    - Usa cookie completa desde variable ARCA_LPG_COOKIE_HEADER.
    """

    cookie_header = os.getenv("ARCA_LPG_COOKIE_HEADER", "").strip()
    http_saved_id = os.getenv("ARCA_LPG_HTTP_SAVED_ID", "").strip()

    if not cookie_header:
        raise ArcaWebLpgError(
            "Falta variable ARCA_LPG_COOKIE_HEADER con la cookie completa del navegador."
        )

    if not http_saved_id:
        raise ArcaWebLpgError(
            "Falta variable ARCA_LPG_HTTP_SAVED_ID con el HTTP_SAVED_ID vigente."
        )

    session = requests.Session()

    headers = build_headers(cookie_header)

    # Evitamos zstd porque requests/urllib3 puede generar diferencias con Chrome.
    headers["accept-encoding"] = "gzip, deflate, br"

    session.headers.update(headers)

    payload = {
        "HTTP_SAVED_ID": http_saved_id,
        "fechaStr": fecha_desde,
        "fechaHastaStr": fecha_hasta,
        "codOperacionStr": coe or "",
        "cuitStr": cuit_emisor or "",
    }

    print("POST consulta LPG recibidas...")
    print(f"Endpoint: {ENDPOINT}")
    print(f"HTTP_SAVED_ID usado: {http_saved_id}")

    post_response = session.post(
        ENDPOINT,
        data=payload,
        timeout=60,
        allow_redirects=True,
    )

    post_response.encoding = "iso-8859-1"
    post_html = post_response.text

    save_html(post_html, "data/debug_lpg_post_response.html")

    print(f"POST status: {post_response.status_code}")
    print(f"POST URL final: {post_response.url}")
    print("Primeros 500 caracteres:")
    print(post_html[:500])

    post_response.raise_for_status()
    validate_lpg_html(post_html)

    output_path = save_html(post_html, output_path)

    print("Consulta web LPG ejecutada correctamente.")
    print(f"HTML guardado en: {output_path}")

    return output_path


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Consulta web ARCA LPG recibidas")

    parser.add_argument("--fecha-desde", required=True, help="Fecha desde dd/mm/yyyy")
    parser.add_argument("--fecha-hasta", required=True, help="Fecha hasta dd/mm/yyyy")
    parser.add_argument("--coe", default="", help="COE especifico opcional")
    parser.add_argument("--cuit-emisor", default="", help="CUIT emisor opcional")
    parser.add_argument("--output", default="data/html_lpg_auto.html", help="Ruta de salida HTML")

    args = parser.parse_args()

    obtener_html_lpg_recibidas(
        fecha_desde=args.fecha_desde,
        fecha_hasta=args.fecha_hasta,
        output_path=args.output,
        coe=args.coe,
        cuit_emisor=args.cuit_emisor,
    )


if __name__ == "__main__":
    main()