"""Respuestas de WSLPG cgConsultarXCoe con la estructura del WSDL (contenido de
`oReturn`), ya serializadas como las devuelve `zeep_to_dict`."""

from __future__ import annotations

import json

CUIT_MACONDO = "30708762233"
CUIT_ACOPIO = "30500000001"
CUIT_COMPRADOR = "30600000002"

COE_DEPOSITO = "332000000101"
COE_RETIRO = "332000000102"
COE_PREEXISTENTE = "332000000103"
COE_TRANSFERENCIA = "332000000104"
COE_DEPOSITO_SIN_CP = "332000000105"

CTG_1 = "10100000001"
CTG_2 = "10100000002"
CTG_SIN_CP = "10100000009"


def _autorizacion(coe, estado="AC", fecha="2025-04-10", neto="0.00", bruto=None, mermas=("0.00", "0.00", "0.00")):
    return {
        "ptoEmision": 21,
        "nroOrden": int(coe[-3:]),
        "coe": int(coe),
        "estado": estado,
        "fechaCertificacion": fecha,
        "pesosResumen": {
            "pesoBrutoCertificado": bruto or neto,
            "pesoMermaVolatil": mermas[0],
            "pesoMermaSecado": mermas[1],
            "pesoMermaZarandeo": mermas[2],
            "pesoNetoCertificado": neto,
        },
        "serviciosResumen": {"servicioTotal": "1500.00"},
        "planta": {"nroPlanta": 12345, "cuitTitularPlanta": int(CUIT_ACOPIO), "razonSocialTitularPlanta": "ACOPIO DEL NORTE SA"},
    }


def _cabecera(tipo, coe, cod_grano=23, campania=2425):
    return {
        "tipoCertificado": tipo,
        "ptoEmision": 21,
        "nroOrden": int(coe[-3:]),
        "nroIngBrutoDepositario": 1,
        "titularGrano": "P",
        "cuitDepositante": int(CUIT_MACONDO),
        "codGrano": cod_grano,
        "campania": campania,
    }


def _ctg(nro, kg, merma_secado="100.00"):
    return {
        "nroCTG": int(nro),
        "nroCartaDePorte": f"CP{nro}",
        "pesoNetoConfirmadoDefinitivo": kg,
        "porcentajeSecadoHumedad": "14.50",
        "pesoNetoMermaSecado": merma_secado,
        "pesoNetoMermaZarandeo": "0.00",
        "importeSecado": "2000.00",
        "importeZarandeo": "0.00",
    }


def raw_deposito(kilos_disponible="5000.00", estado="AC"):
    return {
        "autorizacion": _autorizacion(COE_DEPOSITO, estado=estado, neto="59800.00", bruto="60000.00",
                                      mermas=("0.00", "200.00", "0.00")),
        "cabecera": _cabecera("P", COE_DEPOSITO),
        "primaria": {
            "nroActDepositario": 29,
            "ctg": [_ctg(CTG_1, "30000.00"), _ctg(CTG_2, "29800.00")],
            "descripcionTipoGrano": "SOJA",
            "calidad": {"codGrado": "G2", "valorFactor": "100.00"},
        },
        "nroPlanta": 12345,
        "cuitDepositario": int(CUIT_ACOPIO),
        "codProvincia": 3,
        "codLocalidad": 5544,
        "kilosDisponible": kilos_disponible,
        "pdf": "JVBERi0xLjQK" * 50,
        "errores": None,
    }


def raw_retiro():
    return {
        "autorizacion": _autorizacion(COE_RETIRO, fecha="2025-05-02"),
        "cabecera": _cabecera("R", COE_RETIRO),
        "retiroTransferencia": {
            "certificadoDeposito": {"coeCertificadoDeposito": int(COE_DEPOSITO), "pesoNeto": "4800.00"},
            "nroActDepositario": 29,
            "nroCartaPorteAUtilizar": "CP-RETIRO-1",
        },
        "cuitDepositario": int(CUIT_ACOPIO),
        "kilosDisponible": "0.00",
    }


def raw_transferencia():
    return {
        "autorizacion": _autorizacion(COE_TRANSFERENCIA, fecha="2025-05-03"),
        "cabecera": _cabecera("T", COE_TRANSFERENCIA),
        "retiroTransferencia": {
            "certificadoDeposito": {"coeCertificadoDeposito": int(COE_DEPOSITO_SIN_CP), "pesoNeto": "1000.00"},
            "nroActDepositario": 29,
            "cuitReceptor": int(CUIT_COMPRADOR),
        },
        "cuitDepositario": int(CUIT_ACOPIO),
    }


def raw_deposito_sin_cp():
    return {
        "autorizacion": _autorizacion(COE_DEPOSITO_SIN_CP, fecha="2025-03-01", neto="15000.00"),
        "cabecera": _cabecera("P", COE_DEPOSITO_SIN_CP, cod_grano=15),
        "primaria": {"nroActDepositario": 29, "ctg": [_ctg(CTG_SIN_CP, "15000.00", "0.00")]},
        "nroPlanta": 12345,
        "cuitDepositario": int(CUIT_ACOPIO),
        "kilosDisponible": "14000.00",
    }


def raw_preexistente():
    return {
        "autorizacion": _autorizacion(COE_PREEXISTENTE, fecha="2025-01-15"),
        "cabecera": _cabecera("E", COE_PREEXISTENTE),
        "preexistente": {
            "nroPlanta": 12345,
            "tipoCertificadoDepositoPreexistente": 5,
            "nroCertificadoDepositoPreexistente": 777,
            "cacCertificadoDepositoPreexistente": 12345678901234,
            "fechaEmisionCertificadoDepositoPreexistente": "2024-12-20",
            "pesoNeto": "8000.000",
        },
        "cuitDepositario": int(CUIT_ACOPIO),
        "kilosDisponible": "8000.00",
    }


def lpg_row(coe_liq, coe_cert, kg, fecha="2025-06-01"):
    """Fila de la hoja LPG cuya liquidacion liquida `kg` del certificado `coe_cert`."""

    raw = {
        "liquidacion": {
            "cuitComprador": int(CUIT_COMPRADOR),
            "codGrano": 23,
            "certificados": {
                "certificado": [{
                    "tipoCertificadoDeposito": "332",
                    "nroCertificadoDeposito": int(coe_cert),
                    "pesoNeto": kg,
                    "campania": 2425,
                }],
            },
        },
        "autorizacion": {"coe": int(coe_liq), "estado": "AC", "totalPesoNeto": kg},
    }
    return {
        "COE": coe_liq,
        "FECHA_EMISION": fecha,
        "TIPO_LIQUIDACION": "LPG",
        "CUIT_RECEPTOR": CUIT_COMPRADOR,
        "GRANO": "23",
        "KG": kg,
        "RAW_JSON": json.dumps(raw),
    }
