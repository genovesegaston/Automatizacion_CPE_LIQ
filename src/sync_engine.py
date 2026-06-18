"""
Motor generico de sincronizacion contra Google Sheets.

Responsabilidades:
- Leer registros existentes.
- Indexar por clave unica.
- Comparar registros nuevos contra existentes.
- Insertar filas nuevas.
- Actualizar filas existentes cuando haya cambios.
- Registrar trazabilidad del proceso.

Este modulo no conoce AFIP directamente.
Solo trabaja con datos normalizados en formato dict.
"""

import argparse
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Tuple

from src.logger import setup_logger
from src.sheets import GoogleSheetsClient


logger = setup_logger()

CPE_ESTADOS_ABIERTOS_DEFAULT = [
    "AC",  # Activa
    "CF",  # Activa con confirmacion de arribo
    "CO",  # Activa con contingencia
    "RE",  # Rechazada
    "PA",  # Pendiente de aceptacion por el productor
    "PO",  # Pendiente de aceptacion por el origen
]

@dataclass
class SyncResult:
    """
    Resultado de una sincronizacion.
    """

    run_id: str
    sheet_name: str
    key_field: str
    inserted: int
    updated: int
    unchanged: int
    errors: int


class SheetSyncEngine:
    """
    Motor generico para sincronizar datos normalizados con una hoja.

    No inserta duplicados.
    Actualiza filas cuando detecta cambios en campos controlados.
    """

    def __init__(self, sheets_client: GoogleSheetsClient):
        self.sheets = sheets_client

    # ========================================================
    # LECTURA E INDEXACION
    # ========================================================

    def get_headers(self, sheet_name: str) -> List[str]:
        """
        Lee encabezados desde la fila 1 de una hoja.
        """

        values = self.sheets.read_range(f"{sheet_name}!1:1")

        if not values:
            raise ValueError(f"La hoja {sheet_name} no tiene encabezados.")

        return values[0]

    def get_existing_rows(
        self,
        sheet_name: str,
    ) -> Tuple[List[str], List[List[Any]]]:
        """
        Lee todos los datos de una hoja.

        Devuelve:
        - headers
        - rows sin incluir encabezado
        """

        values = self.sheets.read_range(f"{sheet_name}!A:ZZ")

        if not values:
            raise ValueError(f"La hoja {sheet_name} esta vacia.")

        headers = values[0]
        rows = values[1:] if len(values) > 1 else []

        return headers, rows

    def build_index(
        self,
        headers: List[str],
        rows: List[List[Any]],
        key_field: str,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Construye un indice por clave unica.

        Ejemplo:
        {
            "123456789": {
                "row_number": 2,
                "data": {
                    "CTG": "123456789",
                    "ESTADO": "ACTIVA"
                }
            }
        }

        row_number:
            Numero real de fila en Google Sheets.
            La fila 1 son encabezados, por eso los datos arrancan en fila 2.
        """

        if key_field not in headers:
            raise ValueError(
                f"La clave {key_field} no existe en encabezados: {headers}"
            )

        key_index = headers.index(key_field)
        index = {}

        for offset, row in enumerate(rows, start=2):
            if key_index >= len(row):
                continue

            key_value = str(row[key_index]).strip()

            if not key_value:
                continue

            row_dict = self.row_to_dict(headers, row)

            index[key_value] = {
                "row_number": offset,
                "data": row_dict,
            }

        return index

    @staticmethod
    def row_to_dict(headers: List[str], row: List[Any]) -> Dict[str, Any]:
        """
        Convierte una fila de Google Sheets en dict usando encabezados.
        """

        result = {}

        for idx, header in enumerate(headers):
            result[header] = row[idx] if idx < len(row) else ""

        return result

    # ========================================================
    # NORMALIZACION Y COMPARACION
    # ========================================================

    @staticmethod
    def normalize_value(value: Any) -> str:
        """
        Normaliza valores para comparacion.

        Google Sheets puede devolver numeros como texto.
        Para esta etapa comparamos en formato string limpio.
        """

        if value is None:
            return ""

        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, sort_keys=True)

        return str(value).strip()

    def record_to_row(
        self,
        headers: List[str],
        record: Dict[str, Any],
    ) -> List[Any]:
        """
        Convierte un dict normalizado en fila respetando el orden de encabezados.

        Si el record no trae una columna, deja celda vacia.
        """

        row = []

        for header in headers:
            value = record.get(header, "")

            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)

            row.append(value)

        return row

    def detect_changes(
        self,
        existing_record: Dict[str, Any],
        new_record: Dict[str, Any],
        fields_to_compare: List[str],
    ) -> Dict[str, Dict[str, Any]]:
        """
        Detecta diferencias entre registro existente y registro nuevo.

        Devuelve:
        {
            "ESTADO": {
                "old": "ACTIVA",
                "new": "CONFIRMADA"
            }
        }
        """

        changes = {}

        for field in fields_to_compare:
            old_value = self.normalize_value(existing_record.get(field, ""))
            new_value = self.normalize_value(new_record.get(field, ""))

            if old_value != new_value:
                changes[field] = {
                    "old": old_value,
                    "new": new_value,
                }

        return changes

    # ========================================================
    # SINCRONIZACION
    # ========================================================

    def sync_records(
        self,
        sheet_name: str,
        key_field: str,
        records: List[Dict[str, Any]],
        fields_to_compare: List[str],
        module_name: str,
    ) -> SyncResult:
        """
        Sincroniza registros contra una hoja.

        Reglas:
        - Si la clave no existe, inserta.
        - Si la clave existe y hay cambios, actualiza fila completa.
        - Si la clave existe y no hay cambios, no hace nada.
        """

        run_id = str(uuid.uuid4())
        start_time = datetime.now().isoformat(timespec="seconds")

        inserted = 0
        updated = 0
        unchanged = 0
        errors = 0

        logger.info(
            "Iniciando sincronizacion. Hoja=%s | Clave=%s | Registros=%s",
            sheet_name,
            key_field,
            len(records),
        )

        try:
            headers, rows = self.get_existing_rows(sheet_name)
            index = self.build_index(headers, rows, key_field)

            rows_to_append = []
            update_requests = []

            now = datetime.now().isoformat(timespec="seconds")

            for record in records:
                try:
                    key_value = self.normalize_value(record.get(key_field))

                    if not key_value:
                        errors += 1
                        logger.warning(
                            "Registro sin clave %s. Se omite. Registro=%s",
                            key_field,
                            record,
                        )
                        continue

                    record["FECHA_SYNC"] = now

                    if key_value not in index:
                        rows_to_append.append(
                            self.record_to_row(headers, record)
                        )
                        inserted += 1
                        continue

                    existing = index[key_value]
                    existing_data = existing["data"]

                    changes = self.detect_changes(
                        existing_record=existing_data,
                        new_record=record,
                        fields_to_compare=fields_to_compare,
                    )

                    if not changes:
                        unchanged += 1
                        continue

                    row_number = existing["row_number"]
                    row_values = self.record_to_row(headers, record)

                    update_requests.append(
                        {
                            "range": f"{sheet_name}!A{row_number}:{self._column_letter(len(headers))}{row_number}",
                            "values": [row_values],
                        }
                    )

                    updated += 1

                    logger.info(
                        "Cambio detectado. Hoja=%s | Clave=%s | Cambios=%s",
                        sheet_name,
                        key_value,
                        changes,
                    )

                except Exception as record_exc:
                    errors += 1
                    logger.exception(
                        "Error procesando registro individual: %s",
                        record_exc,
                    )

            if rows_to_append:
                self.sheets.append_rows(
                    range_name=f"{sheet_name}!A:ZZ",
                    rows=rows_to_append,
                )

            if update_requests:
                self.batch_update_values(update_requests)

            end_time = datetime.now().isoformat(timespec="seconds")

            self.sheets.write_log(
                run_id=run_id,
                fecha_inicio=start_time,
                fecha_fin=end_time,
                modulo=module_name,
                estado="OK" if errors == 0 else "OK_CON_ERRORES",
                insertados=inserted,
                actualizados=updated,
                errores=errors,
                mensaje=(
                    f"Sincronizacion finalizada. "
                    f"Sin cambios={unchanged}."
                ),
            )

            logger.info(
                "Sincronizacion finalizada. Hoja=%s | Insertados=%s | Actualizados=%s | Sin cambios=%s | Errores=%s",
                sheet_name,
                inserted,
                updated,
                unchanged,
                errors,
            )

            return SyncResult(
                run_id=run_id,
                sheet_name=sheet_name,
                key_field=key_field,
                inserted=inserted,
                updated=updated,
                unchanged=unchanged,
                errors=errors,
            )

        except Exception as exc:
            end_time = datetime.now().isoformat(timespec="seconds")

            self.sheets.write_log(
                run_id=run_id,
                fecha_inicio=start_time,
                fecha_fin=end_time,
                modulo=module_name,
                estado="ERROR",
                insertados=inserted,
                actualizados=updated,
                errores=errors + 1,
                mensaje=str(exc),
            )

            logger.exception("Fallo sincronizacion: %s", exc)
            raise

    def batch_update_values(
        self,
        update_requests: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Actualiza multiples rangos en una sola llamada batch.

        Cada item debe tener:
        {
            "range": "CP!A2:J2",
            "values": [[...]]
        }
        """

        body = {
            "valueInputOption": "USER_ENTERED",
            "data": update_requests,
        }

        return self.sheets.service.spreadsheets().values().batchUpdate(
            spreadsheetId=self.sheets.sheet_id,
            body=body,
        ).execute()

    @staticmethod
    def _column_letter(column_number: int) -> str:
        """
        Convierte numero de columna a letra estilo Google Sheets.
        """

        result = ""

        while column_number:
            column_number, remainder = divmod(column_number - 1, 26)
            result = chr(65 + remainder) + result

        return result


# ============================================================
# PRUEBA LOCAL CONTRA GOOGLE SHEETS
# ============================================================

def run_test_sync_cp():
    """
    Prueba controlada del motor de sincronizacion sobre la hoja CP.

    Esta prueba inserta/actualiza registros ficticios.
    No consulta AFIP.
    """

    sheets = GoogleSheetsClient()
    engine = SheetSyncEngine(sheets)

    records = [
        {
            "CTG": "TEST-CTG-001",
            "FECHA_EMISION": "2026-05-21",
            "ESTADO": "ACTIVA",
            "PESO_BRUTO": "30000",
            "PESO_TARA": "10000",
            "PESO_NETO": "20000",
            "FECHA_DESCARGA": "",
            "DESVIO": "NO",
            "RAW_JSON": {
                "origen": "TEST",
                "tipo": "insercion inicial",
            },
        },
        {
            "CTG": "TEST-CTG-002",
            "FECHA_EMISION": "2026-05-21",
            "ESTADO": "CONFIRMADA",
            "PESO_BRUTO": "32000",
            "PESO_TARA": "11000",
            "PESO_NETO": "21000",
            "FECHA_DESCARGA": "2026-05-21",
            "DESVIO": "NO",
            "RAW_JSON": {
                "origen": "TEST",
                "tipo": "insercion inicial",
            },
        },
    ]

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=records,
        fields_to_compare=[
            "ESTADO",
            "PESO_BRUTO",
            "PESO_TARA",
            "PESO_NETO",
            "FECHA_DESCARGA",
            "DESVIO",
        ],
        module_name="TEST_SYNC_CP",
    )

    print("\nPrueba de sincronizacion CP finalizada.")
    print(result)

