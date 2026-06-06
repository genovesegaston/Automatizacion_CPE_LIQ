"""
Inspecciona un HTML descargado desde ARCA / LPG recibidas.

Objetivo:
- Leer el archivo buscarLiquidacionesPendientes.do
- Buscar posibles COE
- Listar formularios, inputs y tablas
- Ayudar a definir el parser real

Uso:
    python scripts/inspect_lpg_html.py "C:\\ruta\\buscarLiquidacionesPendientes.do"
"""

import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup


def read_text(path: Path) -> str:
    """
    Lee el archivo probando codificaciones habituales.
    """

    raw = path.read_bytes()

    for encoding in ("utf-8", "latin-1", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue

    return raw.decode("utf-8", errors="replace")


def find_possible_coes(text: str) -> list[str]:
    """
    Busca posibles COE dentro del HTML.

    Los COE de LPG observados tienen 12 digitos.
    Ajustaremos la regla si detectamos otro formato.
    """

    candidates = re.findall(r"\b\d{11,14}\b", text)

    # Eliminamos duplicados conservando orden
    unique = []
    seen = set()

    for item in candidates:
        if item not in seen:
            seen.add(item)
            unique.append(item)

    return unique


def inspect_forms(soup: BeautifulSoup):
    """
    Imprime formularios e inputs detectados.
    """

    forms = soup.find_all("form")

    print("\nFORMULARIOS DETECTADOS")
    print("======================")

    if not forms:
        print("No se detectaron formularios.")
        return

    for i, form in enumerate(forms, start=1):
        print(f"\nFormulario #{i}")
        print(f"action: {form.get('action')}")
        print(f"method: {form.get('method')}")

        inputs = form.find_all(["input", "select", "textarea"])

        for field in inputs:
            print(
                f"  tag={field.name} | "
                f"name={field.get('name')} | "
                f"type={field.get('type')} | "
                f"value={field.get('value')}"
            )


def inspect_tables(soup: BeautifulSoup):
    """
    Imprime resumen de tablas detectadas.
    """

    tables = soup.find_all("table")

    print("\nTABLAS DETECTADAS")
    print("=================")

    if not tables:
        print("No se detectaron tablas.")
        return

    for i, table in enumerate(tables, start=1):
        rows = table.find_all("tr")
        print(f"\nTabla #{i} | filas={len(rows)}")

        for row in rows[:5]:
            cells = row.find_all(["th", "td"])
            values = [cell.get_text(" ", strip=True) for cell in cells]
            print(" | ".join(values))


def main():
    if len(sys.argv) != 2:
        print("Uso: python scripts/inspect_lpg_html.py RUTA_ARCHIVO")
        sys.exit(1)

    path = Path(sys.argv[1])

    if not path.exists():
        print(f"No existe el archivo: {path}")
        sys.exit(1)

    text = read_text(path)
    soup = BeautifulSoup(text, "html.parser")

    print("Archivo inspeccionado:")
    print(path)
    print(f"Tamaño texto: {len(text)} caracteres")

    coes = find_possible_coes(text)

    print("\nPOSIBLES COE / NUMEROS DETECTADOS")
    print("=================================")

    if not coes:
        print("No se detectaron numeros candidatos.")
    else:
        for item in coes[:100]:
            print(item)

        if len(coes) > 100:
            print(f"... {len(coes) - 100} candidatos adicionales")

    inspect_forms(soup)
    inspect_tables(soup)


if __name__ == "__main__":
    main()