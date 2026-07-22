"""Motor generico de sincronizacion de registros normalizados contra una hoja.

No conoce AFIP: solo compara/inserta/actualiza filas identificadas por una
columna clave, y deja traza de cada corrida en la hoja de log.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Tuple

from afip_arca_sync.sheets.client import GoogleSheetsClient

logger = logging.getLogger(__name__)


@dataclass
class SyncResult:
    run_id: str
    sheet_name: str
    key_field: str
    inserted: int
    updated: int
    unchanged: int
    errors: int


class SheetSyncEngine:
    """Sincroniza una lista de dicts normalizados contra una hoja, sin duplicados."""

    def __init__(self, sheets_client: GoogleSheetsClient, log_sheet_name: str = "LOG"):
        self.sheets = sheets_client
        self.log_sheet_name = log_sheet_name

    # -- lectura e indexacion ------------------------------------------------
    def get_headers(self, sheet_name: str) -> List[str]:
        values = self.sheets.read_range(f"{sheet_name}!1:1")
        if not values:
            raise ValueError(f"La hoja {sheet_name} no tiene encabezados.")
        return values[0]

    def get_existing_rows(self, sheet_name: str) -> Tuple[List[str], List[List[Any]]]:
        """Lee todos los datos de una hoja. Devuelve (headers, rows sin encabezado)."""

        values = self.sheets.read_range(f"{sheet_name}!A:ZZ")
        if not values:
            raise ValueError(f"La hoja {sheet_name} esta vacia.")

        headers = values[0]
        rows = values[1:] if len(values) > 1 else []
        return headers, rows

    def build_index(self, headers: List[str], rows: List[List[Any]], key_field: str) -> Dict[str, Dict[str, Any]]:
        """Indice {clave: {"row_number": N, "data": {...}}}. row_number es 1-based, fila 1 = encabezado."""

        if key_field not in headers:
            raise ValueError(f"La clave {key_field} no existe en encabezados: {headers}")

        key_index = headers.index(key_field)
        index: Dict[str, Dict[str, Any]] = {}

        for offset, row in enumerate(rows, start=2):
            if key_index >= len(row):
                continue

            key_value = str(row[key_index]).strip()
            if not key_value:
                continue

            index[key_value] = {"row_number": offset, "data": self.row_to_dict(headers, row)}

        return index

    @staticmethod
    def row_to_dict(headers: List[str], row: List[Any]) -> Dict[str, Any]:
        return {header: (row[idx] if idx < len(row) else "") for idx, header in enumerate(headers)}

    # -- normalizacion y comparacion ------------------------------------------
    @staticmethod
    def normalize_value(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, sort_keys=True)
        return str(value).strip()

    def record_to_row(self, headers: List[str], record: Dict[str, Any]) -> List[Any]:
        row = []
        for header in headers:
            value = record.get(header, "")
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)
            row.append(value)
        return row

    def detect_changes(
        self, existing_record: Dict[str, Any], new_record: Dict[str, Any], fields_to_compare: List[str]
    ) -> Dict[str, Dict[str, Any]]:
        changes = {}
        for field in fields_to_compare:
            old_value = self.normalize_value(existing_record.get(field, ""))
            new_value = self.normalize_value(new_record.get(field, ""))
            if old_value != new_value:
                changes[field] = {"old": old_value, "new": new_value}
        return changes

    # -- sincronizacion --------------------------------------------------
    def sync_records(
        self,
        sheet_name: str,
        key_field: str,
        records: List[Dict[str, Any]],
        fields_to_compare: List[str],
        module_name: str,
    ) -> SyncResult:
        """Inserta claves nuevas, actualiza filas con cambios, ignora las identicas."""

        run_id = str(uuid.uuid4())
        start_time = datetime.now().isoformat(timespec="seconds")

        inserted = updated = unchanged = errors = 0

        logger.info("Iniciando sincronizacion. Hoja=%s | Clave=%s | Registros=%s", sheet_name, key_field, len(records))

        try:
            headers, rows = self.get_existing_rows(sheet_name)
            index = self.build_index(headers, rows, key_field)

            rows_to_append: List[List[Any]] = []
            update_requests: List[Dict[str, Any]] = []
            now = datetime.now().isoformat(timespec="seconds")

            for record in records:
                try:
                    key_value = self.normalize_value(record.get(key_field))
                    if not key_value:
                        errors += 1
                        logger.warning("Registro sin clave %s. Se omite. Registro=%s", key_field, record)
                        continue

                    record["FECHA_SYNC"] = now

                    if key_value not in index:
                        rows_to_append.append(self.record_to_row(headers, record))
                        inserted += 1
                        continue

                    existing = index[key_value]
                    changes = self.detect_changes(existing["data"], record, fields_to_compare)

                    if not changes:
                        unchanged += 1
                        continue

                    row_number = existing["row_number"]
                    update_requests.append({
                        "range": f"{sheet_name}!A{row_number}:{self._column_letter(len(headers))}{row_number}",
                        "values": [self.record_to_row(headers, record)],
                    })
                    updated += 1
                    logger.info("Cambio detectado. Hoja=%s | Clave=%s | Cambios=%s", sheet_name, key_value, changes)

                except Exception as record_exc:  # noqa: BLE001 - un registro invalido no debe frenar el resto
                    errors += 1
                    logger.exception("Error procesando registro individual: %s", record_exc)

            if rows_to_append:
                self.sheets.append_rows(range_name=f"{sheet_name}!A:ZZ", rows=rows_to_append)

            if update_requests:
                self.batch_update_values(update_requests)

            end_time = datetime.now().isoformat(timespec="seconds")

            self.sheets.write_log(
                log_sheet_name=self.log_sheet_name,
                run_id=run_id,
                fecha_inicio=start_time,
                fecha_fin=end_time,
                modulo=module_name,
                estado="OK" if errors == 0 else "OK_CON_ERRORES",
                insertados=inserted,
                actualizados=updated,
                errores=errors,
                mensaje=f"Sincronizacion finalizada. Sin cambios={unchanged}.",
            )

            logger.info(
                "Sincronizacion finalizada. Hoja=%s | Insertados=%s | Actualizados=%s | Sin cambios=%s | Errores=%s",
                sheet_name, inserted, updated, unchanged, errors,
            )

            return SyncResult(
                run_id=run_id, sheet_name=sheet_name, key_field=key_field,
                inserted=inserted, updated=updated, unchanged=unchanged, errors=errors,
            )

        except Exception as exc:
            end_time = datetime.now().isoformat(timespec="seconds")
            self.sheets.write_log(
                log_sheet_name=self.log_sheet_name,
                run_id=run_id,
                fecha_inicio=start_time,
                fecha_fin=end_time,
                modulo=module_name,
                estado="ERROR",
                insertados=inserted,
                actualizados=updated,
                errores=errors + 1,
                mensaje=str(exc),
            )
            logger.exception("Fallo sincronizacion: %s", exc)
            raise

    def batch_update_values(self, update_requests: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Delega en el cliente de Sheets (evita acceder a `.service` directamente)."""

        return self.sheets.batch_update_values(update_requests)

    @staticmethod
    def _column_letter(column_number: int) -> str:
        result = ""
        while column_number:
            column_number, remainder = divmod(column_number - 1, 26)
            result = chr(65 + remainder) + result
        return result