def run_test_update_cp():
    """
    Prueba controlada de actualizacion.

    Cambia el estado y pesos de TEST-CTG-001.
    Si el motor funciona, no agrega una fila nueva:
    actualiza la fila existente.
    """

    sheets = GoogleSheetsClient()
    engine = SheetSyncEngine(sheets)

    records = [
        {
            "CTG": "TEST-CTG-001",
            "FECHA_EMISION": "2026-05-21",
            "ESTADO": "CONFIRMADA",
            "PESO_BRUTO": "30500",
            "PESO_TARA": "10000",
            "PESO_NETO": "20500",
            "FECHA_DESCARGA": "2026-05-21",
            "DESVIO": "NO",
            "RAW_JSON": {
                "origen": "TEST",
                "tipo": "actualizacion de estado",
            },
        }
    ]

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=records,
        fields_to_compare=[
            "ESTADO",
            "PESO_BRUTO",
            "PESO_TARA",
            "PESO_NETO",
            "FECHA_DESCARGA",
            "DESVIO",
        ],
        module_name="TEST_UPDATE_CP",
    )

    print("\nPrueba de actualizacion CP finalizada.")
    print(result)

def run_test_normalized_cp():
    """
    Prueba integrada:
    raw CP ficticia -> normalizer -> sync engine -> Google Sheets.
    """

    from src.normalizers import normalize_cp

    raw_records = [
        {
            "ctg": "TEST-CTG-NORM-001",
            "fechaEmision": "2026-05-21",
            "estado": "ACTIVA",
            "pesoBruto": 30000,
            "pesoTara": 10000,
            "pesoNeto": 20000,
            "fechaDescarga": "",
            "desvio": "NO",
        },
        {
            "ctg": "TEST-CTG-NORM-002",
            "fechaEmision": "2026-05-21",
            "estado": "CONFIRMADA",
            "pesoBruto": 31000,
            "pesoTara": 10500,
            "pesoNeto": 20500,
            "fechaDescarga": "2026-05-21",
            "desvio": "NO",
        },
    ]

    normalized_records = [
        normalize_cp(raw)
        for raw in raw_records
    ]

    sheets = GoogleSheetsClient()
    engine = SheetSyncEngine(sheets)

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=normalized_records,
        fields_to_compare=[
            "ESTADO",
            "PESO_BRUTO",
            "PESO_TARA",
            "PESO_NETO",
            "FECHA_DESCARGA",
            "DESVIO",
        ],
        module_name="TEST_NORMALIZED_CP",
    )

    print("\nPrueba integrada normalizada CP finalizada.")
    print(result)

def run_sync_lpg_coe(coe: int):
    """
    Consulta una LPG real por COE, la normaliza y la sincroniza contra Google Sheets.

    Flujo:
    1. Consulta WSLPG liquidacionXCoeConsultar.
    2. Normaliza la respuesta.
    3. Inserta o actualiza en hoja LPG usando COE como clave.
    """

    from src.afip_wsn import WslpgClient
    from src.normalizers import normalize_lpg

    wslpg = WslpgClient()

    raw_response = wslpg.consultar_lpg_por_coe(
        coe=coe,
        pdf="N",
    )

    if raw_response.get("errores"):
        raise ValueError(
            f"AFIP devolvio errores para LPG COE {coe}: {raw_response.get('errores')}"
        )

    normalized_record = normalize_lpg(raw_response)

    sheets = GoogleSheetsClient()
    engine = SheetSyncEngine(sheets)

    result = engine.sync_records(
        sheet_name="LPG",
        key_field="COE",
        records=[normalized_record],
        fields_to_compare=[
            "ESTADO",
            "KG",
            "IMPORTE_TOTAL",
            "FECHA_EMISION",
        ],
        module_name="SYNC_LPG_COE",
    )

    print("\nSincronizacion LPG por COE finalizada.")
    print(result)    

def run_sync_lsg_coe(coe: int):
    """
    Consulta una LSG real por COE, la normaliza y la sincroniza contra Google Sheets.

    Flujo:
    1. Consulta WSLPG lsgConsultarXCoe.
    2. Normaliza la respuesta.
    3. Inserta o actualiza en hoja LSG usando COE como clave.
    """

    from src.afip_wsn import WslpgClient
    from src.normalizers import normalize_lsg

    wslpg = WslpgClient()

    raw_response = wslpg.consultar_lsg_por_coe(
        coe=coe,
        pdf="N",
    )

    if raw_response.get("errores"):
        raise ValueError(
            f"AFIP devolvio errores para LSG COE {coe}: {raw_response.get('errores')}"
        )

    normalized_record = normalize_lsg(raw_response)

    sheets = GoogleSheetsClient()
    engine = SheetSyncEngine(sheets)

    result = engine.sync_records(
        sheet_name="LSG",
        key_field="COE",
        records=[normalized_record],
        fields_to_compare=[
            "ESTADO",
            "KG",
            "IMPORTE_TOTAL",
            "FECHA_EMISION",
        ],
        module_name="SYNC_LSG_COE",
    )

    print("\nSincronizacion LSG por COE finalizada.")
    print(result)

def run_sync_cpe_automotor(
    tipo_cpe: int,
    sucursal: int,
    nro_orden: int,
    nro_ctg: int,
):
    """
    Consulta una CPE Automotor real, la normaliza y la sincroniza contra Google Sheets.

    Flujo:
    1. Consulta WSCPE consultarCPEAutomotor.
    2. Normaliza la respuesta.
    3. Inserta o actualiza en hoja CP usando CTG como clave.

    Este proceso solo consulta informacion.
    No emite, no anula, no confirma, no desvia y no modifica estados en AFIP/ARCA.
    """

    from src.afip_wsn import WscpeClient
    from src.normalizers import normalize_cp

    wscpe = WscpeClient()

    raw_response = wscpe.consultar_cpe_automotor(
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
        nro_orden=nro_orden,
        nro_ctg=nro_ctg,
    )

    if raw_response.get("errores"):
        raise ValueError(
            f"AFIP devolvio errores para CPE CTG {nro_ctg}: {raw_response.get('errores')}"
        )

    normalized_record = normalize_cp(raw_response)

    sheets = GoogleSheetsClient()
    engine = SheetSyncEngine(sheets)

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=[normalized_record],
        fields_to_compare=[
            "ESTADO",
            "PESO_BRUTO",
            "PESO_TARA",
            "PESO_NETO",
            "FECHA_DESCARGA",
            "DESVIO",
            "FECHA_VENCIMIENTO",
            "PESO_BRUTO_DESCARGA",
            "PESO_TARA_DESCARGA",
            "PESO_NETO_DESCARGA",
            "CUIT_DESTINO",
            "CUIT_DESTINATARIO",
            "CUIT_TRANSPORTISTA",
            "CUIT_CHOFER",
            "PATENTE_CHASIS",
            "PATENTE_ACOPLADO",
            "COD_GRANO",
            "COSECHA",
            "COD_PROV_ORIGEN",
            "COD_LOC_ORIGEN",
            "COD_PROV_DESTINO",
            "COD_LOC_DESTINO",
            "PLANTA_DESTINO",
            "FECHA_PARTIDA",
        ],
        module_name="SYNC_CPE_AUTOMOTOR",
    )

    print("\nSincronizacion CPE Automotor finalizada.")
    print(result)

