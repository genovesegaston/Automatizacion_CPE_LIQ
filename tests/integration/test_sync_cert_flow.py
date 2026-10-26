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
        self.campanias = [2425]
        self.saldos_por_grano = {23: [
            {"coe": int(fx.COE_DEPOSITO), "kilosDisponibles": 5000},
            {"coe": int(fx.COE_PREEXISTENTE), "kilosDisponibles": 8000},
        ]}
        self.granos = [{"codigo": 23, "descripcion": "SOJA"}, {"codigo": 15, "descripcion": "TRIGO PAN"}]
        self.certs = {
            fx.COE_DEPOSITO: fx.raw_deposito(),
            fx.COE_PREEXISTENTE: fx.raw_preexistente(),
            fx.COE_TRANSFERENCIA: fx.raw_transferencia(),
            fx.COE_DEPOSITO_SIN_CP: fx.raw_deposito_sin_cp(),
        }

    def consultar_campanias(self):
        return {"campanias": {"codigoDescripcion": [
            {"codigo": code, "descripcion": f"20{str(code)[:2]}/20{str(code)[2:]}"} for code in self.campanias
        ]}}

    def consultar_tipos_grano(self):
        return {"granos": {"codigoDescripcion": list(self.granos)}}

    def buscar_cert_con_saldo_disponible(self, cod_grano, campania, **kwargs):
        self.busquedas.append((cod_grano, campania))
        if cod_grano in self.saldos_por_grano:
            return {"certificado": list(self.saldos_por_grano[cod_grano])}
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


def _cert_row(**values):
    row = {column: "" for column in CERT_COLUMNS}
    row.update(values)
    return [row[column] for column in CERT_COLUMNS]


def test_sync_cert_auto_default_barre_ultimas_campanias_y_las_de_cert_y_cp(env):
    fake_sheets, fake_ws = env
    fake_ws.campanias = [1718, 1819, 1920, 2021, 2122, 2223, 2324, 2425, 2526, 2627]
    fake_sheets.seed("CERT", list(CERT_COLUMNS), [
        _cert_row(COE=fx.COE_TRANSFERENCIA, TIPO_CERTIFICADO="T", ESTADO="AC", CAMPANIA="1920"),
    ])

    cert_steps.run_sync_cert_auto(_profile())

    # Ultimas 6 campanias de WSLPG + 1920 (CERT) + 2425 (CP), sin depender de la CP mas antigua.
    assert sorted({campania for _, campania in fake_ws.busquedas}) == [1920, 2122, 2223, 2324, 2425, 2526, 2627]
    inicio = next(log for log in fake_sheets.logs if log["estado"] == "INICIANDO")
    assert "ULTIMAS_6_CAMPANIAS_WSLPG" in inicio["mensaje"] and "CERT=[1920]" in inicio["mensaje"]


def test_sync_cert_auto_fecha_desde_explicita_override(env):
    fake_sheets, fake_ws = env
    fake_ws.campanias = [1718, 1819, 1920, 2021, 2122, 2223, 2324, 2425, 2526, 2627]

    cert_steps.run_sync_cert_auto(_profile(), fecha_desde="01/01/2022")

    assert sorted({campania for _, campania in fake_ws.busquedas}) == [2021, 2122, 2223, 2324, 2425, 2526, 2627]
    inicio = next(log for log in fake_sheets.logs if log["estado"] == "INICIANDO")
    assert "FECHA_DESDE=2022-01-01 (PARAMETRO_FECHA_DESDE)" in inicio["mensaje"]


