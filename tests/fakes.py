"""Test doubles para evitar llamadas de red reales en los tests."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List


class FakeSheetsClient:
    """Implementa la misma interfaz publica que `afip_arca_sync.sheets.client.GoogleSheetsClient`
    sobre un diccionario en memoria, para que `SheetSyncEngine` y los pasos de
    orquestacion se puedan testear sin credenciales ni red.
    """

    def __init__(self):
        # sheet_name -> list[list[values]], la fila 0 son los encabezados.
        self.sheets: Dict[str, List[List[Any]]] = {}
        self.logs: List[Dict[str, Any]] = []

    def seed(self, sheet_name: str, headers: List[str], rows: List[List[Any]] | None = None) -> None:
        self.sheets[sheet_name] = [headers] + (rows or [])

    def read_range(self, range_name: str, unformatted: bool = False) -> List[List[Any]]:
        sheet_name = range_name.split("!", 1)[0]
        return [list(row) for row in self.sheets.get(sheet_name, [])]

    def write_range(self, range_name: str, values: List[List[Any]]) -> Dict[str, Any]:
        sheet_name, cell_range = range_name.split("!", 1)
        table = self.sheets.setdefault(sheet_name, [])

        start_row = 0
        if cell_range and cell_range[0].isalpha():
            digits = "".join(ch for ch in cell_range.split(":")[0] if ch.isdigit())
            start_row = int(digits) - 1 if digits else 0

        for offset, row in enumerate(values):
            row_index = start_row + offset
            while len(table) <= row_index:
                table.append([])
            table[row_index] = list(row)

        return {}

    def append_row(self, range_name: str, row_data: List[Any]) -> Dict[str, Any]:
        return self.append_rows(range_name, [row_data])

    def append_rows(self, range_name: str, rows: List[List[Any]]) -> Dict[str, Any]:
        if not rows:
            return {}
        sheet_name = range_name.split("!", 1)[0]
        table = self.sheets.setdefault(sheet_name, [])
        table.extend([list(row) for row in rows])
        return {}

    def clear_range(self, range_name: str) -> Dict[str, Any]:
        sheet_name = range_name.split("!", 1)[0]
        self.sheets[sheet_name] = []
        return {}

    def ensure_sheet_exists(self, sheet_name: str) -> None:
        self.sheets.setdefault(sheet_name, [])

    def ensure_headers(self, sheet_name: str, headers: List[str]) -> None:
        table = self.sheets.setdefault(sheet_name, [])
        if not table or not any(str(h).strip() for h in table[0]):
            if table:
                table[0] = list(headers)
            else:
                table.append(list(headers))

    def batch_update_values(self, update_requests: List[Dict[str, Any]]) -> Dict[str, Any]:
        for request in update_requests:
            self.write_range(request["range"], request["values"])
        return {}

    def replace_sheet_values(self, sheet_name: str, headers: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.ensure_sheet_exists(sheet_name)
        values = [headers] + [[row.get(header, "") for header in headers] for row in rows]
        self.sheets[sheet_name] = values
        return {}

    def read_sheet_as_dicts(self, sheet_name: str, unformatted: bool = False) -> List[Dict[str, Any]]:
        table = self.sheets.get(sheet_name, [])
        if not table:
            return []

        headers = [str(h).strip() for h in table[0]]
        rows = []
        for raw_row in table[1:]:
            row_dict = {header: (raw_row[i] if i < len(raw_row) else "") for i, header in enumerate(headers)}
            if any(str(v).strip() for v in row_dict.values()):
                rows.append(row_dict)
        return rows

    def write_log(
        self,
        log_sheet_name: str,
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
        now = datetime.now().isoformat(timespec="seconds")
        self.logs.append({
            "run_id": run_id or str(uuid.uuid4()),
            "fecha_inicio": fecha_inicio or now,
            "fecha_fin": fecha_fin or now,
            "modulo": modulo,
            "estado": estado,
            "insertados": insertados,
            "actualizados": actualizados,
            "errores": errores,
            "mensaje": mensaje,
        })
