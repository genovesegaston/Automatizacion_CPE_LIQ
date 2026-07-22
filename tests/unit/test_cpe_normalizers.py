from afip_arca_sync.cpe.normalizers import normalize_cp


def _raw_cp(**overrides):
    base = {
        "cabecera": {
            "nroCTG": "123456789",
            "fechaEmision": "2026-05-21",
            "estado": "AC",
            "tipoCartaPorte": 74,
            "sucursal": 0,
            "nroOrden": 5828,
            "fechaVencimiento": "2026-05-25",
            "fechaInicioEstado": "",
        },
        "origen": {"cuit": "20111111112", "codProvincia": "1", "codLocalidad": "100"},
        "datosCarga": {
            "pesoBruto": 30000,
            "pesoTara": 10000,
            "codGrano": "19",
            "cosecha": "2025/2026",
        },
        "destino": {"cuit": "20222222223", "codProvincia": "2", "codLocalidad": "200", "planta": "5"},
        "destinatario": {"cuit": "20333333334"},
        "transporte": {
            "cuitTransportista": "20444444445",
            "cuitChofer": "20555555556",
            "dominio": ["AB123CD", "EF456GH"],
            "fechaHoraPartida": "2026-05-21T10:00:00",
        },
        "pdf": "base64contentaqui",
    }
    base.update(overrides)
    return base


def test_normalize_cp_maps_all_expected_columns():
    result = normalize_cp(_raw_cp())

    assert result["CTG"] == "123456789"
    assert result["ESTADO"] == "AC"
    assert result["PESO_BRUTO"] == "30000"
    assert result["PESO_TARA"] == "10000"
    assert result["PESO_NETO"] == "20000"
    assert result["PATENTE_CHASIS"] == "AB123CD"
    assert result["PATENTE_ACOPLADO"] == "EF456GH"
    assert result["COD_GRANO"] == "19"
    assert result["COSECHA"] == "2025/2026"
    assert result["CUIT_DESTINO"] == "20222222223"
    assert result["PLANTA_DESTINO"] == "5"


def test_normalize_cp_omits_pdf_from_raw_json():
    result = normalize_cp(_raw_cp())
    assert "base64contentaqui" not in result["RAW_JSON"]
    assert "[PDF_OMITIDO]" in result["RAW_JSON"]


def test_normalize_cp_peso_neto_blank_when_weights_missing():
    raw = _raw_cp()
    raw["datosCarga"]["pesoBruto"] = ""
    result = normalize_cp(raw)
    assert result["PESO_NETO"] == ""


def test_normalize_cp_cosecha_falls_back_to_deep_search():
    raw = _raw_cp()
    del raw["datosCarga"]["cosecha"]
    raw["algunOtroNivel"] = {"cosecha": "2024/2025"}
    result = normalize_cp(raw)
    assert result["COSECHA"] == "2024/2025"


def test_normalize_cp_single_dominio_leaves_acoplado_empty():
    raw = _raw_cp()
    raw["transporte"]["dominio"] = ["SOLOCHASIS"]
    result = normalize_cp(raw)
    assert result["PATENTE_CHASIS"] == "SOLOCHASIS"
    assert result["PATENTE_ACOPLADO"] == ""