def test_sync_cert_auto_no_reconsulta_certificados_con_el_mismo_saldo(env):
    fake_sheets, fake_ws = env
    fake_ws.saldos_por_grano[23].append({"coe": int(fx.COE_TRANSFERENCIA), "kilosDisponibles": "1000.00"})
    fake_sheets.seed("CERT", list(CERT_COLUMNS), [
        # Mismo saldo que la busqueda: no se consulta (aunque tambien figure en LPG).
        _cert_row(COE=fx.COE_DEPOSITO, TIPO_CERTIFICADO="P", ESTADO="AC", KILOS_DISPONIBLES=5000, COD_GRADO="G2"),
        # Saldo distinto: se consulta.
        _cert_row(COE=fx.COE_PREEXISTENTE, TIPO_CERTIFICADO="E", ESTADO="AC", KILOS_DISPONIBLES=7000),
        # Mismo saldo, pero su deposito de origen no esta en CERT: se sigue la cadena.
        _cert_row(COE=fx.COE_TRANSFERENCIA, TIPO_CERTIFICADO="T", ESTADO="AC", KILOS_DISPONIBLES=1000,
                  COE_CERT_DEPOSITO_ORIGEN=fx.COE_DEPOSITO_SIN_CP, FUENTE_DESCUBRIMIENTO="SALDO"),
    ])

    cert_steps.run_sync_cert_auto(_profile())

    assert sorted(fake_ws.consultados) == sorted([fx.COE_PREEXISTENTE, fx.COE_DEPOSITO_SIN_CP, COE_NO_AUTORIZADO])
    cert = {row["COE"]: row for row in _rows(fake_sheets, "CERT")}
    assert cert[fx.COE_DEPOSITO_SIN_CP]["FUENTE_DESCUBRIMIENTO"] == "ENCADENADO"
    assert cert[fx.COE_PREEXISTENTE]["KILOS_DISPONIBLES"] == "8000.00"
    resumen = next(log for log in fake_sheets.logs if log["modulo"] == "SYNC_CERT_AUTO" and log["estado"] != "INICIANDO")
    assert "sin cambios de saldo (no consultados)=2" in resumen["mensaje"]


def test_sync_cert_auto_sin_cambios_no_consulta_ningun_coe(env):
    fake_sheets, fake_ws = env
    fake_sheets.seed("LPG", ["COE", "RAW_JSON"], [])
    fake_sheets.seed("CERT", list(CERT_COLUMNS), [
        _cert_row(COE=fx.COE_DEPOSITO, TIPO_CERTIFICADO="P", ESTADO="AC", KILOS_DISPONIBLES=5000, COD_GRADO="G2"),
        _cert_row(COE=fx.COE_PREEXISTENTE, TIPO_CERTIFICADO="E", ESTADO="AC", KILOS_DISPONIBLES=8000),
    ])

    assert cert_steps.run_sync_cert_auto(_profile()) is None

    assert fake_ws.consultados == []
    assert fake_sheets.logs[-1]["estado"] == "OK"
    assert "no consultados)=2" in fake_sheets.logs[-1]["mensaje"]


def test_vistas_y_diccionarios_dejan_fila_en_log(env):
    fake_sheets, _ = env
    profile = _profile()

    cert_steps.run_sync_dic_codigos(profile)
    cert_steps.run_update_cert_lector(profile)

    logs = {log["modulo"]: log for log in fake_sheets.logs}
    # El fake no implementa las tablas de tipos de certificado ni de grados.
    assert logs["SYNC_DIC_CODIGOS"]["estado"] == "OK_CON_ERRORES"
    assert "TIPO_CERT_DEPOSITO" in logs["SYNC_DIC_CODIGOS"]["mensaje"] and logs["SYNC_DIC_CODIGOS"]["errores"] == 2
    assert logs["UPDATE_CERT_LECTOR"]["estado"] == "OK"


def test_inspect_cert_raw_compara_granos_sin_tildes_ni_puntuacion(env, isolated_home):
    fake_sheets, fake_ws = env
    fake_ws.granos = [
        {"codigo": 2, "descripcion": "MAIZ"},
        {"codigo": 30, "descripcion": "COLZA  00    CANOLA"},
        {"codigo": 23, "descripcion": "SOJA"},
    ]
    fake_sheets.seed("dic_granos", ["COD_GRANO", "NOMBRE_GRANO"], [
        ["2", "Maíz"], ["30", "Colza 00 / Canola"], ["23", "Girasol"],
    ])

    path = cert_steps.run_inspect_cert_raw(_profile(), limit=1)

    assert "diferencias=1" in path.read_text(encoding="utf-8")
    assert "23: WSLPG='SOJA' vs dic_granos='Girasol'" in path.read_text(encoding="utf-8")
    assert "diferencias de granos=1" in fake_sheets.logs[-1]["mensaje"]
