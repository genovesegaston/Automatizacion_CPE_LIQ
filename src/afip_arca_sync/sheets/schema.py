"""Esquema de columnas por rol logico de hoja.

El *nombre* real de cada tab en el Google Sheet del usuario es configurable
por perfil (ver `config/defaults.DEFAULT_SHEET_NAMES` y `Profile.sheet_name`).
Las columnas en cambio reflejan la estructura de los datos que devuelve AFIP
o que genera el propio proceso, por lo que se mantienen fijas por rol.
"""

from __future__ import annotations

from typing import Dict, List

from afip_arca_sync.cert.diccionarios import DIC_CODIGOS_COLUMNS, DIC_PLANTAS_COLUMNS
from afip_arca_sync.cert.lector import CERT_LECTOR_COLUMNS
from afip_arca_sync.cert.normalizers import CERT_COLUMNS, CERT_CTG_COLUMNS
from afip_arca_sync.cert.trazabilidad import TRAZABILIDAD_COLUMNS

SHEET_HEADERS: Dict[str, List[str]] = {
    "cp": [
        "CTG", "FECHA_EMISION", "ESTADO", "PESO_BRUTO", "PESO_TARA", "PESO_NETO",
        "FECHA_DESCARGA", "DESVIO", "FECHA_SYNC", "RAW_JSON", "TIPO_CPE", "SUCURSAL",
        "NRO_ORDEN", "FECHA_VENCIMIENTO", "PESO_BRUTO_DESCARGA", "PESO_TARA_DESCARGA",
        "PESO_NETO_DESCARGA", "CUIT_ORIGEN", "CUIT_DESTINO", "CUIT_DESTINATARIO",
        "CUIT_TRANSPORTISTA", "CUIT_CHOFER", "PATENTE_CHASIS", "PATENTE_ACOPLADO",
        "COD_GRANO", "COSECHA", "COD_PROV_ORIGEN", "COD_LOC_ORIGEN", "COD_PROV_DESTINO",
        "COD_LOC_DESTINO", "PLANTA_DESTINO", "FECHA_PARTIDA",
    ],
    "lpg": [
        "COE", "FECHA_EMISION", "ESTADO", "TIPO_LIQUIDACION", "CUIT_EMISOR",
        "CUIT_RECEPTOR", "GRANO", "KG", "IMPORTE_TOTAL", "FECHA_SYNC", "RAW_JSON",
    ],
    "lsg": [
        "COE", "FECHA_EMISION", "ESTADO", "TIPO_LIQUIDACION", "CUIT_EMISOR",
        "CUIT_RECEPTOR", "GRANO", "KG", "IMPORTE_TOTAL", "FECHA_SYNC", "RAW_JSON",
    ],
    "log": [
        "RUN_ID", "FECHA_HORA_INICIO", "FECHA_HORA_FIN", "MODULO", "ESTADO",
        "INSERTADOS", "ACTUALIZADOS", "ERRORES", "MENSAJE",
    ],
    "control": ["PARAMETRO", "VALOR", "DESCRIPCION", "FECHA_ACTUALIZACION"],
    "config": ["CLAVE", "VALOR", "DESCRIPCION", "ACTIVO"],
    "cpe_lector": [
        "NOMBRE_GRANO", "CAMPAÑA", "NOMBRE_LOCALIDAD", "CTG", "FECHA_EMISION", "ESTADO",
        "PESO_BRUTO_DESCARGA", "PESO_TARA_DESCARGA", "PESO_NETO_DESCARGA", "FECHA_DESCARGA",
        "DESVIO", "NRO_ORDEN", "FECHA_VENCIMIENTO", "PESO_BRUTO", "PESO_TARA", "PESO_NETO",
        "CUIT_DESTINO", "RAZON_SOCIAL_DESTINO", "CUIT_DESTINATARIO", "RAZON_SOCIAL_DESTINATARIO",
        "CUIT_TRANSPORTE", "NOMBRE_TRANSPORTE", "CUIT_CHOFER", "NOMBRE_CHOFER",
        "PATENTE_CHASIS", "PATENTE_ACOPLADO",
    ],
    "padron_cuit": [
        "CUIT", "RAZON_SOCIAL", "TIPO_PERSONA", "ESTADO", "FUENTE", "FECHA_CONSULTA", "RAW_JSON",
    ],
    "dic_granos": ["COD_GRANO", "NOMBRE_GRANO", "FECHA_SYNC"],
    "dic_localidades": ["COD_PROVINCIA", "NOMBRE_PROVINCIA", "COD_LOCALIDAD", "NOMBRE_LOCALIDAD", "FECHA_SYNC"],
    "lpg_lector": [
        "FECHA", "CONTRAPARTE", "CUIT_CONTRAPARTE", "GRANO", "COD_GRANO", "COE",
        "KG_NETOS_LIQUIDADOS", "TN_NETAS_LIQUIDADAS", "PRECIO_VENTA_PROMEDIO", "FLETE",
        "DEDUCCIONES", "RETENCION_GANANCIAS", "RETENCION_IVA", "TOTAL_RETENCIONES",
        "TOTAL_PERCEPCIONES", "TOTAL_OPERACION", "NETO_A_COBRAR", "PAGO_CBU", "PAGO_CC",
    ],
    "cert": list(CERT_COLUMNS),
    "cert_ctg": list(CERT_CTG_COLUMNS),
    "cert_lector": list(CERT_LECTOR_COLUMNS),
    "trazabilidad": list(TRAZABILIDAD_COLUMNS),
    "dic_codigos": list(DIC_CODIGOS_COLUMNS),
    "dic_plantas": list(DIC_PLANTAS_COLUMNS),
}

CONTROL_INITIAL_ROWS = [
    ["VENTANA_DIAS_REPROCESO", "2", "Cantidad de dias hacia atras desde la ultima fecha de emision detectada en cada hoja.", ""],
    ["EJECUCIONES_DIARIAS", "06:00;12:00", "Horarios previstos de ejecucion automatica del proceso.", ""],
    ["REINTENTOS_MAXIMOS", "2", "Cantidad maxima de reintentos ante fallas de AFIP/ARCA, Sheets o conectividad.", ""],
]

CONFIG_INITIAL_ROWS = [
    ["AFIP_ENV", "prod", "Ambiente AFIP/ARCA utilizado por el sistema.", "SI"],
    ["SERVICIO_CPE", "wscpe", "Servicio tecnico WSAA para Carta de Porte Electronica.", "SI"],
    ["SERVICIO_LPG_LSG", "wslpg", "Servicio tecnico WSAA para Liquidacion y Certificacion de Granos.", "SI"],
]
