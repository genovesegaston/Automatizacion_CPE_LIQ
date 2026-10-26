"""Test doubles para evitar llamadas de red reales en los tests."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List

# Grilla (filas, columnas) con la que Google Sheets crea un tab nuevo.
DEFAULT_GRID = (1000, 26)


def _column_index(letters: str) -> int:
    index = 0
    for letter in letters:
        index = index * 26 + (ord(letter.upper()) - 64)
    return index - 1


class FakeSheetsClient:
    """Implementa la misma interfaz publica que `afip_arca_sync.sheets.client.GoogleSheetsClient`
    sobre un diccionario en memoria, para que `SheetSyncEngine` y los pasos de
    orquestacion se puedan testear sin credenciales ni red.

    Simula el limite de grilla de Google: una escritura que arranca fuera de
    la grilla del tab falla ("exceeds grid limits"); una que arranca adentro
    la agranda lo necesario.
    """

    def __init__(self):
        # sheet_name -> list[list[values]], la fila 0 son los encabezados.
        self.sheets: Dict[str, List[List[Any]]] = {}
        # sheet_name -> [filas, columnas] de la grilla.
        self.grids: Dict[str, List[int]] = {}
        self.logs: List[Dict[str, Any]] = []

    def seed(self, sheet_name: str, headers: List[str], rows: List[List[Any]] | None = None) -> None:
        self.sheets[sheet_name] = [headers] + (rows or [])
        table = self.sheets[sheet_name]
        self.grids[sheet_name] = [
            max(DEFAULT_GRID[0], len(table)), max(DEFAULT_GRID[1], max(len(row) for row in table)),
        ]

    def _grid(self, sheet_name: str) -> List[int]:
        return self.grids.setdefault(sheet_name, list(DEFAULT_GRID))

    def read_range(self, range_name: str, unformatted: bool = False, serial_dates: bool = False) -> List[List[Any]]:
        sheet_name = range_name.split("!", 1)[0]
        return [list(row) for row in self.sheets.get(sheet_name, [])]

    def write_range(self, range_name: str, values: List[List[Any]]) -> Dict[str, Any]:
        sheet_name, cell_range = range_name.split("!", 1)
        table = self.sheets.setdefault(sheet_name, [])
        grid = self._grid(sheet_name)

        start_row = start_col = 0
        if cell_range and cell_range[0].isalpha():
            first_cell = cell_range.split(":")[0]
            letters = "".join(ch for ch in first_cell if ch.isalpha())
            digits = "".join(ch for ch in first_cell if ch.isdigit())
            start_row = int(digits) - 1 if digits else 0
            start_col = _column_index(letters)

        if start_row >= grid[0] or start_col >= grid[1]:
            raise ValueError(
                f"Range ({range_name}) exceeds grid limits. Max rows: {grid[0]}, max columns: {grid[1]}"
            )
        grid[0] = max(grid[0], start_row + len(values))
        grid[1] = max(grid[1], start_col + max((len(row) for row in values), default=0))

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
        grid = self._grid(sheet_name)
        grid[0] = max(grid[0], len(table))
        return {}

    def clear_range(self, range_name: str) -> Dict[str, Any]:
        sheet_name = range_name.split("!", 1)[0]
        self.sheets[sheet_name] = []
        return {}

    def ensure_sheet_exists(self, sheet_name: str) -> None:
        self.sheets.setdefault(sheet_name, [])
        self._grid(sheet_name)

    def ensure_grid_size(self, sheet_name: str, min_rows: int, min_cols: int) -> None:
        grid = self._grid(sheet_name)
        grid[0] = max(grid[0], min_rows)
        grid[1] = max(grid[1], min_cols)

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
        grid = self._grid(sheet_name)
        grid[0] = max(grid[0], len(values))
        grid[1] = max(grid[1], len(headers))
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
