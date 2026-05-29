"""
Modulo de conexion y administracion de Google Sheets.

Responsabilidades:
- Autenticacion mediante Service Account.
- Lectura de rangos.
- Escritura de filas.
- Creacion de hojas faltantes.
- Inicializacion de estructura operativa del proyecto AFIP -> Google Sheets.

Este modulo prepara las hojas:
- CP
- LPG
- LSG
- LOG
- CONTROL
- CONFIG
"""

import argparse
import json
import uuid
from datetime import datetime
from typing import Any, Dict, List

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config.settings import (
    GOOGLE_SERVICE_ACCOUNT_PATH,
    GOOGLE_SHEET_ID,
)
from src.logger import setup_logger


logger = setup_logger()


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets"
]


# ============================================================
# ENCABEZADOS OPERATIVOS INICIALES
# ============================================================

SHEET_HEADERS = {
    "CP": [
        "CTG",
        "FECHA_EMISION",
        "ESTADO",
        "PESO_BRUTO",
        "PESO_TARA",
        "PESO_NETO",
        "FECHA_DESCARGA",
        "DESVIO",
        "FECHA_SYNC",
        "RAW_JSON",
    ],
    "LPG": [
        "COE",
        "FECHA_EMISION",
        "ESTADO",
        "TIPO_LIQUIDACION",
        "CUIT_EMISOR",
        "CUIT_RECEPTOR",
        "GRANO",
        "KG",
        "IMPORTE_TOTAL",
        "FECHA_SYNC",
        "RAW_JSON",
    ],
    "LSG": [
        "COE",
        "FECHA_EMISION",
        "ESTADO",
        "TIPO_LIQUIDACION",
        "CUIT_EMISOR",
        "CUIT_RECEPTOR",
        "GRANO",
        "KG",
        "IMPORTE_TOTAL",
        "FECHA_SYNC",
        "RAW_JSON",
    ],
    "LOG": [
        "RUN_ID",
        "FECHA_HORA_INICIO",
        "FECHA_HORA_FIN",
        "MODULO",
        "ESTADO",
        "INSERTADOS",
        "ACTUALIZADOS",
        "ERRORES",
        "MENSAJE",
    ],
    "CONTROL": [
        "PARAMETRO",
        "VALOR",
        "DESCRIPCION",
        "FECHA_ACTUALIZACION",
    ],
    "CONFIG": [
        "CLAVE",
        "VALOR",
        "DESCRIPCION",
        "ACTIVO",
    ],
}


CONTROL_INITIAL_ROWS = [
    [
        "VENTANA_DIAS_REPROCESO",
        "2",
        "Cantidad de dias hacia atras desde la ultima fecha de emision detectada en cada hoja.",
        "",
    ],
    [
        "EJECUCIONES_DIARIAS",
        "06:00;12:00",
        "Horarios previstos de ejecucion automatica del proceso.",
        "",
    ],
    [
        "REINTENTOS_MAXIMOS",
        "2",
        "Cantidad maxima de reintentos ante fallas de AFIP/ARCA, Sheets o conectividad.",
        "",
    ],
]


CONFIG_INITIAL_ROWS = [
    [
        "AFIP_ENV",
        "prod",
        "Ambiente AFIP/ARCA utilizado por el sistema.",
        "SI",
    ],
    [
        "SERVICIO_CPE",
        "wscpe",
        "Servicio tecnico WSAA para Carta de Porte Electronica.",
        "SI",
    ],
    [
        "SERVICIO_LPG_LSG",
        "wslpg",
        "Servicio tecnico WSAA para Liquidacion y Certificacion de Granos.",
        "SI",
    ],
]


