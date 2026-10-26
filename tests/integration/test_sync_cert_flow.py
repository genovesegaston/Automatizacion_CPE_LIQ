"""Integracion: descubrimiento y sincronizacion de certificados con WslpgClient
y Google Sheets mockeados, seguido de CERT_LECTOR y TRAZABILIDAD."""

import pytest

from afip_arca_sync.cert.normalizers import CERT_COLUMNS
from afip_arca_sync.config.profile import Profile
from afip_arca_sync.orchestration import cert_steps

from tests import cert_fixtures as fx
from tests.fakes import FakeSheetsClient

COE_NO_AUTORIZADO = "332000000999"
COE_LIQ = "330100000001"


class FakeWslpgClient:
    def __init__(self):
        self.consultados = []
        self.busquedas = []
        self.certs = {
            fx.COE_DEPOSITO: fx.raw_deposito(),
            fx.COE_PREEXISTENTE: fx.raw_preexistente(),
            fx.COE_TRANSFERENCIA: fx.raw_transferencia(),
            fx.COE_DEPOSITO_SIN_CP: fx.raw_deposito_sin_cp(),
        }

    def consultar_campanias(self):
        return {"campanias": {"codigoDescripcion": [{"codigo": 2425, "descripcion": "2024/2025"}]}}

    def consultar_tipos_grano(self):
        return {"granos": {"codigoDescripcion": [
            {"codigo": 23, "descripcion": "SOJA"}, {"codigo": 15, "descripcion": "TRIGO PAN"},
        ]}}

    def buscar_cert_con_saldo_disponible(self, cod_grano, campania, **kwargs):
        self.busquedas.append((cod_grano, campania))
        if cod_grano == 23:
            return {"certificado": [
                {"coe": int(fx.COE_DEPOSITO), "kilosDisponibles": 5000},
                {"coe": int(fx.COE_PREEXISTENTE), "kilosDisponibles": 8000},
            ]}
        return {"errores": {"error": [{"codigo": "2001", "descripcion": "No se encontraron certificados"}]}}

    def consultar_cert_por_coe(self, coe, pdf="N"):
        self.consultados.append(str(coe))
        if str(coe) in self.certs:
            return self.certs[str(coe)]
        return {"errores": {"error": [{"codigo": "1000", "descripcion": "No autorizado"}]}}


def _profile() -> Profile:
    profile = Profile(name="Demo", afip_cuit=fx.CUIT_MACONDO)
    profile.sync_params["cert_fecha_desde"] = ""
    return profile


def _seed(fake: FakeSheetsClient) -> None:
    fake.seed("LOG", ["RUN_ID", "FECHA_HORA_INICIO", "FECHA_HORA_FIN", "MODULO", "ESTADO",
                      "INSERTADOS", "ACTUALIZADOS", "ERRORES", "MENSAJE"])
    fake.seed("CP", ["CTG", "FECHA_EMISION", "ESTADO", "PESO_NETO_DESCARGA", "COD_GRANO", "COSECHA",
                     "PLANTA_DESTINO", "CUIT_DESTINO"], [
        [fx.CTG_1, "2025-03-20", "CN", 30100, "23", "2425", "12345", fx.CUIT_ACOPIO],
        [fx.CTG_2, "2025-03-21", "CN", 29900, "23", "2425", "12345", fx.CUIT_ACOPIO],
        ["10100000077", "2025-04-02", "CN", 28000, "23", "2425", "12345", fx.CUIT_ACOPIO],
    ])
    lpg = fx.lpg_row(COE_LIQ, fx.COE_DEPOSITO, 30000.0)
    lpg_no_autorizado = fx.lpg_row("330100000002", COE_NO_AUTORIZADO, 1000.0)
    headers = list(lpg.keys())
    fake.seed("LPG", headers, [[lpg[h] for h in headers], [lpg_no_autorizado[h] for h in headers]])
    # La transferencia ya estaba guardada (descubierta en una corrida anterior).
    existing = {column: "" for column in CERT_COLUMNS}
    existing.update({"COE": fx.COE_TRANSFERENCIA, "TIPO_CERTIFICADO": "T", "ESTADO": "AC",
                     "FUENTE_DESCUBRIMIENTO": "SALDO"})
    fake.seed("CERT", list(CERT_COLUMNS), [[existing[c] for c in CERT_COLUMNS]])
    fake.seed("padron_cuit", ["CUIT", "RAZON_SOCIAL"], [
        [fx.CUIT_ACOPIO, "ACOPIO DEL NORTE SA"], [fx.CUIT_COMPRADOR, "EXPORTADORA SA"],
    ])
    fake.seed("dic_granos", ["COD_GRANO", "NOMBRE_GRANO"], [["23", "SOJA"], ["15", "TRIGO PAN"]])