def run_sync_cpe_rango(
    tipo_cpe: int,
    sucursal: int,
    desde_nro_orden: int,
    hasta_nro_orden: int,
):
    """
    Consulta y sincroniza CPE Automotor por rango correlativo de nroOrden.

    Flujo:
    1. Recorre desde_nro_orden hasta hasta_nro_orden.
    2. Consulta cada CPE usando tipoCPE + sucursal + nroOrden, sin CTG.
    3. AFIP devuelve el detalle completo, incluyendo CTG.
    4. Normaliza cada respuesta.
    5. Sincroniza contra la hoja CP usando CTG como clave.

    Este proceso solo consulta informacion.
    No emite, no anula, no confirma, no desvia y no modifica estados en AFIP/ARCA.
    """

    from src.afip_wsn import WscpeClient
    from src.normalizers import normalize_cp

    if desde_nro_orden > hasta_nro_orden:
        raise ValueError(
            "El nroOrden inicial no puede ser mayor al nroOrden final."
        )

    wscpe = WscpeClient()

    normalized_records = []
    consultas_ok = 0
    consultas_sin_datos = 0
    consultas_error = 0

    print("\nIniciando sincronizacion CPE por rango.")
    print(f"Tipo CPE: {tipo_cpe}")
    print(f"Sucursal: {sucursal}")
    print(f"Desde nroOrden: {desde_nro_orden}")
    print(f"Hasta nroOrden: {hasta_nro_orden}")

    for nro_orden in range(desde_nro_orden, hasta_nro_orden + 1):
        try:
            print(f"\nConsultando CPE nroOrden={nro_orden}...")

            raw_response = wscpe.consultar_cpe_automotor(
                tipo_cpe=tipo_cpe,
                sucursal=sucursal,
                nro_orden=nro_orden,
                nro_ctg=None,
            )

            errores = raw_response.get("errores")

            if errores:
                consultas_sin_datos += 1
                print(f"AFIP devolvio errores/avisos para nroOrden={nro_orden}:")
                print(json.dumps(errores, indent=4, ensure_ascii=False))
                continue

            normalized_record = normalize_cp(raw_response)

            ctg = normalized_record.get("CTG")

            if not ctg:
                consultas_error += 1
                print(
                    f"Respuesta sin CTG para nroOrden={nro_orden}. "
                    "Se omite para evitar insertar una fila sin clave."
                )
                continue

            normalized_records.append(normalized_record)
            consultas_ok += 1

            print(f"CPE encontrada. nroOrden={nro_orden} | CTG={ctg}")

        except Exception as exc:
            consultas_error += 1
            print(f"Error consultando nroOrden={nro_orden}: {exc}")
            continue

    sheets = GoogleSheetsClient()

    if not normalized_records:
        sheets.write_log(
            modulo="SYNC_CPE_RANGO",
            estado="SIN_DATOS",
            insertados=0,
            actualizados=0,
            errores=consultas_error,
            mensaje=(
                f"Rango sin CPE sincronizables. "
                f"tipoCPE={tipo_cpe}, sucursal={sucursal}, "
                f"desde={desde_nro_orden}, hasta={hasta_nro_orden}, "
                f"sin_datos={consultas_sin_datos}."
            ),
        )

        print("\nNo hubo CPE para sincronizar.")
        print(f"Consultas OK: {consultas_ok}")
        print(f"Consultas sin datos: {consultas_sin_datos}")
        print(f"Consultas con error: {consultas_error}")
        return

    engine = SheetSyncEngine(sheets)

    result = engine.sync_records(
        sheet_name="CP",
        key_field="CTG",
        records=normalized_records,
        fields_to_compare=[
            "ESTADO",
            "PESO_BRUTO",
            "PESO_TARA",
            "PESO_NETO",
            "FECHA_DESCARGA",
            "DESVIO",
            "FECHA_VENCIMIENTO",
            "PESO_BRUTO_DESCARGA",
            "PESO_TARA_DESCARGA",
            "PESO_NETO_DESCARGA",
            "CUIT_DESTINO",
            "CUIT_DESTINATARIO",
            "CUIT_TRANSPORTISTA",
            "CUIT_CHOFER",
            "PATENTE_CHASIS",
            "PATENTE_ACOPLADO",
            "COD_GRANO",
            "COSECHA",
            "COD_PROV_ORIGEN",
            "COD_LOC_ORIGEN",
            "COD_PROV_DESTINO",
            "COD_LOC_DESTINO",
            "PLANTA_DESTINO",
            "FECHA_PARTIDA",
            "REGISTRO_COMPLETO",
            "FUENTE_SYNC",
        ],
        module_name="SYNC_CPE_RANGO",
    )

    print("\nSincronizacion CPE por rango finalizada.")
    print(result)
    print(f"Consultas OK: {consultas_ok}")
    print(f"Consultas sin datos: {consultas_sin_datos}")
    print(f"Consultas con error: {consultas_error}")

def normalize_state_list(states: list[str] | None) -> list[str]:
    """
    Normaliza una lista de estados CPE.

    Si no se informa lista, usa los estados abiertos definidos por Macondo.
    """

    if not states:
        return CPE_ESTADOS_ABIERTOS_DEFAULT.copy()

    normalized = []

    for state in states:
        clean_state = str(state).strip().upper()

        if clean_state:
            normalized.append(clean_state)

    return normalized or CPE_ESTADOS_ABIERTOS_DEFAULT.copy()

def get_oldest_active_cpe_order(
    sheets: GoogleSheetsClient,
    tipo_cpe: int,
    sucursal: int,
    active_states: list[str] | None = None,
) -> int | None:
    """
    Busca en la hoja CP el menor NRO_ORDEN de una CPE activa.

    Criterio:
    - Filtra por TIPO_CPE.
    - Filtra por SUCURSAL.
    - Filtra por ESTADO incluido en active_states.
    - Devuelve el NRO_ORDEN más antiguo.
    - Si no encuentra activas, devuelve None.

    Uso operativo:
    Permite reprocesar desde la carta activa más antigua hasta el último
    nroOrden informado por AFIP, para detectar cambios de estado posteriores.
    """

    if active_states is None:
        active_states = ["AC", "CF", "CO", "RE", "PA", "PO"]

    active_states = normalize_state_list(active_states)

    values = sheets.read_range("CP!A:ZZ")

    if not values:
        raise ValueError("La hoja CP esta vacia o no tiene encabezados.")

    headers = values[0]
    rows = values[1:] if len(values) > 1 else []

    required_columns = [
        "TIPO_CPE",
        "SUCURSAL",
        "NRO_ORDEN",
        "ESTADO",
    ]

    for col in required_columns:
        if col not in headers:
            raise ValueError(
                f"Falta la columna requerida en CP: {col}. "
                "Verificar encabezados de la hoja."
            )

    idx_tipo_cpe = headers.index("TIPO_CPE")
    idx_sucursal = headers.index("SUCURSAL")
    idx_nro_orden = headers.index("NRO_ORDEN")
    idx_estado = headers.index("ESTADO")

    active_orders = []

    for row in rows:
        try:
            row_tipo_cpe = str(row[idx_tipo_cpe]).strip() if idx_tipo_cpe < len(row) else ""
            row_sucursal = str(row[idx_sucursal]).strip() if idx_sucursal < len(row) else ""
            row_nro_orden = str(row[idx_nro_orden]).strip() if idx_nro_orden < len(row) else ""
            row_estado = str(row[idx_estado]).strip().upper() if idx_estado < len(row) else ""

            if not row_nro_orden:
                continue

            if row_tipo_cpe != str(tipo_cpe):
                continue

            if row_sucursal != str(sucursal):
                continue

            if row_estado not in active_states:
                continue

            active_orders.append(int(row_nro_orden))

        except Exception:
            continue

    if not active_orders:
        return None

    return min(active_orders)

def get_last_local_cpe_order(
    sheets: GoogleSheetsClient,
    tipo_cpe: int,
    sucursal: int,
) -> int:
    """
    Busca en la hoja CP el mayor NRO_ORDEN registrado para tipoCPE + sucursal.

    Se usa como fallback cuando no hay CPE activas.
    """

    values = sheets.read_range("CP!A:ZZ")

    if not values:
        raise ValueError("La hoja CP esta vacia o no tiene encabezados.")

    headers = values[0]
    rows = values[1:] if len(values) > 1 else []

    required_columns = [
        "TIPO_CPE",
        "SUCURSAL",
        "NRO_ORDEN",
    ]

    for col in required_columns:
        if col not in headers:
            raise ValueError(
                f"Falta la columna requerida en CP: {col}. "
                "Verificar encabezados de la hoja."
            )

    idx_tipo_cpe = headers.index("TIPO_CPE")
    idx_sucursal = headers.index("SUCURSAL")
    idx_nro_orden = headers.index("NRO_ORDEN")

    local_orders = []

    for row in rows:
        try:
            row_tipo_cpe = str(row[idx_tipo_cpe]).strip() if idx_tipo_cpe < len(row) else ""
            row_sucursal = str(row[idx_sucursal]).strip() if idx_sucursal < len(row) else ""
            row_nro_orden = str(row[idx_nro_orden]).strip() if idx_nro_orden < len(row) else ""

            if not row_nro_orden:
                continue

            if row_tipo_cpe == str(tipo_cpe) and row_sucursal == str(sucursal):
                local_orders.append(int(row_nro_orden))

        except Exception:
            continue

    return max(local_orders) if local_orders else 0

