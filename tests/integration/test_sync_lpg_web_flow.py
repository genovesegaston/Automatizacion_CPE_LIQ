"""Integracion: sincronizacion LPG desde HTML de ARCA, con WslpgClient mockeado
(incluye el camino de ajuste - error AFIP 1861)."""

from afip_arca_sync.config.profile import Profile
from afip_arca_sync.lpg.html_parser import LpgRecibidaResumen
from afip_arca_sync.orchestration import lpg_steps

from tests.fakes import FakeSheetsClient


class FakeWslpgClient:
    def __init__(self, lpg_responses=None, ajuste_responses=None):
        self.lpg_responses = lpg_responses or {}
        self.ajuste_responses = ajuste_responses or {}

    def consultar_lpg_por_coe(self, coe, pdf="N"):
        return self.lpg_responses[coe]

    def consultar_ajuste_lpg_por_coe(self, coe, pdf="N"):
        return self.ajuste_responses[coe]


def _profile() -> Profile:
    return Profile(name="Demo", afip_cuit="30708762233")


def _fake_sheets() -> FakeSheetsClient:
    fake = FakeSheetsClient()
    fake.seed("LPG", [
        "COE", "FECHA_EMISION", "ESTADO", "TIPO_LIQUIDACION", "CUIT_EMISOR",
        "CUIT_RECEPTOR", "GRANO", "KG", "IMPORTE_TOTAL", "FECHA_SYNC", "RAW_JSON",
    ])
    fake.seed("LOG", ["RUN_ID", "FECHA_HORA_INICIO", "FECHA_HORA_FIN", "MODULO", "ESTADO",
                       "INSERTADOS", "ACTUALIZADOS", "ERRORES", "MENSAJE"])
    return fake


def _resumen(coe: str) -> LpgRecibidaResumen:
    return LpgRecibidaResumen(
        fecha_emision="2026-05-21", coe=coe, cuit_emisor="20111111112", sistema="CLEA",
        tipo_operacion="Compra", denominacion="CONTRAPARTE SA", estado="Pendiente",
        sujeto_emisor="Vendedor", liq_codigo="123", raw={},
    )


def test_run_sync_lpg_html_inserts_normal_liquidacion(monkeypatch):
    profile = _profile()
    fake_sheets = _fake_sheets()

    monkeypatch.setattr(lpg_steps, "parse_lpg_recibidas_file", lambda path: [_resumen("330131351678")])
    monkeypatch.setattr(lpg_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(
        lpg_steps, "build_wslpg_client",
        lambda profile: FakeWslpgClient(lpg_responses={330131351678: {
            "liquidacion": {"cuitVendedor": "20111111112"},
            "autorizacion": {"coe": 330131351678, "estado": "AC", "totalPesoNeto": 1000},
        }}),
    )

    result = lpg_steps.run_sync_lpg_html(profile, html_path="unused.html")

    assert result.inserted == 1
    coe_col = fake_sheets.sheets["LPG"][0].index("COE")
    assert fake_sheets.sheets["LPG"][1][coe_col] == "330131351678"


def test_run_sync_lpg_html_falls_back_to_ajuste_on_error_1861(monkeypatch):
    profile = _profile()
    fake_sheets = _fake_sheets()

    monkeypatch.setattr(lpg_steps, "parse_lpg_recibidas_file", lambda path: [_resumen("999")])
    monkeypatch.setattr(lpg_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(
        lpg_steps, "build_wslpg_client",
        lambda profile: FakeWslpgClient(
            lpg_responses={999: {"errores": {"error": [{"codigo": "1861", "descripcion": "es un ajuste"}]}}},
            ajuste_responses={999: {
                "ajusteUnificado": {"coe": 999, "estado": "AC", "ajusteDebito": {"totalPesoNeto": 50}, "ajusteCredito": None, "totalesUnificados": {}},
            }},
        ),
    )

    result = lpg_steps.run_sync_lpg_html(profile, html_path="unused.html")

    assert result.inserted == 1
    headers = fake_sheets.sheets["LPG"][0]
    row = fake_sheets.sheets["LPG"][1]
    assert row[headers.index("TIPO_LIQUIDACION")] == "LPG_AJUSTE"


def test_run_sync_lpg_html_returns_none_when_no_items(monkeypatch):
    profile = _profile()
    fake_sheets = _fake_sheets()

    monkeypatch.setattr(lpg_steps, "parse_lpg_recibidas_file", lambda path: [])
    monkeypatch.setattr(lpg_steps, "build_sheets_client", lambda profile: fake_sheets)

    result = lpg_steps.run_sync_lpg_html(profile, html_path="unused.html")
    assert result is None
    assert len(fake_sheets.logs) == 1
    assert fake_sheets.logs[0]["estado"] == "SIN_DATOS"
