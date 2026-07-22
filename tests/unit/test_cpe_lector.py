from afip_arca_sync.cpe.lector import build_cpe_lector_rows


def test_build_cpe_lector_rows_enriches_with_padron_and_granos():
    cp_rows = [{
        "CTG": "123", "ESTADO": "AC", "COD_GRANO": "19", "COSECHA": "2025/2026",
        "CUIT_DESTINO": "20111111112", "CUIT_TRANSPORTISTA": "20222222223",
        "COD_PROV_ORIGEN": "1", "COD_LOC_ORIGEN": "100",
    }]
    padron_rows = [
        {"CUIT": "20111111112", "RAZON_SOCIAL": "ACOPIADOR SA"},
        {"CUIT": "20222222223", "RAZON_SOCIAL": "TRANSPORTES SRL"},
    ]
    dic_granos_rows = [{"COD_GRANO": "19", "NOMBRE_GRANO": "SOJA"}]
    dic_localidades_rows = [{"COD_PROVINCIA": "1", "COD_LOCALIDAD": "100", "NOMBRE_LOCALIDAD": "LAS LAJITAS"}]

    rows = build_cpe_lector_rows(cp_rows, padron_rows, dic_granos_rows, dic_localidades_rows)

    assert len(rows) == 1
    row = rows[0]
    assert row["NOMBRE_GRANO"] == "SOJA"
    assert row["NOMBRE_LOCALIDAD"] == "LAS LAJITAS"
    assert row["RAZON_SOCIAL_DESTINO"] == "ACOPIADOR SA"
    assert row["NOMBRE_TRANSPORTE"] == "TRANSPORTES SRL"
    assert row["CAMPAÑA"] == "2025/2026"


def test_build_cpe_lector_rows_falls_back_to_code_when_unknown():
    cp_rows = [{"CTG": "1", "COD_GRANO": "999"}]
    rows = build_cpe_lector_rows(cp_rows)
    assert rows[0]["NOMBRE_GRANO"] == "999"


def test_build_cpe_lector_rows_skips_fully_empty_rows():
    assert build_cpe_lector_rows([{}]) == []
