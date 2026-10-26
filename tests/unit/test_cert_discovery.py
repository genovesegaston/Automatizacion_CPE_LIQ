import json
from datetime import date

from afip_arca_sync.cert import discovery

from tests import cert_fixtures as fx


def test_parse_fecha_accepts_iso_and_sheets_formats():
    assert discovery.parse_fecha("2025-03-10") == date(2025, 3, 10)
    assert discovery.parse_fecha("2025-03-10 08:15:00") == date(2025, 3, 10)
    assert discovery.parse_fecha("2025-03-10T08:15:00-03:00") == date(2025, 3, 10)
    assert discovery.parse_fecha("10/03/2025") == date(2025, 3, 10)
    assert discovery.parse_fecha("10/03/2025 8:15:00") == date(2025, 3, 10)
    assert discovery.parse_fecha("") is None
    assert discovery.parse_fecha("no es fecha") is None


def test_oldest_cp_date():
    rows = [{"FECHA_EMISION": "2025-05-01"}, {"FECHA_EMISION": "15/02/2025"}, {"FECHA_EMISION": ""}]
    assert discovery.oldest_cp_date(rows) == date(2025, 2, 15)
    assert discovery.oldest_cp_date([]) is None


def test_select_campanias_from_ws_codes_with_one_campaign_margin():
    codes = ["2122", "2223", "2324", "2425", "2526", "910"]
    selected = discovery.select_campanias(date(2025, 2, 15), codes, hoy=date(2025, 10, 1))
    # Terminan en 2024 o despues (margen de 1) y no despues del anio proximo.
    assert selected == [2324, 2425, 2526]


def test_select_campanias_fallback_without_ws_codes():
    selected = discovery.select_campanias(date(2025, 2, 15), [], hoy=date(2025, 10, 1))
    # Mismo criterio que con codigos de WSLPG: campanias que terminan en 2024 o despues.
    assert selected == [2324, 2425, 2526]


def test_lpg_cert_links_from_liquidacion_and_ajuste():
    ajuste_raw = {"ajusteUnificado": {"coe": 999, "certificados": {"certificado": [{"coe": int(fx.COE_DEPOSITO), "pesoAjustado": 50}]}}}
    rows = [
        fx.lpg_row("330100000001", fx.COE_DEPOSITO, 30000.0),
        {"COE": "999", "TIPO_LIQUIDACION": "LPG_AJUSTE", "RAW_JSON": json.dumps(ajuste_raw)},
        # Certificado en papel (F1116/A, tipo 5): no es un COE, se ignora.
        {"COE": "330100000002", "RAW_JSON": json.dumps({"liquidacion": {"certificados": {"certificado": {
            "tipoCertificadoDeposito": "5", "nroCertificadoDeposito": 123, "pesoNeto": 10}}}})},
    ]

    links = discovery.lpg_cert_links(rows)

    assert [(link["COE_LIQUIDACION"], link["COE_CERTIFICADO"], link["KG"], link["ES_AJUSTE"]) for link in links] == [
        ("330100000001", fx.COE_DEPOSITO, 30000.0, False),
        ("999", fx.COE_DEPOSITO, 0.0, True),
    ]
    assert links[0]["CUIT_COMPRADOR"] == fx.CUIT_COMPRADOR
    assert discovery.cert_coes_from_lpg(rows) == [fx.COE_DEPOSITO]


def test_certificados_from_saldo_response_single_and_list():
    single = {"certificado": {"coe": 1, "kilosDisponibles": 10}}
    many = {"certificado": [{"coe": 1}, {"coe": 2}, {"coe": None}]}
    assert len(discovery.certificados_from_saldo_response(single)) == 1
    assert len(discovery.certificados_from_saldo_response(many)) == 2
    assert discovery.certificados_from_saldo_response({"errores": {"error": [{"codigo": 1}]}}) == []


def test_codigos_from_response_any_wrapping():
    response = {"campanias": {"codigoDescripcion": [{"codigo": 2425, "descripcion": "2024/2025"}]}}
    assert discovery.codigos_from_response(response) == [{"codigo": "2425", "descripcion": "2024/2025"}]


def test_existing_coes_to_refresh_skips_final_states():
    rows = [
        {"COE": "1", "ESTADO": "AC", "KILOS_DISPONIBLES": 100},
        {"COE": "2", "ESTADO": "AC", "KILOS_DISPONIBLES": 0},
        {"COE": "3", "ESTADO": "AN", "KILOS_DISPONIBLES": 100},
        {"COE": "4", "ESTADO": "AC", "KILOS_DISPONIBLES": ""},
    ]
    assert discovery.existing_coes_to_refresh(rows) == ["1", "4"]


def test_to_float_handles_sheets_locales():
    assert discovery.to_float("1.234,56") == 1234.56
    assert discovery.to_float("1,234.56") == 1234.56
    assert discovery.to_float("59800.00") == 59800.0
    assert discovery.to_float("1.234.567") == 1234567.0
    assert discovery.to_float(42) == 42.0
    assert discovery.to_float("") == 0.0
