import json

from afip_arca_sync.cert.normalizers import (
    CERT_COLUMNS,
    CERT_FIELDS_TO_COMPARE,
    RAW_JSON_MAX_CHARS,
    get_errores,
    normalize_cert,
    normalize_cert_ctgs,
)
from afip_arca_sync.sheets.sync_engine import SheetSyncEngine

from tests import cert_fixtures as fx
from tests.fakes import FakeSheetsClient


def test_normalize_deposito_extracts_weights_ctgs_and_plant():
    record = normalize_cert(fx.raw_deposito(), fuente="SALDO")

    assert set(record) == set(CERT_COLUMNS)
    assert record["COE"] == fx.COE_DEPOSITO
    assert record["TIPO_CERTIFICADO"] == "P"
    assert record["ESTADO"] == "AC"
    assert record["PESO_NETO_CERTIFICADO"] == "59800.00"
    assert record["MERMAS_KG"] == "200.00"
    assert record["KILOS_DISPONIBLES"] == "5000.00"
    assert record["CTGS"] == f"{fx.CTG_1};{fx.CTG_2}"
    assert record["CANT_CTG"] == 2
    assert record["NRO_PLANTA"] == "12345"
    assert record["RAZON_SOCIAL_PLANTA"] == "ACOPIO DEL NORTE SA"
    assert record["COD_GRADO"] == "G2"
    assert record["FUENTE_DESCUBRIMIENTO"] == "SALDO"


def test_normalize_deposito_omits_pdf_from_raw_json():
    record = normalize_cert(fx.raw_deposito())

    assert "JVBERi0" not in record["RAW_JSON"]
    assert json.loads(record["RAW_JSON"])["pdf"] == "[PDF_OMITIDO]"


def test_normalize_retiro_links_to_origin_deposit():
    record = normalize_cert(fx.raw_retiro())

    assert record["TIPO_CERTIFICADO"] == "R"
    assert record["COE_CERT_DEPOSITO_ORIGEN"] == fx.COE_DEPOSITO
    assert record["PESO_NETO_CERTIFICADO"] == "4800.00"
    assert record["NRO_CARTA_PORTE_A_UTILIZAR"] == "CP-RETIRO-1"
    assert record["CTGS"] == ""


def test_normalize_transferencia_keeps_receptor():
    record = normalize_cert(fx.raw_transferencia())

    assert record["TIPO_CERTIFICADO"] == "T"
    assert record["CUIT_RECEPTOR"] == fx.CUIT_COMPRADOR
    assert record["COE_CERT_DEPOSITO_ORIGEN"] == fx.COE_DEPOSITO_SIN_CP


def test_normalize_preexistente_without_ctg_uses_declared_weight():
    record = normalize_cert(fx.raw_preexistente())

    assert record["TIPO_CERTIFICADO"] == "E"
    assert record["CANT_CTG"] == 0
    # pesosResumen trae 0.00 en el fixture: prevalece el peso declarado del preexistente.
    assert record["PESO_NETO_CERTIFICADO"] == "8000.000"
    assert record["NRO_PLANTA"] == "12345"
    assert record["KILOS_DISPONIBLES"] == "8000.00"


def test_normalize_cert_ctgs_one_row_per_carta_de_porte():
    rows = normalize_cert_ctgs(fx.raw_deposito())

    assert [row["CLAVE"] for row in rows] == [f"{fx.COE_DEPOSITO}-{fx.CTG_1}", f"{fx.COE_DEPOSITO}-{fx.CTG_2}"]
    assert rows[0]["PESO_NETO_CONFIRMADO"] == "30000.00"
    assert rows[0]["MERMA_SECADO_KG"] == "100.00"
    assert normalize_cert_ctgs(fx.raw_preexistente()) == []


def test_raw_json_is_truncated_for_huge_certificates():
    raw = fx.raw_deposito()
    raw["primaria"]["ctg"] = [fx._ctg(str(10100000000 + i), "1000.00") for i in range(400)]

    record = normalize_cert(raw)

    assert len(record["RAW_JSON"]) <= RAW_JSON_MAX_CHARS
    assert "DETALLE_EN_HOJA_CERT_CTG" in record["RAW_JSON"]
    assert record["CANT_CTG"] == 400


def test_get_errores_handles_single_and_list():
    assert get_errores({"errores": {"error": {"codigo": "1", "descripcion": "x"}}}) == [{"codigo": "1", "descripcion": "x"}]
    assert get_errores({"errores": None}) == []


def test_ctg_order_from_afip_does_not_change_record():
    # AFIP devuelve primaria.ctg en distinto orden en cada consulta.
    raw = fx.raw_deposito()
    raw_invertido = fx.raw_deposito()
    raw_invertido["primaria"]["ctg"] = list(reversed(raw_invertido["primaria"]["ctg"]))

    record = normalize_cert(raw)
    record_invertido = normalize_cert(raw_invertido)

    assert record_invertido["CTGS"] == record["CTGS"] == f"{fx.CTG_1};{fx.CTG_2}"
    assert [row["CLAVE"] for row in normalize_cert_ctgs(raw_invertido)] == [
        row["CLAVE"] for row in normalize_cert_ctgs(raw)
    ]
    # RAW_JSON conserva el orden de AFIP, pero no se compara: no genera actualizaciones.
    assert "RAW_JSON" not in CERT_FIELDS_TO_COMPARE
    engine = SheetSyncEngine(FakeSheetsClient())
    assert engine.detect_changes(record, record_invertido, CERT_FIELDS_TO_COMPARE) == {}
