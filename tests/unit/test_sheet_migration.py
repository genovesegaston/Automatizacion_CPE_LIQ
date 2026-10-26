from datetime import datetime
from unittest.mock import MagicMock

import pytest

from afip_arca_sync.cli import _load_profile, build_parser
from afip_arca_sync.config.profile import Profile, ProfileStore
from afip_arca_sync.sheets import client as sheets_client_module
from afip_arca_sync.sheets.migration import CHUNK_ROWS, MigrationError, copy_roles, restaurar_horas

from tests.fakes import FakeSheetsClient


def _profile() -> Profile:
    return Profile(name="Demo", google_sheet_id="PROD_ID", google_sheet_id_test="TEST_ID")


def test_sheet_id_for_target():
    profile = _profile()
    assert profile.active_sheet_id() == "PROD_ID"
    profile.sheet_target = "test"
    assert profile.active_sheet_id() == "TEST_ID"

    with pytest.raises(ValueError):
        Profile(name="X", google_sheet_id="P").sheet_id_for("test")


def test_validation_requires_test_id_when_target_is_test():
    profile = Profile(name="X", google_sheet_id="P", sheet_target="test")
    assert any("TEST" in error for error in profile.validation_errors())


def test_build_sheets_client_uses_target_sheet_id(monkeypatch):
    created = {}

    class Recorder:
        def __init__(self, service_account_path, sheet_id):
            created["sheet_id"] = sheet_id

    monkeypatch.setattr(sheets_client_module, "GoogleSheetsClient", Recorder)
    profile = _profile()

    sheets_client_module.build_sheets_client(profile)
    assert created["sheet_id"] == "PROD_ID"

    profile.sheet_target = "test"
    sheets_client_module.build_sheets_client(profile)
    assert created["sheet_id"] == "TEST_ID"

    sheets_client_module.build_sheets_client(profile, target="prod")
    assert created["sheet_id"] == "PROD_ID"


def test_copy_prod_to_test_replaces_base_roles():
    prod, test = FakeSheetsClient(), FakeSheetsClient()
    prod.seed("CP", ["CTG", "PESO"], [["1", 100], ["2", 200]])
    prod.seed("LPG", ["COE"], [["9"]])
    test.seed("CP", ["CTG", "PESO"], [["viejo", 1]])

    results = copy_roles(_profile(), "prod", "test", source_client=prod, dest_client=test)

    assert test.sheets["CP"] == [["CTG", "PESO"], ["1", 100], ["2", 200]]
    assert test.sheets["LPG"] == [["COE"], ["9"]]
    assert {r.role: r.rows for r in results} == {"cp": 2, "lpg": 1}
    assert test.logs[-1]["modulo"] == "COPIA_HOJAS"


def test_copy_to_prod_requires_confirm():
    prod, test = FakeSheetsClient(), FakeSheetsClient()
    test.seed("CERT", ["COE"], [["332"]])

    with pytest.raises(MigrationError):
        copy_roles(_profile(), "test", "prod", source_client=test, dest_client=prod)
    assert "CERT" not in prod.sheets

    copy_roles(_profile(), "test", "prod", roles=["cert"], confirm=True, source_client=test, dest_client=prod)
    assert prod.sheets["CERT"] == [["COE"], ["332"]]


def test_copy_rejects_same_sheet_and_unknown_roles():
    same = Profile(name="X", google_sheet_id="A", google_sheet_id_test="A")
    with pytest.raises(MigrationError):
        copy_roles(same, "prod", "test", source_client=FakeSheetsClient(), dest_client=FakeSheetsClient())
    with pytest.raises(MigrationError):
        copy_roles(_profile(), "prod", "test", roles=["no_existe"],
                   source_client=FakeSheetsClient(), dest_client=FakeSheetsClient())


def test_cli_sheet_target_flag_and_env(isolated_home, monkeypatch):
    ProfileStore().save(_profile())

    args = build_parser().parse_args(["update-trazabilidad", "--profile", "demo", "--sheet-target", "test"])
    assert _load_profile(args.profile, args.sheet_target).sheet_target == "test"

    monkeypatch.setenv("AFIP_ARCA_SYNC_SHEET_TARGET", "test")
    assert _load_profile("demo").sheet_target == "test"

    monkeypatch.delenv("AFIP_ARCA_SYNC_SHEET_TARGET")
    assert _load_profile("demo").sheet_target == "prod"