def run_sync_cpe_auto(
    tipo_cpe: int,
    sucursal: int,
    margen_reproceso: int = 5,
    active_states: list[str] | None = None,
    max_rango_auto: int = 500,
):
    """
    Sincroniza CPE Automotor de forma automatica por numeracion correlativa.

    Nueva regla operativa:
    1. Si existen CPE activas en la hoja CP:
       DESDE = menor NRO_ORDEN activo.
    2. Si no existen CPE activas:
       DESDE = ultimo NRO_ORDEN local - margen_reproceso.
    3. HASTA = ultimo NRO_ORDEN informado por AFIP.

    Esto permite mantener actualizadas cartas viejas que siguen activas
    y pueden cambiar de estado, pesos, descarga o resolución.
    """

    from src.afip_wsn import WscpeClient

    if active_states is None:
        active_states = ["AC", "CF", "CO", "RE", "PA", "PO"]

    active_states = normalize_state_list(active_states)

    print("\nIniciando sincronizacion automatica CPE.")
    print(f"Tipo CPE: {tipo_cpe}")
    print(f"Sucursal: {sucursal}")
    print(f"Margen de reproceso fallback: {margen_reproceso}")
    print(f"Estados considerados activos: {', '.join(active_states)}")
    print(f"Maximo rango automatico permitido: {max_rango_auto}")

    sheets = GoogleSheetsClient()

    oldest_active_order = get_oldest_active_cpe_order(
        sheets=sheets,
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
        active_states=active_states,
    )

    ultimo_local = get_last_local_cpe_order(
        sheets=sheets,
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
    )

    print(f"Ultimo nroOrden local detectado en CP: {ultimo_local}")

    if oldest_active_order is not None:
        print(f"CPE activa mas antigua detectada: {oldest_active_order}")
    else:
        print("No se detectaron CPE activas en CP para ese tipoCPE/sucursal.")

    wscpe = WscpeClient()

    response = wscpe.consultar_ultimo_nro_orden_cpe(
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
    )

    if response.get("errores"):
        raise ValueError(
            f"AFIP devolvio errores al consultar ultimo nroOrden: {response.get('errores')}"
        )

    ultimo_afip = response.get("nroOrden")

    if ultimo_afip in (None, ""):
        raise ValueError(
            f"AFIP no devolvio nroOrden en consultarUltNroOrden. Respuesta: {response}"
        )

    ultimo_afip = int(ultimo_afip)

    print(f"Ultimo nroOrden AFIP: {ultimo_afip}")

    if ultimo_afip == 0:
        print("AFIP devolvio nroOrden 0. No hay CPE para sincronizar.")
        sheets.write_log(
            modulo="SYNC_CPE_AUTO",
            estado="SIN_DATOS",
            insertados=0,
            actualizados=0,
            errores=0,
            mensaje=(
                f"AFIP devolvio ultimo nroOrden 0 para "
                f"tipoCPE={tipo_cpe}, sucursal={sucursal}."
            ),
        )
        return

    if oldest_active_order is not None:
        desde = oldest_active_order
        criterio_desde = "CPE_ESTADO_ABIERTO_MAS_ANTIGUA"
    else:
        if ultimo_local == 0:
            desde = max(1, ultimo_afip - margen_reproceso)
            criterio_desde = "PRIMERA_CORRIDA_MARGEN_AFIP"
        else:
            desde = max(1, ultimo_local - margen_reproceso)
            criterio_desde = "ULTIMO_LOCAL_MENOS_MARGEN"

    hasta = ultimo_afip

    if desde > hasta:
        print("No hay rango nuevo para sincronizar.")
        sheets.write_log(
            modulo="SYNC_CPE_AUTO",
            estado="SIN_NOVEDADES",
            insertados=0,
            actualizados=0,
            errores=0,
            mensaje=(
                f"Sin novedades. tipoCPE={tipo_cpe}, sucursal={sucursal}, "
                f"ultimo_local={ultimo_local}, ultimo_afip={ultimo_afip}, "
                f"oldest_active_order={oldest_active_order}."
            ),
        )
        return

    cantidad_a_consultar = hasta - desde + 1

    print(f"Criterio de inicio de rango: {criterio_desde}")
    print(f"Rango automatico definido: {desde} a {hasta}")
    print(f"Cantidad de nroOrden a consultar: {cantidad_a_consultar}")

    if cantidad_a_consultar > max_rango_auto:
        mensaje = (
            f"Rango automatico demasiado grande: {cantidad_a_consultar} consultas. "
            f"Limite configurado: {max_rango_auto}. "
            f"tipoCPE={tipo_cpe}, sucursal={sucursal}, desde={desde}, hasta={hasta}."
        )

        sheets.write_log(
            modulo="SYNC_CPE_AUTO",
            estado="RANGO_EXCESIVO",
            insertados=0,
            actualizados=0,
            errores=1,
            mensaje=mensaje,
        )

        raise ValueError(
            mensaje
            + " Ajustar max_rango_auto o revisar CPE activas antiguas."
        )

    sheets.write_log(
        modulo="SYNC_CPE_AUTO",
        estado="INICIANDO",
        insertados=0,
        actualizados=0,
        errores=0,
        mensaje=(
            f"Iniciando sync automatico CPE. "
            f"tipoCPE={tipo_cpe}, sucursal={sucursal}, "
            f"desde={desde}, hasta={hasta}, "
            f"criterio={criterio_desde}, "
            f"ultimo_local={ultimo_local}, ultimo_afip={ultimo_afip}, "
            f"oldest_active_order={oldest_active_order}, "
            f"active_states={active_states}."
        ),
    )

    run_sync_cpe_rango(
        tipo_cpe=tipo_cpe,
        sucursal=sucursal,
        desde_nro_orden=desde,
        hasta_nro_orden=hasta,
    )                

