"""Integracion: pasos de CPE contra un Google Sheets falso y un cliente
WSCPE mockeado (sin red real)."""

from afip_arca_sync.config.profile import Profile
from afip_arca_sync.cpe.normalizers import CP_FIELDS_TO_COMPARE
from afip_arca_sync.orchestration import cpe_steps

from tests.fakes import FakeSheetsClient


class FakeWscpeClient:
    def __init__(self, responses):
        self._responses = responses

    def consultar_cpe_automotor(self, tipo_cpe, sucursal, nro_orden, nro_ctg=None):
        return self._responses[nro_orden]

    def consultar_ultimo_nro_orden_cpe(self, tipo_cpe, sucursal):
        return {"nroOrden": max(self._responses.keys())}


def _profile() -> Profile:
    return Profile(name="Demo", afip_cuit="30708762233")


def _raw_cpe(ctg: str, estado: str = "AC") -> dict:
    return {
        "cabecera": {"nroCTG": ctg, "estado": estado, "fechaEmision": "2026-05-21", "tipoCartaPorte": 74, "sucursal": 0, "nroOrden": 1},
        "origen": {}, "datosCarga": {}, "destino": {}, "destinatario": {}, "transporte": {},
    }


def _fake_sheets_with_cp_headers() -> FakeSheetsClient:
    fake = FakeSheetsClient()
    headers = ["CTG"] + [f for f in CP_FIELDS_TO_COMPARE if f != "CTG"] + ["FECHA_SYNC", "RAW_JSON", "TIPO_CPE", "SUCURSAL", "NRO_ORDEN"]
    fake.seed("CP", headers)
    fake.seed("LOG", ["RUN_ID", "FECHA_HORA_INICIO", "FECHA_HORA_FIN", "MODULO", "ESTADO", "INSERTADOS", "ACTUALIZADOS", "ERRORES", "MENSAJE"])
    return fake


def test_run_sync_cpe_automotor_inserts_new_ctg(monkeypatch):
    profile = _profile()
    fake_sheets = _fake_sheets_with_cp_headers()

    monkeypatch.setattr(cpe_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(cpe_steps, "build_wscpe_client", lambda profile: FakeWscpeClient({5828: _raw_cpe("999888777")}))

    result = cpe_steps.run_sync_cpe_automotor(profile, tipo_cpe=74, sucursal=0, nro_orden=5828)

    assert result.inserted == 1
    ctg_column = fake_sheets.sheets["CP"][0].index("CTG")
    assert fake_sheets.sheets["CP"][1][ctg_column] == "999888777"


def test_run_sync_cpe_automotor_raises_on_afip_error(monkeypatch):
    profile = _profile()
    fake_sheets = _fake_sheets_with_cp_headers()

    monkeypatch.setattr(cpe_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(
        cpe_steps, "build_wscpe_client",
        lambda profile: FakeWscpeClient({1: {"errores": {"error": [{"codigo": "500", "descripcion": "no encontrada"}]}}}),
    )

    try:
        cpe_steps.run_sync_cpe_automotor(profile, tipo_cpe=74, sucursal=0, nro_orden=1)
        assert False, "deberia haber lanzado ValueError"
    except ValueError as exc:
        assert "500" in str(exc) or "errores" in str(exc).lower()


def test_run_sync_cpe_rango_skips_entries_without_ctg(monkeypatch):
    profile = _profile()
    fake_sheets = _fake_sheets_with_cp_headers()

    responses = {
        1: _raw_cpe("111"),
        2: {"cabecera": {}, "origen": {}, "datosCarga": {}, "destino": {}, "destinatario": {}, "transporte": {}},  # sin CTG
        3: _raw_cpe("333"),
    }

    monkeypatch.setattr(cpe_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(cpe_steps, "build_wscpe_client", lambda profile: FakeWscpeClient(responses))

    result = cpe_steps.run_sync_cpe_rango(profile, tipo_cpe=74, sucursal=0, desde_nro_orden=1, hasta_nro_orden=3)

    assert result.inserted == 2