@pytest.fixture
def env(monkeypatch):
    fake_sheets = FakeSheetsClient()
    _seed(fake_sheets)
    fake_ws = FakeWslpgClient()
    monkeypatch.setattr(cert_steps, "build_sheets_client", lambda profile: fake_sheets)
    monkeypatch.setattr(cert_steps, "build_wslpg_client", lambda profile: fake_ws)
    monkeypatch.setattr(cert_steps.time, "sleep", lambda seconds: None)
    return fake_sheets, fake_ws


def _rows(fake, sheet):
    return fake.read_sheet_as_dicts(sheet)


def test_sync_cert_auto_discovers_all_certificates(env):
    fake_sheets, fake_ws = env

    result = cert_steps.run_sync_cert_auto(_profile())

    # Barre todos los granos de WSLPG para las campanias elegidas (CP mas antigua: 2025-03-20).
    assert (23, 2425) in fake_ws.busquedas and (15, 2425) in fake_ws.busquedas

    cert = {row["COE"]: row for row in _rows(fake_sheets, "CERT")}
    assert set(cert) == {fx.COE_DEPOSITO, fx.COE_PREEXISTENTE, fx.COE_TRANSFERENCIA, fx.COE_DEPOSITO_SIN_CP}
    assert cert[fx.COE_DEPOSITO]["FUENTE_DESCUBRIMIENTO"] == "LPG"
    assert cert[fx.COE_PREEXISTENTE]["FUENTE_DESCUBRIMIENTO"] == "SALDO"  # sin CTG y sin LPG
    assert cert[fx.COE_TRANSFERENCIA]["FUENTE_DESCUBRIMIENTO"] == "SALDO"  # se conserva la original
    assert cert[fx.COE_DEPOSITO_SIN_CP]["FUENTE_DESCUBRIMIENTO"] == "ENCADENADO"
    assert result.inserted == 3 and result.updated == 1

    ctg = _rows(fake_sheets, "CERT_CTG")
    assert {row["NRO_CTG"] for row in ctg} == {fx.CTG_1, fx.CTG_2, fx.CTG_SIN_CP}

    plantas = _rows(fake_sheets, "dic_plantas")
    assert [(p["NRO_PLANTA"], p["RAZON_SOCIAL_TITULAR"]) for p in plantas] == [("12345", "ACOPIO DEL NORTE SA")]

    modulos = [(log["modulo"], log["estado"]) for log in fake_sheets.logs]
    assert ("SYNC_CERT_AUTO", "INICIANDO") in modulos
    assert ("SYNC_CERT_AUTO", "OK_CON_ERRORES") in modulos  # el COE no autorizado queda registrado
    resumen = next(log for log in fake_sheets.logs if log["estado"] == "OK_CON_ERRORES")
    assert COE_NO_AUTORIZADO in resumen["mensaje"]


def test_sync_cert_auto_respects_max_consultas(env):
    fake_sheets, fake_ws = env

    cert_steps.run_sync_cert_auto(_profile(), max_consultas=2)

    assert len(fake_ws.consultados) == 2
    assert any(log["estado"] == "TOPE_ALCANZADO" for log in fake_sheets.logs)