class GoogleSheetsClient:
    """
    Cliente principal para operar con Google Sheets API.
    """

    def __init__(self):
        """
        Inicializa conexion autenticada con Google Sheets API.
        """

        if not GOOGLE_SERVICE_ACCOUNT_PATH:
            raise ValueError(
                "GOOGLE_SERVICE_ACCOUNT_PATH no esta configurado en .env"
            )

        if not GOOGLE_SHEET_ID:
            raise ValueError(
                "GOOGLE_SHEET_ID no esta configurado en .env"
            )

        credentials = Credentials.from_service_account_file(
            GOOGLE_SERVICE_ACCOUNT_PATH,
            scopes=SCOPES,
        )

        self.service = build(
            "sheets",
            "v4",
            credentials=credentials,
        )

        self.sheet_id = GOOGLE_SHEET_ID

    # ========================================================
    # OPERACIONES BASICAS
    # ========================================================

    def read_range(self, range_name: str) -> List[List[Any]]:
        """
        Lee un rango de celdas.

        Ejemplo:
            CP!A1:C10
        """

        result = self.service.spreadsheets().values().get(
            spreadsheetId=self.sheet_id,
            range=range_name,
        ).execute()

        return result.get("values", [])

    def write_range(self, range_name: str, values: List[List[Any]]) -> Dict[str, Any]:
        """
        Escribe valores en un rango especifico.

        Usa USER_ENTERED para que Google Sheets interprete fechas, numeros y textos.
        """

        body = {
            "values": values
        }

        result = self.service.spreadsheets().values().update(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            body=body,
        ).execute()

        return result

    def append_row(self, range_name: str, row_data: List[Any]) -> Dict[str, Any]:
        """
        Agrega una fila al final de una hoja.
        """

        body = {
            "values": [row_data]
        }

        result = self.service.spreadsheets().values().append(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body=body,
        ).execute()

        return result

    def append_rows(self, range_name: str, rows: List[List[Any]]) -> Dict[str, Any]:
        """
        Agrega multiples filas al final de una hoja.
        """

        if not rows:
            return {}

        body = {
            "values": rows
        }

        result = self.service.spreadsheets().values().append(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body=body,
        ).execute()

        return result

    # ========================================================
    # ADMINISTRACION DE HOJAS
    # ========================================================

    def get_spreadsheet_metadata(self) -> Dict[str, Any]:
        """
        Obtiene metadata del spreadsheet, incluyendo hojas existentes.
        """

        return self.service.spreadsheets().get(
            spreadsheetId=self.sheet_id
        ).execute()

    def get_existing_sheet_names(self) -> List[str]:
        """
        Devuelve la lista de nombres de hojas existentes.
        """

        metadata = self.get_spreadsheet_metadata()

        return [
            sheet["properties"]["title"]
            for sheet in metadata.get("sheets", [])
        ]

    def sheet_exists(self, sheet_name: str) -> bool:
        """
        Indica si una hoja existe dentro del spreadsheet.
        """

        return sheet_name in self.get_existing_sheet_names()

    def create_sheet(self, sheet_name: str) -> None:
        """
        Crea una hoja nueva si no existe.
        """

        if self.sheet_exists(sheet_name):
            logger.info("La hoja ya existe: %s", sheet_name)
            return

        logger.info("Creando hoja: %s", sheet_name)

        requests = [
            {
                "addSheet": {
                    "properties": {
                        "title": sheet_name,
                    }
                }
            }
        ]

        body = {
            "requests": requests
        }

        self.service.spreadsheets().batchUpdate(
            spreadsheetId=self.sheet_id,
            body=body,
        ).execute()

    def ensure_sheets_exist(self, sheet_names: List[str]) -> None:
        """
        Crea todas las hojas requeridas si faltan.
        """

        existing = self.get_existing_sheet_names()

        requests = []

        for sheet_name in sheet_names:
            if sheet_name not in existing:
                logger.info("Programando creacion de hoja: %s", sheet_name)
                requests.append(
                    {
                        "addSheet": {
                            "properties": {
                                "title": sheet_name,
                            }
                        }
                    }
                )
            else:
                logger.info("Hoja existente: %s", sheet_name)

        if not requests:
            logger.info("No hay hojas nuevas para crear.")
            return

        body = {
            "requests": requests
        }

        self.service.spreadsheets().batchUpdate(
            spreadsheetId=self.sheet_id,
            body=body,
        ).execute()

        logger.info("Hojas faltantes creadas correctamente.")

    def get_header_row(self, sheet_name: str) -> List[Any]:
        """
        Lee la fila 1 de una hoja.
        """

        values = self.read_range(f"{sheet_name}!1:1")

        if not values:
            return []

        return values[0]

    def ensure_headers(self, sheet_name: str, headers: List[str]) -> None:
        """
        Escribe encabezados si la fila 1 esta vacia.

        Si la hoja ya tiene encabezados, no los pisa.
        Esto evita eliminar o alterar columnas definidas manualmente.
        """

        current_headers = self.get_header_row(sheet_name)

        if current_headers:
            logger.info(
                "La hoja %s ya tiene encabezados. No se modifican.",
                sheet_name,
            )
            return

        logger.info("Escribiendo encabezados en hoja: %s", sheet_name)

        last_col = self._column_letter(len(headers))
        range_name = f"{sheet_name}!A1:{last_col}1"

        self.write_range(
            range_name=range_name,
            values=[headers],
        )

    def _get_sheet_id_by_name(self, sheet_name: str) -> int:
        """
        Devuelve el ID interno de una hoja por nombre.
        """

        metadata = self.get_spreadsheet_metadata()

        for sheet in metadata.get("sheets", []):
            properties = sheet.get("properties", {})
            if properties.get("title") == sheet_name:
                return properties.get("sheetId")

        raise ValueError(f"No se encontro la hoja: {sheet_name}")

    def freeze_header_row(self, sheet_name: str) -> None:
        """
        Congela la primera fila de una hoja.

        Mejora la lectura operativa de hojas con muchos registros.
        """

        sheet_id = self._get_sheet_id_by_name(sheet_name)

        body = {
            "requests": [
                {
                    "updateSheetProperties": {
                        "properties": {
                            "sheetId": sheet_id,
                            "gridProperties": {
                                "frozenRowCount": 1,
                            },
                        },
                        "fields": "gridProperties.frozenRowCount",
                    }
                }
            ]
        }

        self.service.spreadsheets().batchUpdate(
            spreadsheetId=self.sheet_id,
            body=body,
        ).execute()

    @staticmethod
    def _column_letter(column_number: int) -> str:
        """
        Convierte numero de columna a letra estilo Google Sheets.

        Ejemplos:
            1 -> A
            26 -> Z
            27 -> AA
        """

        result = ""

        while column_number:
            column_number, remainder = divmod(column_number - 1, 26)
            result = chr(65 + remainder) + result

        return result

    # ========================================================
    # LOG Y SETUP
    # ========================================================

    def write_log(
        self,
        modulo: str,
        estado: str,
        mensaje: str,
        insertados: int = 0,
        actualizados: int = 0,
        errores: int = 0,
        run_id: str | None = None,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
    ) -> None:
        """
        Registra una linea en la hoja LOG.
        """

        now = datetime.now().isoformat(timespec="seconds")

        row = [
            run_id or str(uuid.uuid4()),
            fecha_inicio or now,
            fecha_fin or now,
            modulo,
            estado,
            insertados,
            actualizados,
            errores,
            mensaje,
        ]

        self.append_row("LOG!A:I", row)

    def setup_operational_workbook(self) -> None:
        """
        Inicializa la estructura operativa del Google Sheet.

        Acciones:
        1. Crea hojas faltantes.
        2. Escribe encabezados si no existen.
        3. Congela fila de encabezado.
        4. Carga parametros iniciales en CONTROL y CONFIG si estan vacias.
        5. Registra evento en LOG.
        """

        logger.info("Iniciando setup operativo del Google Sheet.")

        required_sheets = list(SHEET_HEADERS.keys())

        self.ensure_sheets_exist(required_sheets)

        for sheet_name, headers in SHEET_HEADERS.items():
            self.ensure_headers(sheet_name, headers)
            self.freeze_header_row(sheet_name)

        self._ensure_initial_rows(
            sheet_name="CONTROL",
            rows=CONTROL_INITIAL_ROWS,
        )

        self._ensure_initial_rows(
            sheet_name="CONFIG",
            rows=CONFIG_INITIAL_ROWS,
        )

        self.write_log(
            modulo="SHEETS_SETUP",
            estado="OK",
            mensaje="Estructura operativa inicializada correctamente.",
        )

        logger.info("Setup operativo finalizado correctamente.")

    def _ensure_initial_rows(self, sheet_name: str, rows: List[List[Any]]) -> None:
        """
        Carga filas iniciales solo si la hoja no tiene datos debajo del encabezado.
        """

        values = self.read_range(f"{sheet_name}!A2:D")

        if values:
            logger.info(
                "La hoja %s ya tiene parametros iniciales. No se agregan.",
                sheet_name,
            )
            return

        now = datetime.now().isoformat(timespec="seconds")

        rows_with_timestamp = []

        for row in rows:
            new_row = list(row)

            # Si la fila tiene al menos 4 columnas, usamos la cuarta como fecha.
            if len(new_row) >= 4:
                new_row[3] = now

            rows_with_timestamp.append(new_row)

        self.append_rows(
            range_name=f"{sheet_name}!A:D",
            rows=rows_with_timestamp,
        )


# ============================================================
# CLI
# ============================================================

def run_setup() -> None:
    """
    Ejecuta inicializacion del Google Sheet desde consola.
    """

    client = GoogleSheetsClient()
    client.setup_operational_workbook()

    print("\nSetup ejecutado correctamente.")
    print("Verificar en Google Sheets las hojas:")
    print("- CP")
    print("- LPG")
    print("- LSG")
    print("- LOG")
    print("- CONTROL")
    print("- CONFIG")


def main():
    """
    Permite ejecutar operaciones desde PowerShell.

    Ejemplo:
        python -m src.sheets --setup
    """

    parser = argparse.ArgumentParser(
        description="Herramientas Google Sheets - Macondo AFIP Sync"
    )

    parser.add_argument(
        "--setup",
        action="store_true",
        help="Crea hojas operativas y encabezados iniciales.",
    )

    args = parser.parse_args()

    if args.setup:
        run_setup()
        return

    parser.print_help()


if __name__ == "__main__":
    main()