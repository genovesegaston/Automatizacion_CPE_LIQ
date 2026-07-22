from afip_arca_sync.sheets.sync_engine import SheetSyncEngine

from tests.fakes import FakeSheetsClient


def _engine_with_seeded_cp():
    fake = FakeSheetsClient()
    fake.seed(
        "CP",
        ["CTG", "ESTADO", "PESO_NETO", "FECHA_SYNC"],
        [["111", "AC", "20000", "2026-01-01T00:00:00"]],
    )
    fake.seed("LOG", ["RUN_ID", "FECHA_HORA_INICIO", "FECHA_HORA_FIN", "MODULO", "ESTADO",
                       "INSERTADOS", "ACTUALIZADOS", "ERRORES", "MENSAJE"])
    return SheetSyncEngine(fake, log_sheet_name="LOG"), fake


def test_sync_records_inserts_new_key():
    engine, fake = _engine_with_seeded_cp()

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=[{"CTG": "222", "ESTADO": "AC", "PESO_NETO": "15000"}],
        fields_to_compare=["ESTADO", "PESO_NETO"],
        module_name="TEST",
    )

    assert result.inserted == 1
    assert result.updated == 0
    ctg_values = [row[0] for row in fake.sheets["CP"][1:]]
    assert "222" in ctg_values


def test_sync_records_updates_existing_key_on_change():
    engine, fake = _engine_with_seeded_cp()

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=[{"CTG": "111", "ESTADO": "CONFIRMADA", "PESO_NETO": "20000"}],
        fields_to_compare=["ESTADO", "PESO_NETO"],
        module_name="TEST",
    )

    assert result.updated == 1
    assert result.inserted == 0
    row = fake.sheets["CP"][1]
    assert row[1] == "CONFIRMADA"


def test_sync_records_leaves_unchanged_row_untouched():
    engine, fake = _engine_with_seeded_cp()

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=[{"CTG": "111", "ESTADO": "AC", "PESO_NETO": "20000"}],
        fields_to_compare=["ESTADO", "PESO_NETO"],
        module_name="TEST",
    )

    assert result.unchanged == 1
    assert result.inserted == 0
    assert result.updated == 0


def test_sync_records_skips_record_without_key_and_logs_it():
    engine, fake = _engine_with_seeded_cp()

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=[{"CTG": "", "ESTADO": "AC"}],
        fields_to_compare=["ESTADO"],
        module_name="TEST",
    )

    assert result.errors == 1
    assert result.inserted == 0


def test_sync_records_writes_log_entry():
    engine, fake = _engine_with_seeded_cp()

    engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=[{"CTG": "333", "ESTADO": "AC", "PESO_NETO": "1"}],
        fields_to_compare=["ESTADO"],
        module_name="TEST_MODULE",
    )

    assert len(fake.logs) == 1
    assert fake.logs[0]["modulo"] == "TEST_MODULE"


def test_column_letter_conversion():
    assert SheetSyncEngine._column_letter(1) == "A"
    assert SheetSyncEngine._column_letter(26) == "Z"
    assert SheetSyncEngine._column_letter(27) == "AA"
