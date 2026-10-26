"""Valores por defecto: WSDL oficiales de AFIP y parametros de sincronizacion.

Las URLs de WSDL son endpoints publicos y oficiales de AFIP/ARCA (iguales
para cualquier contribuyente), por lo que se mantienen como constantes.
Todo lo que si varia por empresa (CUIT, nombres de hoja, parametros de
negocio) vive en el perfil (ver profile.py) y estos valores solo se usan
como default al crear un perfil nuevo.
"""

from __future__ import annotations

AFIP_WSAA_WSDL = {
    "prod": "https://wsaa.afip.gov.ar/ws/services/LoginCms?WSDL",
    "homo": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms?WSDL",
}

AFIP_WSCPE_WSDL = {
    "prod": "https://cpea-ws.afip.gob.ar/wscpe/services/soap?wsdl",
    "homo": "https://cpea-ws-qaext.afip.gob.ar/wscpe/services/soap?wsdl",
}

AFIP_WSLPG_WSDL = {
    "prod": "https://serviciosjava.afip.gob.ar/wslpg/LpgService?wsdl",
    "homo": "https://fwshomo.afip.gov.ar/wslpg/LpgService?wsdl",
}

AFIP_PADRON_A13_WSDL = {
    "prod": "https://aws.afip.gov.ar/sr-padron/webservices/personaServiceA13?WSDL",
    "homo": "https://awshomo.afip.gov.ar/sr-padron/webservices/personaServiceA13?WSDL",
}

DEFAULT_REQUEST_TIMEOUT_SECONDS = 60

# Estados de CPE considerados "abiertos" (pendientes de completarse) para el
# modo automatico de sincronizacion. Configurable por perfil.
CPE_ESTADOS_ABIERTOS_DEFAULT = ["AC", "CF", "CO", "RE", "PA", "PO"]

# Roles logicos de hoja -> nombre de tab por defecto en el Google Sheet.
# El usuario puede renombrar cualquiera de estos tabs desde la UI sin tocar
# codigo: solo se actualiza este mapeo dentro de su perfil.
DEFAULT_SHEET_NAMES = {
    "cp": "CP",
    "lpg": "LPG",
    "lsg": "LSG",
    "log": "LOG",
    "control": "CONTROL",
    "config": "CONFIG",
    "cpe_lector": "cpe_lector",
    "lpg_lector": "LPG_LECTOR",
    "padron_cuit": "padron_cuit",
    "dic_granos": "dic_granos",
    "dic_localidades": "dic_localidades",
    "cert": "CERT",
    "cert_ctg": "CERT_CTG",
    "cert_lector": "CERT_LECTOR",
    "trazabilidad": "TRAZABILIDAD",
    "dic_codigos": "dic_codigos",
    "dic_plantas": "dic_plantas",
}

# Hoja de Google destino: "prod" usa `google_sheet_id`, "test" usa
# `google_sheet_id_test`. Permite probar cambios contra una copia antes de
# migrar los datos a la hoja de produccion (ver sheets/migration.py).
SHEET_TARGETS = ("prod", "test")

# Roles que se copian de PROD a TEST para preparar una hoja de prueba con los
# datos base que necesitan los pasos de certificados y TRAZABILIDAD.
ROLES_BASE_PARA_TEST = [
    "cp", "lpg", "lsg", "cpe_lector", "lpg_lector",
    "padron_cuit", "dic_granos", "dic_localidades",
]

# Roles que genera el modulo de certificados y que se migran de TEST a PROD
# una vez validados. Incluye padron_cuit porque se completa con los CUIT que
# aparecen en los certificados.
ROLES_CERTIFICADOS = [
    "cert", "cert_ctg", "cert_lector", "trazabilidad",
    "dic_codigos", "dic_plantas", "padron_cuit",
]

DEFAULT_SYNC_PARAMS = {
    "tipo_cpe": 74,
    "sucursal": 0,
    "margen_reproceso": 20,
    "max_rango_auto": 1000,
    "dias_atras_lpg": 10,
    "estados_activos": list(CPE_ESTADOS_ABIERTOS_DEFAULT),
    # Certificados (WSLPG cg*). Fecha desde (dd/mm/yyyy o yyyy-mm-dd) para
    # elegir las campanias a barrer. Vacio = las ultimas `cert_campanias_atras`
    # campanias mas las que ya figuran en CERT y en CP.
    "cert_fecha_desde": "",
    "cert_campanias_atras": 6,
    # Codigos de grano a barrer en la busqueda por saldo. Vacio = todos los
    # granos que informa WSLPG (tipoGranoConsultar).
    "cert_granos": [],
    # Tope de consultas cgConsultarXCoe por corrida automatica.
    "cert_max_consultas": 2000,
}

DEFAULT_OPERATING_HOURS = {"start_hour": 8, "end_hour": 18}
