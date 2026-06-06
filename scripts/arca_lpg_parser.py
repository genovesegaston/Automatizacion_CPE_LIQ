"""
Parser de HTML de ARCA - Liquidaciones Primarias Recibidas.

Objetivo:
- Leer el HTML devuelto por buscarLiquidacionesPendientes.do.
- Extraer liquidaciones recibidas.
- Obtener COE para luego consultar WSLPG por COE.

Este modulo NO se conecta a ARCA.
Solo parsea HTML ya descargado o recibido por otro modulo.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any
import json
import re

from bs4 import BeautifulSoup


@dataclass
class LpgRecibidaResumen:
    """
    Representa una fila de la tabla de liquidaciones primarias recibidas.
    """

    fecha_emision: str
    coe: str
    cuit_emisor: str
    sistema: str
    tipo_operacion: str
    denominacion: str
    estado: str
    sujeto_emisor: str
    liq_codigo: str | None = None
    raw: dict[str, Any] | None = None


def read_html_file(path: str | Path) -> str:
    """
    Lee un archivo HTML probando codificaciones habituales.

    ARCA/AFIP suele devolver pantallas antiguas en iso-8859-1.
    """

    path = Path(path)
    raw = path.read_bytes()

    for encoding in ("utf-8", "iso-8859-1", "latin-1", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue

    return raw.decode("utf-8", errors="replace")


def extract_liq_codigo_from_row(row) -> str | None:
    """
    Extrae liqCodigo desde el link PDF de la fila, si existe.

    Ejemplo observado:
        pd.jsp?liqCodigo=45870878&action=generarReporte.do?liqCodigo=45870878
    """

    html = str(row)

    match = re.search(r"liqCodigo=(\d+)", html)

    if not match:
        return None

    return match.group(1)


def parse_lpg_recibidas_html(html: str) -> list[LpgRecibidaResumen]:
    """
    Extrae liquidaciones recibidas desde el HTML de ARCA.

    Busca la tabla cuyo encabezado contiene:
    - Fecha Emisión
    - Coe
    - Cuit emisor
    - Sistema
    - Tipo operación
    - Denominación
    - Estado
    - Sujeto emisor
    - Acción
    """

    soup = BeautifulSoup(html, "html.parser")

    results: list[LpgRecibidaResumen] = []

    tables = soup.find_all("table")

    for table in tables:
        rows = table.find_all("tr")

        if not rows:
            continue

        header_cells = rows[0].find_all(["th", "td"])
        headers = [cell.get_text(" ", strip=True).lower() for cell in header_cells]

        # Identificamos la tabla correcta por encabezados.
        if not (
            any("fecha emisión" in h or "fecha emision" in h for h in headers)
            and any("coe" in h for h in headers)
            and any("cuit emisor" in h for h in headers)
        ):
            continue

        for row in rows[1:]:
            cells = row.find_all("td")
            values = [cell.get_text(" ", strip=True) for cell in cells]

            # La tabla observada tiene al menos 9 columnas útiles.
            if len(values) < 9:
                continue

            fecha_emision = values[0]
            coe = values[1]
            cuit_emisor = values[2]
            sistema = values[3]
            tipo_operacion = values[4]
            denominacion = values[5]
            estado = values[6]
            sujeto_emisor = values[7]

            # Validación mínima: COE numérico largo.
            if not re.fullmatch(r"\d{10,14}", coe):
                continue

            liq_codigo = extract_liq_codigo_from_row(row)

            results.append(
                LpgRecibidaResumen(
                    fecha_emision=fecha_emision,
                    coe=coe,
                    cuit_emisor=cuit_emisor,
                    sistema=sistema,
                    tipo_operacion=tipo_operacion,
                    denominacion=denominacion,
                    estado=estado,
                    sujeto_emisor=sujeto_emisor,
                    liq_codigo=liq_codigo,
                    raw={
                        "values": values,
                    },
                )
            )

    return results


def parse_lpg_recibidas_file(path: str | Path) -> list[LpgRecibidaResumen]:
    """
    Lee y parsea un archivo HTML de liquidaciones recibidas.
    """

    html = read_html_file(path)
    return parse_lpg_recibidas_html(html)


def to_dicts(items: list[LpgRecibidaResumen]) -> list[dict[str, Any]]:
    """
    Convierte dataclasses a dict para JSON/log.
    """

    return [asdict(item) for item in items]


def main():
    """
    CLI de prueba.

    Uso:
        python -m src.arca_lpg_parser "ruta\\html_lpg_arca.txt"
    """

    import argparse

    parser = argparse.ArgumentParser(
        description="Parser HTML ARCA LPG recibidas"
    )

    parser.add_argument(
        "html_path",
        help="Ruta del archivo HTML descargado desde ARCA.",
    )

    args = parser.parse_args()

    items = parse_lpg_recibidas_file(args.html_path)

    print(f"Liquidaciones detectadas: {len(items)}")

    print(json.dumps(to_dicts(items), indent=4, ensure_ascii=False))


if __name__ == "__main__":
    main()