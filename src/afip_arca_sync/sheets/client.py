"""Cliente de Google Sheets (autenticacion via Service Account).

A diferencia de la version original, no lee `GOOGLE_SERVICE_ACCOUNT_PATH` ni
`GOOGLE_SHEET_ID` de variables de entorno globales: se construye explicitamente
con la ruta del service account y el ID de la hoja (normalmente los del
perfil activo), para poder tener un cliente distinto por empresa.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from afip_arca_sync.sheets.schema import CONFIG_INITIAL_ROWS, CONTROL_INITIAL_ROWS, SHEET_HEADERS

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


class GoogleSheetsClient:
    """Cliente para leer/escribir un Google Sheet especifico via Service Account."""

    def __init__(self, service_account_path: str, sheet_id: str):
        if not service_account_path:
            raise ValueError("Falta la ruta del service account de Google.")

        if not sheet_id:
            raise ValueError("Falta el ID de la hoja de calculo de Google.")

        credentials = Credentials.from_service_account_file(service_account_path, scopes=SCOPES)
        self.service = build("sheets", "v4", credentials=credentials)
        self.sheet_id = sheet_id

    # -- operaciones basicas ------------------------------------------------
    def read_range(self, range_name: str, unformatted: bool = False, serial_dates: bool = False) -> List[List[Any]]:
        """Lee un rango de celdas, ej. "CP!A1:C10".

        Con `unformatted=True` los numeros llegan como numeros (sin separadores
        de miles del locale de la hoja) y las fechas como texto formateado.
        Con `serial_dates=True` (junto con `unformatted`) las fechas llegan
        como numero de serie (dias desde 30/12/1899, la hora como fraccion).
        """

        request: Dict[str, Any] = {"spreadsheetId": self.sheet_id, "range": range_name}
        if unformatted:
            request["valueRenderOption"] = "UNFORMATTED_VALUE"
            request["dateTimeRenderOption"] = "SERIAL_NUMBER" if serial_dates else "FORMATTED_STRING"

        result = self.service.spreadsheets().values().get(**request).execute()
        return result.get("values", [])

    def write_range(self, range_name: str, values: List[List[Any]]) -> Dict[str, Any]:
        """Escribe valores en un rango (USER_ENTERED para interpretar fechas/numeros)."""

        return self.service.spreadsheets().values().update(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            body={"values": values},
        ).execute()

    def append_row(self, range_name: str, row_data: List[Any]) -> Dict[str, Any]:
        return self.append_rows(range_name, [row_data])

    def append_rows(self, range_name: str, rows: List[List[Any]]) -> Dict[str, Any]:
        if not rows:
            return {}

        return self.service.spreadsheets().values().append(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": rows},
        ).execute()

    def clear_range(self, range_name: str) -> Dict[str, Any]:
        return self.service.spreadsheets().values().clear(
            spreadsheetId=self.sheet_id, range=range_name, body={}
        ).execute()

    def batch_update_values(self, update_requests: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Actualiza multiples rangos en una sola llamada batch.

        Cada item: {"range": "CP!A2:J2", "values": [[...]]}
        """

        if not update_requests:
            return {}

        body = {"valueInputOption": "USER_ENTERED", "data": update_requests}
        return self.service.spreadsheets().values().batchUpdate(spreadsheetId=self.sheet_id, body=body).execute()

    def read_sheet_as_dicts(self, sheet_name: str, unformatted: bool = False) -> List[Dict[str, Any]]:
        """Lee una hoja completa como lista de dicts (fila 1 = encabezados)."""

        values = self.read_range(f"{sheet_name}!A:ZZ", unformatted=unformatted)
        if not values:
            return []

        headers = [str(header).strip() for header in values[0]]
        rows: List[Dict[str, Any]] = []

        for raw_row in values[1:]:
            row_dict = {header: (raw_row[index] if index < len(raw_row) else "") for index, header in enumerate(headers)}
            if any(str(value).strip() for value in row_dict.values()):
                rows.append(row_dict)

        return rows

    def replace_sheet_values(self, sheet_name: str, headers: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Reemplaza el contenido completo de una hoja (no la elimina, solo limpia y reescribe)."""

        self.ensure_sheet_exists(sheet_name)

        values: List[List[Any]] = [headers]
        for row in rows:
            values.append([row.get(header, "") for header in headers])

        self.clear_range(f"{sheet_name}!A:ZZ")
        return self.write_range(f"{sheet_name}!A1", values)

    # -- administracion de hojas --------------------------------------------
    def get_spreadsheet_metadata(self) -> Dict[str, Any]:
        return self.service.spreadsheets().get(spreadsheetId=self.sheet_id).execute()

    def get_existing_sheet_names(self) -> List[str]:
        metadata = self.get_spreadsheet_metadata()
        return [sheet["properties"]["title"] for sheet in metadata.get("sheets", [])]

    def sheet_exists(self, sheet_name: str) -> bool:
        target = str(sheet_name).strip().lower()
        return target in {name.strip().lower() for name in self.get_existing_sheet_names()}

    def ensure_sheet_exists(self, sheet_name: str) -> None:
        """Crea la hoja si no existe (comparacion tolerante a mayusculas/espacios)."""

        target_name = str(sheet_name).strip()

        if self.sheet_exists(target_name):
            return

        request_body = {"requests": [{"addSheet": {"properties": {"title": target_name}}}]}

        try:
            self.service.spreadsheets().batchUpdate(spreadsheetId=self.sheet_id, body=request_body).execute()
            logger.info("Hoja creada en Google Sheets: %s", target_name)
        except HttpError as exc:
            message = str(exc)
            if "already exists" in message or "A sheet with the name" in message:
                logger.info("La hoja ya existe en Google Sheets: %s", target_name)
                return
            raise

    def get_header_row(self, sheet_name: str) -> List[Any]:
        values = self.read_range(f"{sheet_name}!1:1")
        return values[0] if values else []

    def ensure_headers(self, sheet_name: str, headers: List[str]) -> None:
        """Escribe encabezados solo si la fila 1 esta vacia (no pisa columnas manuales)."""

        if self.get_header_row(sheet_name):
            logger.info("La hoja %s ya tiene encabezados. No se modifican.", sheet_name)
            return

        last_col = self._column_letter(len(headers))
        self.write_range(f"{sheet_name}!A1:{last_col}1", [headers])

    def _get_sheet_properties(self, sheet_name: str) -> Dict[str, Any]:
        """Propiedades de la hoja: titulo exacto o, si no hay, igual sin mayusculas/espacios
        (mismo criterio que `ensure_sheet_exists`)."""

        all_properties = [sheet.get("properties", {}) for sheet in self.get_spreadsheet_metadata().get("sheets", [])]
        target = str(sheet_name).strip().lower()

        for properties in all_properties:
            if properties.get("title") == sheet_name:
                return properties
        for properties in all_properties:
            if str(properties.get("title", "")).strip().lower() == target:
                return properties
        raise ValueError(f"No se encontro la hoja: {sheet_name}")

    def _get_sheet_id_by_name(self, sheet_name: str) -> int:
        return self._get_sheet_properties(sheet_name).get("sheetId")

    def ensure_grid_size(self, sheet_name: str, min_rows: int, min_cols: int) -> None:
        """Agranda la grilla de la hoja hasta `min_rows` x `min_cols` (nunca la achica).

        Una escritura (values.update) que arranca fuera de la grilla falla con
        "exceeds grid limits": por ejemplo escribir desde A1001 en una hoja
        recien creada, que Google crea con 1000 filas x 26 columnas.
        """

        properties = self._get_sheet_properties(sheet_name)
        grid = properties.get("gridProperties", {})
        row_count = int(grid.get("rowCount", 0))
        column_count = int(grid.get("columnCount", 0))

        if row_count >= min_rows and column_count >= min_cols:
            return

        new_grid = {"rowCount": max(row_count, min_rows), "columnCount": max(column_count, min_cols)}
        body = {
            "requests": [{
                "updateSheetProperties": {
                    "properties": {"sheetId": properties.get("sheetId"), "gridProperties": new_grid},
                    "fields": "gridProperties.rowCount,gridProperties.columnCount",
                }
            }]
        }
        self.service.spreadsheets().batchUpdate(spreadsheetId=self.sheet_id, body=body).execute()
        logger.info(
            "Grilla de la hoja %s ampliada de %sx%s a %sx%s (filas x columnas).",
            sheet_name, row_count, column_count, new_grid["rowCount"], new_grid["columnCount"],
        )

    def freeze_header_row(self, sheet_name: str) -> None:
        sheet_id = self._get_sheet_id_by_name(sheet_name)
        body = {
            "requests": [{
                "updateSheetProperties": {
                    "properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": 1}},
                    "fields": "gridProperties.frozenRowCount",
                }
            }]
        }
        self.service.spreadsheets().batchUpdate(spreadsheetId=self.sheet_id, body=body).execute()

    @staticmethod
    def _column_letter(column_number: int) -> str:
        """Convierte un numero de columna a letra estilo Sheets (1 -> A, 27 -> AA)."""

        result = ""
        while column_number:
            column_number, remainder = divmod(column_number - 1, 26)
            result = chr(65 + remainder) + result
        return result

    # -- log y setup ------------------------------------------------------
    def write_log(
        self,
        log_sheet_name: str,
        modulo: str,
        estado: str,
        mensaje: str,
        insertados: int = 0,
        actualizados: int = 0,
        errores: int = 0,
        run_id: Optional[str] = None,
        fecha_inicio: Optional[str] = None,
        fecha_fin: Optional[str] = None,
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        row = [
            run_id or str(uuid.uuid4()), fecha_inicio or now, fecha_fin or now,
            modulo, estado, insertados, actualizados, errores, mensaje,
        ]
        self.append_row(f"{log_sheet_name}!A:I", row)

    def setup_operational_workbook(self, sheet_names: Dict[str, str]) -> None:
        """Crea hojas faltantes, encabezados, congela fila 1 y carga parametros iniciales.

        `sheet_names` mapea rol logico (ver `sheets/schema.py`) -> nombre real de tab.
        """

        logger.info("Iniciando setup operativo del Google Sheet.")

        for role, headers in SHEET_HEADERS.items():
            real_name = sheet_names.get(role, role)
            self.ensure_sheet_exists(real_name)
            self.ensure_headers(real_name, headers)
            self.freeze_header_row(real_name)

        self._ensure_initial_rows(sheet_names.get("control", "CONTROL"), CONTROL_INITIAL_ROWS)
        self._ensure_initial_rows(sheet_names.get("config", "CONFIG"), CONFIG_INITIAL_ROWS)

        self.write_log(
            log_sheet_name=sheet_names.get("log", "LOG"),
            modulo="SHEETS_SETUP",
            estado="OK",
            mensaje="Estructura operativa inicializada correctamente.",
        )

        logger.info("Setup operativo finalizado correctamente.")

    def _ensure_initial_rows(self, sheet_name: str, rows: List[List[Any]]) -> None:
        if self.read_range(f"{sheet_name}!A2:D"):
            logger.info("La hoja %s ya tiene parametros iniciales. No se agregan.", sheet_name)
            return

        now = datetime.now().isoformat(timespec="seconds")
        rows_with_timestamp = []
        for row in rows:
            new_row = list(row)
            if len(new_row) >= 4:
                new_row[3] = now
            rows_with_timestamp.append(new_row)

        self.append_rows(f"{sheet_name}!A:D", rows_with_timestamp)


def build_sheets_client(profile, target: Optional[str] = None) -> GoogleSheetsClient:
    """Cliente sobre la hoja de produccion o de test del perfil.

    Sin `target` se usa `profile.sheet_target` (por defecto "prod").
    """

    target = target or getattr(profile, "sheet_target", "prod") or "prod"
    sheet_id = profile.sheet_id_for(target)

    if target != "prod":
        logger.info("Usando hoja de Google de %s (%s).", target.upper(), sheet_id)

    return GoogleSheetsClient(
        service_account_path=profile.google_service_account_path,
        sheet_id=sheet_id,
    )