def run_sync_lpg_html(html_path: str):
    """
    Sincroniza Liquidaciones Primarias de Granos recibidas desde un HTML descargado de ARCA.

    Flujo:
    1. Parsear HTML de ARCA buscarLiquidacionesPendientes.do.
    2. Extraer COE de liquidaciones recibidas.
    3. Consultar WSLPG por cada COE.
    4. Normalizar respuesta.
    5. Insertar o actualizar en hoja LPG usando COE como clave.
    """

    from src.afip_wsn import WslpgClient
    from src.arca_lpg_parser import parse_lpg_recibidas_file
    from src.normalizers import normalize_lpg, normalize_lpg_ajuste

    items = parse_lpg_recibidas_file(html_path)

    print("\nIniciando sincronizacion LPG desde HTML ARCA.")
    print(f"Archivo HTML: {html_path}")
    print(f"Liquidaciones detectadas en HTML: {len(items)}")

    if not items:
        sheets = GoogleSheetsClient()
        sheets.write_log(
            modulo="SYNC_LPG_HTML",
            estado="SIN_DATOS",
            insertados=0,
            actualizados=0,
            errores=0,
            mensaje=f"No se detectaron liquidaciones en HTML: {html_path}",
        )
        print("No se detectaron liquidaciones para sincronizar.")
        return

    wslpg = WslpgClient()

    normalized_records = []
    consultas_ok = 0
    consultas_error = 0
    coes_con_error = []

    for item in items:
        coe = item.coe

        try:
            print(f"\nConsultando LPG por COE={coe}...")

            raw_response = wslpg.consultar_lpg_por_coe(
                coe=int(coe),
                pdf="N",
            )

            if raw_response.get("errores"):
                errores = raw_response.get("errores") or {}
                errores_lista = errores.get("error") or []

                if isinstance(errores_lista, dict):
                    errores_lista = [errores_lista]

                codigos_error = {
                    str(error.get("codigo"))
                    for error in errores_lista
                    if isinstance(error, dict)
                }

                # Error 1861: la liquidacion es un ajuste.
                # En ese caso consultamos con ajusteXCoeConsultar.
                if "1861" in codigos_error:
                    print(f"COE={coe} corresponde a ajuste. Consultando ajusteXCoeConsultar...")

                    raw_response = wslpg.consultar_ajuste_lpg_por_coe(
                        coe=int(coe),
                        pdf="N",
                    )

                    if raw_response.get("errores"):
                        consultas_error += 1
                        coes_con_error.append(
                            {
                                "coe": coe,
                                "tipo": "AJUSTE",
                                "errores": raw_response.get("errores"),
                            }
                        )
                        print(f"AFIP devolvio errores para ajuste COE={coe}:")
                        print(json.dumps(raw_response.get("errores"), indent=4, ensure_ascii=False))
                        continue

                    normalized_record = normalize_lpg_ajuste(raw_response)

                else:
                    consultas_error += 1
                    coes_con_error.append(
                        {
                            "coe": coe,
                            "errores": raw_response.get("errores"),
                        }
                    )
                    print(f"AFIP devolvio errores para COE={coe}:")
                    print(json.dumps(raw_response.get("errores"), indent=4, ensure_ascii=False))
                    continue

            else:
                normalized_record = normalize_lpg(raw_response)

            # Enriquecimiento con datos resumen provenientes del HTML.
            # Aplica tanto a LPG normal como a ajustes.
            normalized_record["FUENTE_SYNC"] = "ARCA_HTML_RECIBIDAS"
            normalized_record["FECHA_EMISION_HTML"] = item.fecha_emision
            normalized_record["CUIT_EMISOR_HTML"] = item.cuit_emisor
            normalized_record["DENOMINACION_HTML"] = item.denominacion
            normalized_record["ESTADO_HTML"] = item.estado
            normalized_record["TIPO_OPERACION_HTML"] = item.tipo_operacion
            normalized_record["LIQ_CODIGO_HTML"] = item.liq_codigo or ""

            normalized_records.append(normalized_record)
            consultas_ok += 1

            print(f"LPG consultada correctamente. COE={coe}")

        except Exception as exc:
            consultas_error += 1
            coes_con_error.append(
                {
                    "coe": coe,
                    "error": str(exc),
                }
            )
            print(f"Error consultando COE={coe}: {exc}")
            continue

    sheets = GoogleSheetsClient()

    if not normalized_records:
        sheets.write_log(
            modulo="SYNC_LPG_HTML",
            estado="ERROR",
            insertados=0,
            actualizados=0,
            errores=consultas_error,
            mensaje=(
                f"No se pudo sincronizar ninguna LPG desde HTML. "
                f"Archivo={html_path}. Errores={coes_con_error}"
            ),
        )
        print("\nNo hubo registros LPG sincronizables.")
        return

    engine = SheetSyncEngine(sheets)

    result = engine.sync_records(
        sheet_name="LPG",
        key_field="COE",
        records=normalized_records,
        fields_to_compare=[
            "ESTADO",
            "KG",
            "IMPORTE_TOTAL",
            "FECHA_EMISION",
            "TIPO_LIQUIDACION",
            "FUENTE_SYNC",
            "ESTADO_HTML",
            "LIQ_CODIGO_HTML",
            "TIPO_AJUSTE",
            "PTO_EMISION",
            "NRO_ORDEN",
            "NRO_CONTRATO",
            "COE_AJUSTADO",
        ],
        module_name="SYNC_LPG_HTML",
    )

    print("\nSincronizacion LPG desde HTML finalizada.")
    print(result)
    print(f"Consultas OK: {consultas_ok}")
    print(f"Consultas con error: {consultas_error}")

    if coes_con_error:
        print("\nCOE con error:")
        print(json.dumps(coes_con_error, indent=4, ensure_ascii=False))

def run_sync_lpg_web(
    fecha_desde: str,
    fecha_hasta: str,
    output_html_path: str = "data/html_lpg_auto.html",
    coe: str = "",
    cuit_emisor: str = "",
    headless: bool = False,
):
    from src.arca_lpg_login_playwright import run_login_and_query

    print("\nIniciando sincronizacion LPG Web ARCA.")
    print(f"Fecha desde: {fecha_desde}")
    print(f"Fecha hasta: {fecha_hasta}")
    print(f"Modo headless: {headless}")

    html_path = run_login_and_query(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        output_path=output_html_path,
        coe=coe,
        cuit_emisor=cuit_emisor,
        headless=headless,
    )

    print("\nHTML obtenido correctamente desde ARCA.")
    print(f"Archivo HTML: {html_path}")

    run_sync_lpg_html(str(html_path))

def run_sync_lpg_web_auto(
    dias_atras: int = 7,
    output_html_path: str = "data/html_lpg_auto.html",
    coe: str = "",
    cuit_emisor: str = "",
    headless: bool = False,
):
    """
    Sincroniza LPG recibidas desde ARCA Web usando rango dinamico.

    Calcula:
        fecha_desde = hoy - dias_atras
        fecha_hasta = hoy

    Formato requerido por ARCA:
        dd/mm/yyyy
    """

    from datetime import datetime, timedelta

    if dias_atras < 0:
        raise ValueError("--dias-atras no puede ser negativo")

    hoy = datetime.now().date()
    fecha_desde_dt = hoy - timedelta(days=dias_atras)

    fecha_desde = fecha_desde_dt.strftime("%d/%m/%Y")
    fecha_hasta = hoy.strftime("%d/%m/%Y")

    print("\nIniciando sincronizacion LPG Web ARCA con rango dinamico.")
    print(f"Dias atras: {dias_atras}")
    print(f"Fecha desde calculada: {fecha_desde}")
    print(f"Fecha hasta calculada: {fecha_hasta}")
    print(f"Modo headless: {headless}")

    run_sync_lpg_web(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        output_html_path=output_html_path,
        coe=coe,
        cuit_emisor=cuit_emisor,
        headless=headless,
    )

def run_update_cpe_lector():
    """
    Actualiza la hoja cpe_lector a partir de la hoja CP.

    Flujo:
    1. Lee CP como base técnica.
    2. Lee padron_cuit como caché opcional de razones sociales.
    3. Lee dic_granos como diccionario COD_GRANO -> NOMBRE_GRANO.
    4. Lee dic_localidades como diccionario provincia/localidad.
    5. Transforma los registros a formato operativo.
    6. Reemplaza completamente la hoja cpe_lector.
    """

    from src.sheets import GoogleSheetsClient
    from src.cpe_lector import (
        CPE_LECTOR_COLUMNS,
        build_cpe_lector_rows,
    )

    print("\nIniciando actualización de cpe_lector.")

    sheets_client = GoogleSheetsClient()

    cp_rows = sheets_client.read_sheet_as_dicts("CP")
    print(f"Registros leídos desde CP: {len(cp_rows)}")

    try:
        padron_rows = sheets_client.read_sheet_as_dicts("padron_cuit")
    except Exception:
        padron_rows = []
        print("No se pudo leer padron_cuit. Se continúa sin razones sociales.")

    try:
        dic_granos_rows = sheets_client.read_sheet_as_dicts("dic_granos")
    except Exception:
        dic_granos_rows = []
        print("No se pudo leer dic_granos. Se continúa con COD_GRANO.")

    try:
        dic_localidades_rows = sheets_client.read_sheet_as_dicts("dic_localidades")
    except Exception:
        dic_localidades_rows = []
        print("No se pudo leer dic_localidades. Se continúa con COD_LOC_ORIGEN.")

    print(f"Registros leídos desde padron_cuit: {len(padron_rows)}")
    print(f"Registros leídos desde dic_granos: {len(dic_granos_rows)}")
    print(f"Registros leídos desde dic_localidades: {len(dic_localidades_rows)}")

    lector_rows = build_cpe_lector_rows(
        cp_rows=cp_rows,
        padron_rows=padron_rows,
        dic_granos_rows=dic_granos_rows,
        dic_localidades_rows=dic_localidades_rows,
    )

    print(f"Registros generados para cpe_lector: {len(lector_rows)}")

    sheets_client.replace_sheet_values(
        sheet_name="cpe_lector",
        headers=CPE_LECTOR_COLUMNS,
        rows=lector_rows,
    )

    print("Hoja cpe_lector actualizada correctamente.")

def run_sync_dic_granos():
    """
    Sincroniza dic_granos desde WSCPE consultarTiposGrano.
    """

    from src.afip_wsn import WscpeClient
    from src.cpe_diccionarios import (
        DIC_GRANOS_COLUMNS,
        normalize_granos_response,
    )
    from src.sheets import GoogleSheetsClient

    print("\nIniciando sincronizacion de dic_granos.")

    client = WscpeClient()
    response = client.consultar_codigos_grano()

    rows = normalize_granos_response(response)

    print(f"Granos normalizados: {len(rows)}")

    sheets_client = GoogleSheetsClient()
    sheets_client.replace_sheet_values(
        sheet_name="dic_granos",
        headers=DIC_GRANOS_COLUMNS,
        rows=rows,
    )

    print("Hoja dic_granos actualizada correctamente.")

