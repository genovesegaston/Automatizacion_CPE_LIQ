"""Integracion: sincronizacion de padron_cuit (cache incremental de razon social)."""

from afip_arca_sync.config.profile import Profile
from afip_arca_sync.orchestration import cpe_steps, padron_steps

from tests.fakes import FakeSheetsClient


class FakePadronClient:
    def __init__(self):
        self.calls = []

    def consultar_cuit(self, cuit):
        self.calls.append(cuit)
        return {"persona": {"razonSocial": f"EMPRESA {cuit}", "estadoClave": "ACTIVO"}}


def _profile() -> Profile:
    return Profile(name="Demo", afip_cuit="30708762233")


def test_sync_padron_from_cp_only_queries_missing_cuits(monkeypatch):
    profile = _profile()
    fake_sheets = FakeSheetsClient()
    fake_sheets.seed(
        "CP",
        ["CUIT_DESTINO", "CUIT_DESTINATARIO", "CUIT_TRANSPORTISTA", "CUIT_TRANSPORTE", "CUIT_CHOFER"],
        [["20111111112", "", "", "", ""], ["20222222223", "", "", "", ""]],
    )
    fake_sheets.seed(
        "padron_cuit",
        ["CUIT", "RAZON_SOCIAL", "TIPO_PERSONA", "ESTADO", "FUENTE", "FECHA_CONSULTA", "RAW_JSON"],
        [["20111111112", "YA CONOCIDA SA", "", "ACTIVO", "ws_sr_padron_a13", "", ""]],
    )
    fake_sheets.seed("cpe_lector", ["NOMBRE_GRANO"])

    fake_client = FakePadronClient()

    monkeypatch.setattr(padron_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(padron_steps, "build_padron_client", lambda profile: fake_client)
    monkeypatch.setattr(cpe_steps, "build_sheets_client", lambda profile: fake_sheets)

    result = padron_steps.run_sync_padron_cuit_from_cp(profile)

    assert fake_client.calls == ["20222222223"]
    assert result.unchanged == 1
    assert result.inserted == 1

    rows = fake_sheets.read_sheet_as_dicts("padron_cuit")
    razones = {row["CUIT"]: row["RAZON_SOCIAL"] for row in rows}
    assert razones["20111111112"] == "YA CONOCIDA SA"
    assert razones["20222222223"] == "EMPRESA 20222222223"


def test_sync_padron_from_lpg_searches_raw_json(monkeypatch):
    profile = _profile()
    fake_sheets = FakeSheetsClient()
    fake_sheets.seed(
        "LPG",
        ["CUIT_COMPRADOR", "RAW_JSON"],
        [["", '{"liquidacion": {"cuitVendedor": "20333333334"}}']],
    )
    fake_sheets.seed("padron_cuit", ["CUIT", "RAZON_SOCIAL", "TIPO_PERSONA", "ESTADO", "FUENTE", "FECHA_CONSULTA", "RAW_JSON"])

    fake_client = FakePadronClient()
    monkeypatch.setattr(padron_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(padron_steps, "build_padron_client", lambda profile: fake_client)

    result = padron_steps.run_sync_padron_cuit_from_lpg(profile)

    assert fake_client.calls == ["20333333334"]
    assert result.inserted == 1


def test_sync_padron_records_error_row_on_exception(monkeypatch):
    profile = _profile()
    fake_sheets = FakeSheetsClient()
    fake_sheets.seed("CP", ["CUIT_DESTINO"], [["20444444445"]])
    fake_sheets.seed("padron_cuit", ["CUIT", "RAZON_SOCIAL", "TIPO_PERSONA", "ESTADO", "FUENTE", "FECHA_CONSULTA", "RAW_JSON"])
    fake_sheets.seed("cpe_lector", ["NOMBRE_GRANO"])

    class FailingClient:
        def consultar_cuit(self, cuit):
            raise RuntimeError("AFIP no responde")

    monkeypatch.setattr(padron_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(padron_steps, "build_padron_client", lambda profile: FailingClient())
    monkeypatch.setattr(cpe_steps, "build_sheets_client", lambda profile: fake_sheets)

    result = padron_steps.run_sync_padron_cuit_from_cp(profile)

    assert result.errors == 1
    rows = fake_sheets.read_sheet_as_dicts("padron_cuit")
    assert rows[0]["ESTADO"] == "ERROR"
