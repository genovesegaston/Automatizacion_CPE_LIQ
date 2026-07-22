from afip_arca_sync.lpg.normalizers import normalize_lpg, normalize_lpg_ajuste, normalize_lsg


def test_normalize_lpg_maps_liquidacion_and_autorizacion():
    raw = {
        "liquidacion": {"cuitVendedor": "20111111112", "cuitComprador": "20222222223", "codGrano": "19"},
        "autorizacion": {
            "coe": 330131351678,
            "fechaLiquidacion": "2026-05-21",
            "estado": "AC",
            "totalPesoNeto": 20000,
            "totalNetoAPagar": 150000.50,
        },
    }

    result = normalize_lpg(raw)

    assert result["COE"] == "330131351678"
    assert result["TIPO_LIQUIDACION"] == "LPG"
    assert result["CUIT_EMISOR"] == "20111111112"
    assert result["CUIT_RECEPTOR"] == "20222222223"
    assert result["GRANO"] == "19"
    assert result["KG"] == "20000"
    assert result["IMPORTE_TOTAL"] == "150000.5"


def test_normalize_lpg_ajuste_detects_debito():
    raw = {
        "ajusteUnificado": {
            "ptoEmision": 1,
            "nroOrden": 265639,
            "nroContrato": 999,
            "coeAjustado": 0,
            "ajusteCredito": None,
            "ajusteDebito": {"fechaLiquidacion": "2026-06-01", "totalPesoNeto": 500},
            "totalesUnificados": {"importeNeto": 1000},
            "coe": 330131540695,
            "estado": "AC",
        },
        "pdf": None,
        "errores": None,
    }

    result = normalize_lpg_ajuste(raw)

    assert result["TIPO_LIQUIDACION"] == "LPG_AJUSTE"
    assert result["TIPO_AJUSTE"] == "DEBITO"
    assert result["COE"] == "330131540695"
    assert result["KG"] == "500"
    assert result["IMPORTE_TOTAL"] == "1000"
    assert result["PTO_EMISION"] == "1"


def test_normalize_lpg_ajuste_detects_credito_when_no_debito():
    raw = {
        "ajusteUnificado": {
            "coe": 1,
            "estado": "AC",
            "ajusteCredito": {"fechaLiquidacion": "2026-06-01", "totalPesoNeto": 100},
            "ajusteDebito": None,
            "totalesUnificados": {},
        }
    }

    result = normalize_lpg_ajuste(raw)
    assert result["TIPO_AJUSTE"] == "CREDITO"


def test_normalize_lsg_uses_lpg_shape_and_overrides_tipo():
    raw = {
        "liquidacion": {"cuitVendedor": "20111111112"},
        "autorizacion": {"coe": 123, "estado": "AC"},
    }
    result = normalize_lsg(raw)
    assert result["TIPO_LIQUIDACION"] == "LSG"
    assert result["COE"] == "123"


def test_normalize_lsg_supports_liquidaciones_list_variant():
    raw = {
        "liquidaciones": [
            {
                "liqSecundaria": {"cuitDepositante": "20999999996", "pesoNeto": 750},
                "cabecera": {"coe": 555, "estado": "CONFIRMADA"},
            }
        ]
    }
    result = normalize_lsg(raw)
    assert result["COE"] == "555"
    assert result["ESTADO"] == "CONFIRMADA"
    assert result["CUIT_EMISOR"] == "20999999996"
    assert result["KG"] == "750"
