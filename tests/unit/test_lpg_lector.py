import json

from afip_arca_sync.lpg.lector import build_lpg_lector_rows


def _lpg_row(coe: str) -> dict:
    raw = {
        "liquidacion": {"cuitComprador": "20111111112", "codGrano": "19"},
        "autorizacion": {
            "coe": coe,
            "fechaLiquidacion": "2026-05-21",
            "totalPesoNeto": 20000,
            "operacionConIva": 150000.5,
            "retenciones": {"retencionReturn": [
                {"importeRetencion": 100, "retencion": {"codigoConcepto": "RG"}},
                {"importeRetencion": 50, "retencion": {"codigoConcepto": "RI"}},
            ]},
        },
    }
    return {"COE": coe, "RAW_JSON": json.dumps(raw)}


def test_build_lpg_lector_rows_resolves_contraparte_and_grano():
    padron_rows = [{"CUIT": "20111111112", "RAZON_SOCIAL": "COMPRADOR SA"}]
    dic_granos_rows = [{"COD_GRANO": "19", "NOMBRE_GRANO": "SOJA"}]

    rows = build_lpg_lector_rows([_lpg_row("123")], padron_rows, dic_granos_rows)

    assert len(rows) == 1
    row = rows[0]
    assert row["COE"] == "123"
    assert row["CONTRAPARTE"] == "COMPRADOR SA"
    assert row["CUIT_CONTRAPARTE"] == "20111111112"
    assert row["GRANO"] == "SOJA"
    assert row["KG_NETOS_LIQUIDADOS"] == 20000.0
    assert row["TOTAL_OPERACION"] == 150000.5


def test_build_lpg_lector_rows_falls_back_to_cuit_when_no_padron_match():
    rows = build_lpg_lector_rows([_lpg_row("999")])
    assert rows[0]["CONTRAPARTE"] == "20111111112"


def test_build_lpg_lector_rows_handles_blank_input_without_crashing():
    rows = build_lpg_lector_rows([{"COE": "", "RAW_JSON": ""}])
    assert rows[0]["COE"] == ""