def run_sync_dic_localidades(cod_provincia: int | None = None):
    """
    Sincroniza dic_localidades desde WSCPE.

    Si cod_provincia viene informado:
        consulta solo esa provincia.

    Si cod_provincia es None:
        consulta todas las provincias desde consultarProvincias
        y luego consulta localidades por cada una.
    """

    from src.afip_wsn import WscpeClient
    from src.cpe_diccionarios import (
        DIC_LOCALIDADES_COLUMNS,
        normalize_localidades_response,
        normalize_provincias_response,
    )
    from src.sheets import GoogleSheetsClient

    print("\nIniciando sincronizacion de dic_localidades.")

    client = WscpeClient()

    if cod_provincia is not None:
        provincias = [
            {
                "COD_PROVINCIA": str(cod_provincia),
                "NOMBRE_PROVINCIA": "",
            }
        ]
        print(f"Modo provincia única. COD_PROVINCIA={cod_provincia}")
    else:
        print("Consultando provincias WSCPE...")
        provincias_response = client.consultar_provincias()
        provincias = normalize_provincias_response(provincias_response)
        print(f"Provincias detectadas: {len(provincias)}")

    all_rows = []

    for provincia in provincias:
        cod = str(provincia.get("COD_PROVINCIA", "")).strip()
        nombre = str(provincia.get("NOMBRE_PROVINCIA", "")).strip()

        if not cod:
            continue

        print(f"Consultando localidades. Provincia={cod} {nombre}")

        response = client.consultar_localidades_por_provincia(
            cod_provincia=int(cod),
        )

        localidad_rows = normalize_localidades_response(
            response=response,
            cod_provincia=cod,
            nombre_provincia=nombre,
        )

        print(f"Localidades normalizadas para provincia {cod}: {len(localidad_rows)}")

        all_rows.extend(localidad_rows)

    print(f"Total localidades normalizadas: {len(all_rows)}")

    sheets_client = GoogleSheetsClient()
    sheets_client.replace_sheet_values(
        sheet_name="dic_localidades",
        headers=DIC_LOCALIDADES_COLUMNS,
        rows=all_rows,
    )

    print("Hoja dic_localidades actualizada correctamente.")

def run_consultar_padron_cuit(cuit: str):
    """
    Consulta una CUIT puntual en padrón A13 y muestra la respuesta normalizada.
    """

    import json

    from src.padron_cuit import (
        PadronA13Client,
        normalize_padron_response,
    )

    print("\nConsultando padrón CUIT.")
    print(f"CUIT: {cuit}")

    client = PadronA13Client()
    response = client.consultar_cuit(cuit)

    normalized = normalize_padron_response(
        cuit=cuit,
        response=response,
    )

    print("\nRespuesta normalizada:")
    print(json.dumps(normalized, indent=4, ensure_ascii=False))

def run_sync_padron_cuit_from_cp():
    """
    Sincroniza padron_cuit a partir de los CUIT detectados en CP.

    Flujo:
    1. Lee CP.
    2. Extrae CUIT_DESTINO y CUIT_DESTINATARIO únicos.
    3. Lee padron_cuit existente.
    4. Consulta solo CUIT faltantes contra ws_sr_padron_a13.
    5. Actualiza padron_cuit.
    6. Reconstruye cpe_lector.
    """

    import time

    from src.sheets import GoogleSheetsClient
    from src.padron_cuit import (
        PADRON_CUIT_COLUMNS,
        PadronA13Client,
        normalize_padron_response,
        normalize_key,
    )

    print("\nIniciando sincronización de padron_cuit desde CP.")

    sheets_client = GoogleSheetsClient()

    cp_rows = sheets_client.read_sheet_as_dicts("CP")
    print(f"Registros leídos desde CP: {len(cp_rows)}")

    cuit_set = set()

    for row in cp_rows:
        for field in [
            "CUIT_DESTINO",
            "CUIT_DESTINATARIO",
            "CUIT_TRANSPORTISTA",
            "CUIT_TRANSPORTE",
            "CUIT_CHOFER",
        ]:
            cuit = normalize_key(row.get(field, ""))

            if cuit and cuit.isdigit() and len(cuit) == 11:
                cuit_set.add(cuit)

        cuit_list = sorted(cuit_set)
        print(f"CUIT únicos detectados en CP: {len(cuit_list)}")

    try:
        existing_rows = sheets_client.read_sheet_as_dicts("padron_cuit")
    except Exception:
        existing_rows = []
        print("No se pudo leer padron_cuit. Se crea desde cero.")

    existing_index = {}

    for row in existing_rows:
        cuit = normalize_key(row.get("CUIT", ""))

        if cuit:
            existing_index[cuit] = row

    faltantes = [
        cuit
        for cuit in cuit_list
        if cuit not in existing_index
    ]

    print(f"CUIT ya existentes en padron_cuit: {len(existing_index)}")
    print(f"CUIT faltantes a consultar: {len(faltantes)}")

    new_rows = []

    if faltantes:
        client = PadronA13Client()

        for index, cuit in enumerate(faltantes, start=1):
            print(f"Consultando CUIT {index}/{len(faltantes)}: {cuit}")

            try:
                response = client.consultar_cuit(cuit)
                normalized = normalize_padron_response(
                    cuit=cuit,
                    response=response,
                )

                new_rows.append(normalized)

                print(
                    f"CUIT consultado correctamente: {cuit} | "
                    f"{normalized.get('RAZON_SOCIAL', '')}"
                )

            except Exception as exc:
                error_row = {
                    "CUIT": cuit,
                    "RAZON_SOCIAL": "",
                    "TIPO_PERSONA": "",
                    "ESTADO": "ERROR",
                    "FUENTE": "ws_sr_padron_a13",
                    "FECHA_CONSULTA": "",
                    "RAW_JSON": str(exc),
                }

                new_rows.append(error_row)

                print(f"ERROR consultando CUIT {cuit}: {exc}")

            time.sleep(0.2)

    final_index = dict(existing_index)

    for row in new_rows:
        cuit = normalize_key(row.get("CUIT", ""))

        if cuit:
            final_index[cuit] = row

    final_rows = [
        final_index[cuit]
        for cuit in sorted(final_index.keys())
    ]

    print(f"Registros finales en padron_cuit: {len(final_rows)}")

    sheets_client.replace_sheet_values(
        sheet_name="padron_cuit",
        headers=PADRON_CUIT_COLUMNS,
        rows=final_rows,
    )

    print("Hoja padron_cuit actualizada correctamente.")

    print("\nActualizando cpe_lector con razones sociales.")
    run_update_cpe_lector()

def run_inspect_lpg_raw_fields(limit: int = 5):
    """
    Inspecciona los RAW_JSON de la hoja LPG para identificar campos disponibles
    en la respuesta SOAP de liquidaciones.

    Genera un archivo de auditoria en:
        data/lpg_raw_field_audit.txt
    """

    import json
    from pathlib import Path
    from typing import Any

    from src.sheets import GoogleSheetsClient

    print("\nIniciando inspeccion de RAW_JSON de LPG.")

    sheets_client = GoogleSheetsClient()
    lpg_rows = sheets_client.read_sheet_as_dicts("LPG")

    print(f"Registros leidos desde LPG: {len(lpg_rows)}")

    output_path = Path("data/lpg_raw_field_audit.txt")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    keywords = [
        "fecha",
        "coe",
        "grano",
        "producto",
        "kilo",
        "kg",
        "tn",
        "neto",
        "precio",
        "importe",
        "flete",
        "dedu",
        "retenc",
        "percep",
        "ganancia",
        "iva",
        "total",
        "pagar",
        "cbu",
        "condicion",
        "condiciones",
        "emisor",
        "comprador",
        "vendedor",
        "contraparte",
        "razon",
        "cuit",
    ]

    def flatten_json(value: Any, prefix: str = "") -> list[tuple[str, Any]]:
        fields: list[tuple[str, Any]] = []

        if isinstance(value, dict):
            for key, nested_value in value.items():
                path = f"{prefix}.{key}" if prefix else str(key)
                fields.extend(flatten_json(nested_value, path))

        elif isinstance(value, list):
            for index, item in enumerate(value):
                path = f"{prefix}[{index}]"
                fields.extend(flatten_json(item, path))

        else:
            fields.append((prefix, value))

        return fields

    lines: list[str] = []
    inspected = 0

    for row_index, row in enumerate(lpg_rows, start=1):
        raw_json = str(row.get("RAW_JSON", "")).strip()
        coe = str(row.get("COE", "")).strip()

        if not raw_json:
            continue

        try:
            data = json.loads(raw_json)
        except Exception as exc:
            lines.append("=" * 100)
            lines.append(f"FILA LPG: {row_index} | COE: {coe}")
            lines.append(f"ERROR parseando RAW_JSON: {exc}")
            continue

        inspected += 1

        lines.append("=" * 100)
        lines.append(f"FILA LPG: {row_index} | COE: {coe}")
        lines.append("-" * 100)
        lines.append("CAMPOS RELEVANTES DETECTADOS:")
        lines.append("")

        flattened = flatten_json(data)

        relevant_fields = []

        for path, value in flattened:
            path_lower = path.lower()

            if any(keyword in path_lower for keyword in keywords):
                relevant_fields.append((path, value))

        for path, value in relevant_fields:
            value_text = str(value)

            if len(value_text) > 300:
                value_text = value_text[:300] + "..."

            lines.append(f"{path} = {value_text}")

        lines.append("")
        lines.append("PRIMER NIVEL DEL JSON:")
        lines.append("")

        if isinstance(data, dict):
            for key in data.keys():
                lines.append(f"- {key}")

        lines.append("")

        if inspected >= limit:
            break

    output_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")

    print(f"Registros inspeccionados: {inspected}")
    print(f"Archivo generado: {output_path}")

