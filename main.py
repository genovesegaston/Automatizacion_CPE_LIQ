from src.logger import setup_logger
from src.sheets import GoogleSheetsClient


def main():

    logger = setup_logger()

    logger.info("Iniciando prueba Google Sheets")

    sheets = GoogleSheetsClient()

    # Leer datos
    data = sheets.read_range("CP!A1:A5")

    logger.info(f"Datos leidos: {data}")

    # Escribir fila de prueba
    sheets.append_row(
        "CP!A:C",
        ["TEST", "Macondo", "Conexion OK"]
    )

    logger.info("Fila de prueba insertada correctamente")


if __name__ == "__main__":
    main()