def test_copy_more_rows_than_new_tab_grid():
    # Un tab nuevo nace con 1000 filas: el segundo bloque (desde A1001) quedaba fuera de la grilla.
    prod, test = FakeSheetsClient(), FakeSheetsClient()
    headers = [f"COL{i}" for i in range(32)]
    rows = [[f"{n}-{i}" for i in range(32)] for n in range(CHUNK_ROWS * 2 + 500)]
    prod.seed("CP", headers, rows)

    results = copy_roles(_profile(), "prod", "test", roles=["cp"], source_client=prod, dest_client=test)

    assert results[0].rows == len(rows)
    assert test.sheets["CP"] == [headers] + rows
    assert test.grids["CP"][0] >= len(rows) + 1 and test.grids["CP"][1] >= 32


def test_copy_does_not_clear_dest_when_grid_resize_fails(monkeypatch):
    prod, test = FakeSheetsClient(), FakeSheetsClient()
    prod.seed("CERT", ["COE"], [["332"]])
    test.seed("CERT", ["COE"], [["viejo"]])

    def falla(*args, **kwargs):
        raise RuntimeError("cuota excedida")

    monkeypatch.setattr(test, "ensure_grid_size", falla)

    with pytest.raises(RuntimeError):
        copy_roles(_profile(), "prod", "test", roles=["cert"], source_client=prod, dest_client=test)
    assert test.sheets["CERT"] == [["COE"], ["viejo"]]


def _sheets_client_with_grid(rows, cols):
    client = sheets_client_module.GoogleSheetsClient.__new__(sheets_client_module.GoogleSheetsClient)
    client.sheet_id = "ID"
    client.service = MagicMock()
    client.service.spreadsheets.return_value.get.return_value.execute.return_value = {"sheets": [
        {"properties": {"sheetId": 7, "title": "CP", "gridProperties": {"rowCount": rows, "columnCount": cols}}},
    ]}
    return client


def test_ensure_grid_size_only_grows():
    client = _sheets_client_with_grid(1000, 32)
    client.ensure_grid_size("CP", 4393, 20)

    body = client.service.spreadsheets.return_value.batchUpdate.call_args.kwargs["body"]
    update = body["requests"][0]["updateSheetProperties"]
    assert update["properties"] == {"sheetId": 7, "gridProperties": {"rowCount": 4393, "columnCount": 32}}
    assert update["fields"] == "gridProperties.rowCount,gridProperties.columnCount"

    client = _sheets_client_with_grid(5000, 40)
    client.ensure_grid_size("cp", 4393, 32)
    client.service.spreadsheets.return_value.batchUpdate.assert_not_called()


def _serial(value: datetime) -> float:
    return (value - datetime(1899, 12, 30)).total_seconds() / 86400


def test_restaurar_horas_only_for_dates_hiding_time():
    values = [["FECHA_EMISION", "PESO", "HORA", "TEXTO"],
              ["27/6/2026", 28000, "10:16", "46200.5"],
              ["28/6/2026", 1.5, "", ""],
              ["27/6/2026 10:16:25"]]
    serial = [["FECHA_EMISION", "PESO", "HORA", "TEXTO"],
              [_serial(datetime(2026, 6, 27, 10, 16, 25)), 28000, 0.428, "46200.5"],
              [_serial(datetime(2026, 6, 28)), 1.5, "", ""],
              [_serial(datetime(2026, 6, 27, 10, 16, 25))]]

    assert restaurar_horas(values, serial) == 1
    assert values[1] == ["2026-06-27 10:16:25", 28000, "10:16", "46200.5"]
    assert values[2] == ["28/6/2026", 1.5, "", ""]  # fecha sin hora: igual que antes
    assert values[3] == ["27/6/2026 10:16:25"]  # el formato ya muestra la hora


def test_copy_keeps_time_of_dates_formatted_without_time():
    class SerialDatesFake(FakeSheetsClient):
        def read_range(self, range_name, unformatted=False, serial_dates=False):
            values = super().read_range(range_name, unformatted)
            if serial_dates:
                values[1][0] = _serial(datetime(2026, 6, 27, 10, 16, 25))
            return values

    prod, test = SerialDatesFake(), FakeSheetsClient()
    prod.seed("CP", ["FECHA_EMISION", "PESO"], [["27/6/2026", 28000]])

    copy_roles(_profile(), "prod", "test", roles=["cp"], source_client=prod, dest_client=test)

    assert test.sheets["CP"] == [["FECHA_EMISION", "PESO"], ["2026-06-27 10:16:25", 28000]]