def run_update_lpg_lector():
    """
    Actualiza la hoja LPG_LECTOR a partir de LPG.

    Flujo:
    1. Lee LPG como base tecnica SOAP.
    2. Lee padron_cuit para convertir CUIT_COMPRADOR en contraparte.
    3. Lee dic_granos para convertir COD_GRANO en nombre de grano.
    4. Genera vista operativa LPG_LECTOR.
    """

    from src.sheets import GoogleSheetsClient
    from src.lpg_lector import (
        LPG_LECTOR_COLUMNS,
        build_lpg_lector_rows,
    )

    print("\nIniciando actualizacion de LPG_LECTOR.")

    sheets_client = GoogleSheetsClient()

    lpg_rows = sheets_client.read_sheet_as_dicts("LPG")
    print(f"Registros leidos desde LPG: {len(lpg_rows)}")

    try:
        padron_rows = sheets_client.read_sheet_as_dicts("padron_cuit")
    except Exception:
        padron_rows = []
        print("No se pudo leer padron_cuit. Se continua usando CUIT como contraparte.")

    try:
        dic_granos_rows = sheets_client.read_sheet_as_dicts("dic_granos")
    except Exception:
        dic_granos_rows = []
        print("No se pudo leer dic_granos. Se continua usando COD_GRANO como grano.")

    print(f"Registros leidos desde padron_cuit: {len(padron_rows)}")
    print(f"Registros leidos desde dic_granos: {len(dic_granos_rows)}")

    lector_rows = build_lpg_lector_rows(
        lpg_rows=lpg_rows,
        padron_rows=padron_rows,
        dic_granos_rows=dic_granos_rows,
    )

    print(f"Registros generados para LPG_LECTOR: {len(lector_rows)}")

    sheets_client.replace_sheet_values(
        sheet_name="LPG_LECTOR",
        headers=LPG_LECTOR_COLUMNS,
        rows=lector_rows,
    )

    print("Hoja LPG_LECTOR actualizada correctamente.")

def run_sync_padron_cuit_from_lpg():
    """
    Sincroniza padron_cuit a partir de los CUIT detectados en LPG.

    Toma principalmente:
    - liquidacion.cuitComprador
    - posibles CUIT alternativos en RAW_JSON para ajustes
    """

    import json
    import time

    from src.sheets import GoogleSheetsClient
    from src.padron_cuit import (
        PADRON_CUIT_COLUMNS,
        PadronA13Client,
        normalize_padron_response,
        normalize_key,
    )

    print("\nIniciando sincronizacion de padron_cuit desde LPG.")

    sheets_client = GoogleSheetsClient()

    lpg_rows = sheets_client.read_sheet_as_dicts("LPG")
    print(f"Registros leidos desde LPG: {len(lpg_rows)}")

    def collect_cuits_from_json(value):
        cuits = set()

        if isinstance(value, dict):
            for key, nested_value in value.items():
                key_lower = str(key).lower()

                if "cuit" in key_lower:
                    cuit = normalize_key(nested_value)

                    if cuit and cuit.isdigit() and len(cuit) == 11:
                        cuits.add(cuit)

                cuits.update(collect_cuits_from_json(nested_value))

        elif isinstance(value, list):
            for item in value:
                cuits.update(collect_cuits_from_json(item))

        return cuits

    cuit_set = set()

    for row in lpg_rows:
        raw_json = str(row.get("RAW_JSON", "")).strip()

        if raw_json:
            try:
                data = json.loads(raw_json)
                cuit_set.update(collect_cuits_from_json(data))
            except Exception:
                pass

        for field in [
            "CUIT_COMPRADOR",
            "CUIT_CONTRAPARTE",
            "CUIT_EMISOR",
            "CUIT_VENDEDOR",
        ]:
            cuit = normalize_key(row.get(field, ""))

            if cuit and cuit.isdigit() and len(cuit) == 11:
                cuit_set.add(cuit)

    cuit_list = sorted(cuit_set)
    print(f"CUIT unicos detectados en LPG: {len(cuit_list)}")

    try:
        existing_rows = sheets_client.read_sheet_as_dicts("padron_cuit")
    except Exception:
        existing_rows = []
        print("No se pudo leer padron_cuit. Se crea desde cero.")

    existing_index = {}

    for row in existing_rows:
        cuit = normalize_key(row.get("CUIT", ""))

        if cuit:
            existing_index[cuit] = row

    faltantes = [
        cuit
        for cuit in cuit_list
        if cuit not in existing_index
    ]

    print(f"CUIT ya existentes en padron_cuit: {len(existing_index)}")
    print(f"CUIT faltantes a consultar: {len(faltantes)}")

    new_rows = []

    if faltantes:
        client = PadronA13Client()

        for index, cuit in enumerate(faltantes, start=1):
            print(f"Consultando CUIT {index}/{len(faltantes)}: {cuit}")

            try:
                response = client.consultar_cuit(cuit)

                normalized = normalize_padron_response(
                    cuit=cuit,
                    response=response,
                )

                new_rows.append(normalized)

                print(
                    f"CUIT consultado correctamente: {cuit} | "
                    f"{normalized.get('RAZON_SOCIAL', '')}"
                )

            except Exception as exc:
                error_row = {
                    "CUIT": cuit,
                    "RAZON_SOCIAL": "",
                    "TIPO_PERSONA": "",
                    "ESTADO": "ERROR",
                    "FUENTE": "ws_sr_padron_a13",
                    "FECHA_CONSULTA": "",
                    "RAW_JSON": str(exc),
                }

                new_rows.append(error_row)

                print(f"ERROR consultando CUIT {cuit}: {exc}")

            time.sleep(0.2)

    final_index = dict(existing_index)

    for row in new_rows:
        cuit = normalize_key(row.get("CUIT", ""))

        if cuit:
            final_index[cuit] = row

    final_rows = [
        final_index[cuit]
        for cuit in sorted(final_index.keys())
    ]

    print(f"Registros finales en padron_cuit: {len(final_rows)}")

    sheets_client.replace_sheet_values(
        sheet_name="padron_cuit",
        headers=PADRON_CUIT_COLUMNS,
        rows=final_rows,
    )

    print("Hoja padron_cuit actualizada correctamente desde LPG.")

def run_debug_cpe_sin_cosecha(limit: int = 50):
    """
    Lista CPE con COSECHA vacía y verifica si el RAW_JSON contiene la palabra cosecha.
    """

    import json
    from src.sheets import GoogleSheetsClient

    print("\nDebug CPE sin COSECHA.")

    sheets_client = GoogleSheetsClient()
    cp_rows = sheets_client.read_sheet_as_dicts("CP")

    print(f"Registros leídos desde CP: {len(cp_rows)}")

    sin_cosecha = []

    for row in cp_rows:
        cosecha = str(row.get("COSECHA", "")).strip()

        if not cosecha:
            sin_cosecha.append(row)

    print(f"Registros sin COSECHA: {len(sin_cosecha)}")

    for index, row in enumerate(sin_cosecha[:limit], start=1):
        raw_json = str(row.get("RAW_JSON", "")).strip()
        contiene_cosecha = "cosecha" in raw_json.lower()

        print("-" * 100)
        print(f"Fila sin COSECHA #{index}")
        print(f"CTG: {row.get('CTG', '')}")
        print(f"NRO_ORDEN: {row.get('NRO_ORDEN', '')}")
        print(f"ESTADO: {row.get('ESTADO', '')}")
        print(f"COD_GRANO: {row.get('COD_GRANO', '')}")
        print(f"FECHA_EMISION: {row.get('FECHA_EMISION', '')}")
        print(f"RAW_JSON contiene 'cosecha': {contiene_cosecha}")

        if contiene_cosecha:
            try:
                data = json.loads(raw_json)

                def buscar_cosecha(value, path=""):
                    if isinstance(value, dict):
                        for key, nested in value.items():
                            new_path = f"{path}.{key}" if path else key

                            if str(key).lower() == "cosecha":
                                print(f"Ruta cosecha encontrada: {new_path} = {nested}")

                            buscar_cosecha(nested, new_path)

                    elif isinstance(value, list):
                        for i, item in enumerate(value):
                            buscar_cosecha(item, f"{path}[{i}]")

                buscar_cosecha(data)

            except Exception as exc:
                print(f"No se pudo parsear RAW_JSON: {exc}")

