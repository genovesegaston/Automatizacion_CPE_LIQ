from afip_arca_sync.cert.lector import build_cert_lector_rows
from afip_arca_sync.cert.normalizers import normalize_cert, normalize_cert_ctgs
from afip_arca_sync.cert.trazabilidad import build_trazabilidad_rows

from tests import cert_fixtures as fx

CP = [{"CTG": fx.CTG_1, "FECHA_EMISION": "2025-03-20", "ESTADO": "CN", "PESO_NETO_DESCARGA": "30100"}]


def _estado(raw_deposito, lpg_rows=(), extra_certs=()):
    raws = [raw_deposito, *extra_certs]
    rows = build_trazabilidad_rows(
        cp_rows=CP,
        cert_rows=[normalize_cert(raw) for raw in raws],
        cert_ctg_rows=[row for raw in raws for row in normalize_cert_ctgs(raw)],
        lpg_rows=list(lpg_rows),
    )
    return {row["CTG"]: row for row in rows if row["ORIGEN_FILA"] == "CARTA_DE_PORTE"}[fx.CTG_1]


def test_liquidada_total():
    fila = _estado(fx.raw_deposito(kilos_disponible="0.00"), [fx.lpg_row("1", fx.COE_DEPOSITO, 59800.0)])
    assert fila["ESTADO_TRAZABILIDAD"] == "Liquidada total"
    assert fila["KG_RETIRADOS_TRANSFERIDOS_CERT"] == 0.0


def test_certificado_anulado():
    fila = _estado(fx.raw_deposito(estado="AN"))
    assert fila["ESTADO_TRAZABILIDAD"] == "Certificado anulado"


def test_retirada_usa_retiro_conocido():
    fila = _estado(fx.raw_deposito(kilos_disponible="0.00"), extra_certs=[fx.raw_retiro()])
    assert fila["COES_RETIRO_TRANSFERENCIA"] == fx.COE_RETIRO
    assert fila["KG_RETIRADOS_TRANSFERIDOS_CERT"] == 59800.0
    assert fila["ESTADO_TRAZABILIDAD"] == "Retirada/Transferida"


def test_certificada_con_saldo():
    fila = _estado(fx.raw_deposito(kilos_disponible="59800.00"))
    assert fila["ESTADO_TRAZABILIDAD"] == "Certificada con saldo"


def test_cp_anulada_y_lpg_sin_certificado():
    lpg_sin_cert = {"COE": "330199", "TIPO_LIQUIDACION": "LPG", "KG": "1000", "FECHA_EMISION": "2025-06-01",
                    "RAW_JSON": '{"liquidacion": {"pesoNetoSinCertificado": 1000}}'}
    rows = build_trazabilidad_rows(
        cp_rows=[{**CP[0], "ESTADO": "AN"}], cert_rows=[], cert_ctg_rows=[], lpg_rows=[lpg_sin_cert],
    )
    assert rows[0]["ESTADO_TRAZABILIDAD"] == "Carta de porte anulada"
    assert rows[1]["ORIGEN_FILA"] == "LPG_SIN_CERTIFICADO"
    assert rows[1]["COES_LIQUIDACION"] == "330199"


def test_liquidacion_anulada_no_suma_kilos_ni_figura_sin_certificado():
    # Caso real: ESTADO="AC" en WSLPG pero anulada por contra documento en el portal.
    anulada = {**fx.lpg_row("330132606988", fx.COE_DEPOSITO, 28000.0),
               "ESTADO": "AC", "ESTADO_HTML": "Anulado por Contra Documento COE 330132611939"}
    reemplazo = fx.lpg_row("330132611940", fx.COE_DEPOSITO, 28000.0)
    anulada_sin_cert = {"COE": "330199", "TIPO_LIQUIDACION": "LPG", "KG": "1000", "ESTADO": "AN",
                        "RAW_JSON": '{"liquidacion": {"pesoNetoSinCertificado": 1000}}'}

    fila = _estado(fx.raw_deposito(kilos_disponible="0.00"), [anulada, reemplazo, anulada_sin_cert])

    assert fila["KG_LIQUIDADOS_CERT"] == 28000.0
    assert fila["COES_LIQUIDACION"] == "330132611940"

    # Ni "Liquidada sin certificado" ni "Liquidada (certificado no consultado)" por una anulada.
    assert build_trazabilidad_rows(cp_rows=[], cert_rows=[], cert_ctg_rows=[], lpg_rows=[anulada, anulada_sin_cert]) == []


def test_cert_lector_kg_liquidados_sin_anuladas():
    anulada = {**fx.lpg_row("330132606988", fx.COE_DEPOSITO, 28000.0), "ESTADO_HTML": "Anulado"}
    reemplazo = fx.lpg_row("330132611940", fx.COE_DEPOSITO, 28000.0)

    lector = build_cert_lector_rows([normalize_cert(fx.raw_deposito())], lpg_rows=[anulada, reemplazo])

    assert lector[0]["KG_LIQUIDADOS"] == 28000.0
    assert lector[0]["LIQUIDACIONES"] == "330132611940"