def test_cert_lector_and_trazabilidad_after_sync(env):
    fake_sheets, _ = env
    profile = _profile()

    cert_steps.run_sync_cert_auto(profile)
    cert_steps.run_update_cert_lector(profile)
    cert_steps.run_update_trazabilidad(profile)

    lector = {row["COE"]: row for row in _rows(fake_sheets, "CERT_LECTOR")}
    deposito = lector[fx.COE_DEPOSITO]
    assert deposito["TIPO"] == "Deposito"
    assert deposito["ESTADO"] == "Activo"
    assert deposito["GRANO"] == "SOJA"
    assert deposito["CAMPAÑA"] == "2024/2025"
    assert deposito["PLANTA"] == "ACOPIO DEL NORTE SA (planta 12345)"
    assert deposito["KG_LIQUIDADOS"] == 30000.0
    assert deposito["LIQUIDACIONES"] == COE_LIQ
    assert lector[fx.COE_TRANSFERENCIA]["RECEPTOR"] == "EXPORTADORA SA"
    assert "CUIT_DEPOSITARIO" not in deposito

    traza = _rows(fake_sheets, "TRAZABILIDAD")
    por_ctg = {row["CTG"]: row for row in traza if row["CTG"]}

    fila = por_ctg[fx.CTG_1]
    assert fila["ORIGEN_FILA"] == "CARTA_DE_PORTE"
    assert fila["COE_CERTIFICADO"] == fx.COE_DEPOSITO
    assert fila["KG_CERTIFICADOS_CTG"] == 30000.0
    assert fila["KG_LIQUIDADOS_CERT"] == 30000.0
    assert fila["KG_DISPONIBLES_CERT"] == 5000.0
    assert fila["KG_RETIRADOS_TRANSFERIDOS_CERT"] == 24800.0  # 59800 - 30000 - 5000
    assert fila["COES_LIQUIDACION"] == COE_LIQ
    assert fila["COMPRADOR"] == "EXPORTADORA SA"
    assert fila["ESTADO_TRAZABILIDAD"] == "Liquidada parcial"
    assert fila["DIAS_CP_A_LIQUIDACION"] == 73

    assert por_ctg["10100000077"]["ESTADO_TRAZABILIDAD"] == "Descargada sin certificar"
    assert por_ctg[fx.CTG_SIN_CP]["ORIGEN_FILA"] == "CERTIFICADO_SIN_CP"
    assert por_ctg[fx.CTG_SIN_CP]["COES_RETIRO_TRANSFERENCIA"] == fx.COE_TRANSFERENCIA

    sin_ctg = [row for row in traza if not row["CTG"]]
    assert {row["COE_CERTIFICADO"] for row in sin_ctg} == {fx.COE_PREEXISTENTE, COE_NO_AUTORIZADO}


def test_sync_cert_coe_manual(env):
    fake_sheets, _ = env

    result = cert_steps.run_sync_cert_coe(_profile(), coes=[int(fx.COE_PREEXISTENTE)])

    assert result.inserted == 1
    cert = {row["COE"]: row for row in _rows(fake_sheets, "CERT")}
    assert cert[fx.COE_PREEXISTENTE]["FUENTE_DESCUBRIMIENTO"] == "MANUAL"


def test_sync_dic_codigos_keeps_user_rows(env, monkeypatch):
    fake_sheets, _ = env
    fake_sheets.seed("dic_codigos", ["TABLA", "CODIGO", "DESCRIPCION", "FUENTE", "FECHA_SYNC"], [
        ["ESTADO_CPE", "CF", "Confirmada en destino", "USUARIO", ""],
    ])

    cert_steps.run_sync_dic_codigos(_profile())

    rows = {(r["TABLA"], r["CODIGO"]): r for r in _rows(fake_sheets, "dic_codigos")}
    assert rows[("ESTADO_CPE", "CF")]["DESCRIPCION"] == "Confirmada en destino"
    assert rows[("TIPO_CERTIFICADO", "P")]["DESCRIPCION"] == "Deposito"
    assert rows[("CAMPANIA", "2425")]["FUENTE"] == "WSLPG"
    assert rows[("GRANO_WSLPG", "23")]["DESCRIPCION"] == "SOJA"