def main():
    """
    CLI de prueba para motor de sincronizacion.

    Comandos:
        python -m src.sync_engine --test-cp
        python -m src.sync_engine --test-update-cp
        python -m src.sync_engine --test-normalized-cp
    """

    parser = argparse.ArgumentParser(
        description="Motor de sincronizacion Google Sheets"
    )

    parser.add_argument(
        "--test-cp",
        action="store_true",
        help="Inserta registros ficticios en CP.",
    )

    parser.add_argument(
        "--test-update-cp",
        action="store_true",
        help="Actualiza registro ficticio existente en CP.",
    )

    parser.add_argument(
        "--test-normalized-cp",
        action="store_true",
        help="Prueba integrada raw CP -> normalizer -> sync engine.",
    )

    parser.add_argument(
        "--sync-lpg-coe",
        type=int,
        help="Consulta una LPG real por COE y la sincroniza en Google Sheets.",
    )
    
    parser.add_argument(
    "--sync-lsg-coe",
    type=int,
    help="Consulta una LSG real por COE y la sincroniza en Google Sheets.",
    )

    parser.add_argument(
        "--sync-cpe-automotor",
        nargs="+",
        metavar="PARAM",
        help=(
            "Consulta una CPE Automotor real y la sincroniza en Google Sheets. "
            "Uso: --sync-cpe-automotor TIPO_CPE SUCURSAL NRO_ORDEN [NRO_CTG]."
        ),
    )
   
    parser.add_argument(
        "--sync-cpe-rango",
        nargs=4,
        metavar=("TIPO_CPE", "SUCURSAL", "DESDE_NRO_ORDEN", "HASTA_NRO_ORDEN"),
        help=(
            "Consulta y sincroniza CPE Automotor por rango correlativo de nroOrden. "
            "Uso: --sync-cpe-rango TIPO_CPE SUCURSAL DESDE HASTA."
        ),
    )   

    parser.add_argument(
        "--sync-cpe-auto",
        nargs=2,
        metavar=("TIPO_CPE", "SUCURSAL"),
        help=(
            "Sincroniza CPE automaticamente usando CPE con estado abierto mas antigua "
            "o ultimo NRO_ORDEN local como fallback."
        ),
    )   
        
    parser.add_argument(
        "--margen-reproceso",
        type=int,
        default=5,
        help=(
            "Cantidad de nroOrden hacia atras a reprocesar si no hay CPE con estado abierto. "
            "Default: 20."
        ),
    )  
    
    parser.add_argument(
        "--estados-activos",
        default="AC,CF,CO,RE,PA,PO",
        help=(
            "Estados considerados abiertos para definir el inicio del rango. "
            "Separar por coma. Default: AC,CF,CO,RE,PA,PO."
        ),
    )

    parser.add_argument(
        "--max-rango-auto",
        type=int,
        default=500,
        help=(
            "Cantidad maxima de nroOrden permitida en sync automatico. "
            "Default: 1000."
        ),
    )
    
    parser.add_argument(
        "--sync-lpg-html",
        help="Sincroniza LPG recibidas desde un HTML descargado de ARCA.",
    )
    
    parser.add_argument(
        "--fecha-desde",
        help="Fecha desde para consulta LPG Web. Formato dd/mm/yyyy.",
    )

    parser.add_argument(
        "--fecha-hasta",
        help="Fecha hasta para consulta LPG Web. Formato dd/mm/yyyy.",
    )

    parser.add_argument(
        "--lpg-output-html",
        default="data/html_lpg_auto.html",
        help="Ruta de salida del HTML descargado desde ARCA.",
    )

    parser.add_argument(
        "--lpg-coe",
        default="",
        help="COE especifico opcional para consulta LPG Web.",
    )
    
    parser.add_argument(
    "--sync-lpg-web",
    action="store_true",
    help="Sincroniza LPG recibidas desde ARCA Web usando Playwright.",
    )
    
    parser.add_argument(
        "--lpg-cuit-emisor",
        default="",
        help="CUIT emisor opcional para consulta LPG Web.",
    )

    parser.add_argument(
        "--headless",
        action="store_true",
        help="Ejecuta Playwright sin ventana visible.",
    )
    
    parser.add_argument(
    "--sync-lpg-web-auto",
    action="store_true",
    help="Sincroniza LPG recibidas desde ARCA Web usando rango dinamico.",
)

    parser.add_argument(
        "--dias-atras",
        type=int,
        default=7,
        help="Cantidad de dias hacia atras para consultar LPG Web. Default: 7.",
    )
    
    parser.add_argument(
    "--update-cpe-lector",
    action="store_true",
    help="Actualiza la hoja cpe_lector desde CP.",
    )
    
    parser.add_argument(
    "--sync-dic-granos",
    action="store_true",
    help="Sincroniza dic_granos desde WSCPE.",
)

    parser.add_argument(
        "--sync-dic-localidades",
        action="store_true",
        help="Sincroniza dic_localidades desde WSCPE.",
    )

    parser.add_argument(
        "--cod-provincia",
        type=int,
        help="Código de provincia opcional para sincronizar localidades de una sola provincia.",
    )

    parser.add_argument(
        "--consultar-padron-cuit",
        help="Consulta una CUIT puntual en padrón A13.",
    )
    
    parser.add_argument(
        "--sync-padron-cuit-from-cp",
        action="store_true",
        help="Sincroniza padron_cuit con CUIT detectados en CP.",
    )
    
    parser.add_argument(
    "--inspect-lpg-raw-fields",
    action="store_true",
    help="Inspecciona RAW_JSON de LPG para detectar campos disponibles.",
)

    parser.add_argument(
        "--inspect-lpg-limit",
        type=int,
        default=5,
        help="Cantidad de registros LPG a inspeccionar.",
    )
    
    parser.add_argument(
        "--update-lpg-lector",
        action="store_true",
        help="Actualiza LPG_LECTOR desde LPG.",
    )
    
    parser.add_argument(
        "--sync-padron-cuit-from-lpg",
        action="store_true",
        help="Sincroniza padron_cuit con CUIT detectados en LPG.",
    )
    
    parser.add_argument(
        "--debug-cpe-sin-cosecha",
        action="store_true",
        help="Lista CPE sin COSECHA y verifica si RAW_JSON contiene cosecha.",
    )
    
    args = parser.parse_args()

    if args.sync_padron_cuit_from_lpg:
        run_sync_padron_cuit_from_lpg()
        return
    
    if args.inspect_lpg_raw_fields:
        run_inspect_lpg_raw_fields(
            limit=args.inspect_lpg_limit,
        )
        return
    
    if args.update_cpe_lector:
        run_update_cpe_lector()
        return

    if args.test_cp:
        run_test_sync_cp()
        return

    if args.test_update_cp:
        run_test_update_cp()
        return

    if args.test_normalized_cp:
        run_test_normalized_cp()
        return
    
    if args.sync_lpg_coe:
        run_sync_lpg_coe(args.sync_lpg_coe)
        return
    
    if args.sync_lsg_coe:
        run_sync_lsg_coe(args.sync_lsg_coe)
        return

    if args.sync_cpe_automotor:
        if len(args.sync_cpe_automotor) not in (3, 4):
            raise ValueError(
                "Uso correcto: --sync-cpe-automotor TIPO_CPE SUCURSAL NRO_ORDEN [NRO_CTG]"
            )

        tipo_cpe = int(args.sync_cpe_automotor[0])
        sucursal = int(args.sync_cpe_automotor[1])
        nro_orden = int(args.sync_cpe_automotor[2])

        nro_ctg = None
        if len(args.sync_cpe_automotor) == 4:
            nro_ctg = int(args.sync_cpe_automotor[3])

        run_sync_cpe_automotor(
            tipo_cpe=tipo_cpe,
            sucursal=sucursal,
            nro_orden=nro_orden,
            nro_ctg=nro_ctg,
        )
        return
    
    if args.sync_cpe_rango:
        tipo_cpe, sucursal, desde_nro_orden, hasta_nro_orden = args.sync_cpe_rango

        run_sync_cpe_rango(
            tipo_cpe=int(tipo_cpe),
            sucursal=int(sucursal),
            desde_nro_orden=int(desde_nro_orden),
            hasta_nro_orden=int(hasta_nro_orden),
        )
        return      
    
    if args.sync_cpe_auto:
        tipo_cpe, sucursal = args.sync_cpe_auto

        active_states = [
            state.strip().upper()
            for state in args.estados_activos.split(",")
            if state.strip()
        ]

        run_sync_cpe_auto(
            tipo_cpe=int(tipo_cpe),
            sucursal=int(sucursal),
            margen_reproceso=int(args.margen_reproceso),
            active_states=active_states,
            max_rango_auto=int(args.max_rango_auto),
        )
        return
    
    if args.sync_lpg_html:
        run_sync_lpg_html(args.sync_lpg_html)
        return
    
    if args.sync_lpg_web:
        if not args.fecha_desde or not args.fecha_hasta:
            raise ValueError("--sync-lpg-web requiere --fecha-desde y --fecha-hasta")

        run_sync_lpg_web(
            fecha_desde=args.fecha_desde,
            fecha_hasta=args.fecha_hasta,
            output_html_path=args.lpg_output_html,
            coe=args.lpg_coe,
            cuit_emisor=args.lpg_cuit_emisor,
            headless=args.headless,
        )
        return
    
    if args.sync_lpg_web_auto:
        run_sync_lpg_web_auto(
            dias_atras=args.dias_atras,
            output_html_path=args.lpg_output_html,
            coe=args.lpg_coe,
            cuit_emisor=args.lpg_cuit_emisor,
            headless=args.headless,
        )
        return
    
    if args.sync_dic_granos:
        run_sync_dic_granos()
        return

    if args.sync_dic_localidades:
        run_sync_dic_localidades(
            cod_provincia=args.cod_provincia,
        )
        return
    
    if args.consultar_padron_cuit:
        run_consultar_padron_cuit(args.consultar_padron_cuit)
        return
    
    if args.sync_padron_cuit_from_cp:
        run_sync_padron_cuit_from_cp()
        return
    
    if args.update_lpg_lector:
        run_update_lpg_lector()
        return
    
    if args.debug_cpe_sin_cosecha:
        run_debug_cpe_sin_cosecha()
        return
            
    parser.print_help()
    
if __name__ == "__main__":
    main()