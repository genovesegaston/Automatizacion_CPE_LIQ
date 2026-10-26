"""Descubrimiento de certificados de granos para un depositante.

WSLPG no tiene un metodo que liste todos los certificados de un CUIT. Para
cubrir todos los certificados disponibles (con o sin CTG, liquidados o no)
se combinan estas fuentes:

1. LPG: cada liquidacion trae en `liquidacion.certificados.certificado[]` los
   certificados que liquido. Con `tipoCertificadoDeposito = 332`
   (certificado electronico) `nroCertificadoDeposito` es el COE del
   certificado. Los ajustes traen `certificados.certificado[].coe`.
2. SALDO: `cgBuscarCertConSaldoDisponible` por cada par grano x campania.
   Devuelve todos los certificados con saldo del depositante (depositos,
   transferencias recibidas, preexistentes), tengan o no CTG.
3. ENCADENADO: el certificado de deposito de origen de cada retiro o
   transferencia (`coeCertificadoDeposito`).
4. EXISTENTE: los certificados ya guardados en CERT que siguen activos y con
   saldo, para actualizar su saldo aunque ya no aparezcan en la busqueda.
   Los que la busqueda por saldo informa con el mismo saldo que CERT no se
   vuelven a consultar (ver `coes_con_saldo_sin_cambios`).

Este modulo no consulta AFIP ni escribe en Google Sheets: solo transforma datos.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional

from afip_arca_sync.common.text_utils import first_available, normalize_comparable, normalize_key, normalize_text

FUENTE_LPG = "LPG"
FUENTE_SALDO = "SALDO"
FUENTE_ENCADENADO = "ENCADENADO"
FUENTE_EXISTENTE = "EXISTENTE"
FUENTE_MANUAL = "MANUAL"

TIPO_CERT_DEPOSITO_ELECTRONICO = "332"

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%d/%m/%Y",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y",
)


def parse_fecha(value: Any) -> Optional[date]:
    """Interpreta fechas en formato ISO (SOAP) o dd/mm/yyyy (Google Sheets es-AR)."""

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = normalize_text(value)
    if not text:
        return None

    # Descarta zona horaria / fracciones de segundo: "2025-03-10T08:00:00-03:00".
    candidates = [text, text[:19], text[:10]]

    for candidate in candidates:
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue

    return None


def parse_raw_json(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    text = normalize_text(value)
    if not text:
        return {}
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def oldest_cp_date(cp_rows: Iterable[Dict[str, Any]]) -> Optional[date]:
    """Fecha de emision de la Carta de Porte mas antigua registrada en CP."""

    fechas = [parse_fecha(row.get("FECHA_EMISION")) for row in cp_rows]
    fechas = [fecha for fecha in fechas if fecha]
    return min(fechas) if fechas else None


# -- campanias --------------------------------------------------------------
def campania_start_year(code: Any) -> Optional[int]:
    """Anio de inicio de una campania WSLPG (ej. 2425 -> 2024, 910 -> 2009)."""

    text = normalize_key(code)
    if not text.isdigit() or len(text) not in (3, 4):
        return None

    first_two = int(text[:-2])
    return (1900 if first_two > 80 else 2000) + first_two


def campania_code(start_year: int) -> int:
    return (start_year % 100) * 100 + (start_year + 1) % 100


def select_campanias(
    fecha_desde: date,
    campanias_disponibles: Iterable[Any] = (),
    hoy: Optional[date] = None,
    margen_campanias: int = 1,
) -> List[int]:
    """Campanias a barrer: las que terminan en el anio de `fecha_desde` o despues.

    Se agrega `margen_campanias` campanias mas antiguas porque un certificado
    con saldo pudo emitirse antes de la primera Carta de Porte registrada.
    Si WSLPG no informa campanias se generan desde los anios calendario.
    """

    hoy = hoy or date.today()
    min_end_year = fecha_desde.year - margen_campanias

    codes: set[int] = set()
    for code in campanias_disponibles:
        start = campania_start_year(code)
        if start is None:
            continue
        if min_end_year <= start + 1 <= hoy.year + 1:
            codes.add(int(normalize_key(code)))

    if not codes:
        codes = {campania_code(year) for year in range(min_end_year - 1, hoy.year + 1)}

    return sorted(codes)


def campanias_recientes(
    campanias_disponibles: Iterable[Any] = (),
    cantidad: int = 6,
    hoy: Optional[date] = None,
) -> List[int]:
    """Las `cantidad` campanias mas recientes que ya empezaron (anio de inicio <= hoy).

    Se toman de las que informa WSLPG (campaniasConsultar); si no informa
    ninguna se generan desde los anios calendario.
    """

    hoy = hoy or date.today()
    por_inicio: Dict[int, int] = {}

    for code in campanias_disponibles:
        start = campania_start_year(code)
        if start is not None and start <= hoy.year:
            por_inicio[start] = int(normalize_key(code))

    if not por_inicio:
        por_inicio = {year: campania_code(year) for year in range(hoy.year - cantidad + 1, hoy.year + 1)}

    inicios = sorted(por_inicio)[-cantidad:] if cantidad > 0 else []
    return [por_inicio[start] for start in inicios]


def campanias_from_rows(rows: Iterable[Dict[str, Any]], keys: List[str], hoy: Optional[date] = None) -> List[int]:
    """Campanias (ya empezadas) que figuran en las filas de una hoja, ej. CERT.CAMPANIA o CP.COSECHA."""

    hoy = hoy or date.today()
    codes = set()

    for row in rows:
        code = normalize_key(first_available(row, keys))
        start = campania_start_year(code)
        if start is not None and start <= hoy.year:
            codes.add(int(code))

    return sorted(codes, key=campania_start_year)


# -- LPG -> certificados ------------------------------------------------------
def _iter_certificados(value: Any) -> Iterable[Dict[str, Any]]:
    """Recorre el JSON y devuelve cada item dentro de un nodo `certificados`."""

    if isinstance(value, dict):
        for key, nested in value.items():
            if key == "certificados":
                items = nested.get("certificado") if isinstance(nested, dict) else nested
                if isinstance(items, dict):
                    items = [items]
                for item in items or []:
                    if isinstance(item, dict):
                        yield item
            else:
                yield from _iter_certificados(nested)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_certificados(item)


def es_liquidacion_anulada(row: Dict[str, Any]) -> bool:
    """True si la fila de LPG es una liquidacion anulada.

    WSLPG puede seguir informando ESTADO="AC" en una liquidacion anulada por
    contra documento; en ese caso la anulacion solo figura en el portal
    (ESTADO_HTML="Anulado por Contra Documento COE ...").
    """

    return (
        normalize_comparable(row.get("ESTADO")) == "AN"
        or "ANULAD" in normalize_comparable(row.get("ESTADO_HTML"))
    )


def lpg_cert_links(lpg_rows: Iterable[Dict[str, Any]], incluir_anuladas: bool = False) -> List[Dict[str, Any]]:
    """Vinculos liquidacion -> certificado extraidos del RAW_JSON de la hoja LPG.

    Cada vinculo: {COE_LIQUIDACION, COE_CERTIFICADO, KG, ES_AJUSTE, FECHA,
    CUIT_COMPRADOR}. En liquidaciones `KG` son los kilos del certificado
    aplicados a esa liquidacion; en ajustes se informa el COE sin kilos (el
    ajuste no cambia los kilos certificados liquidados).

    Las liquidaciones anuladas se omiten (no liquidan kilos), salvo con
    `incluir_anuladas=True`.
    """

    links: List[Dict[str, Any]] = []

    for row in lpg_rows:
        if not incluir_anuladas and es_liquidacion_anulada(row):
            continue

        data = parse_raw_json(row.get("RAW_JSON"))
        if not data:
            continue

        es_ajuste = "ajusteUnificado" in data or normalize_text(row.get("TIPO_LIQUIDACION")).endswith("AJUSTE")
        coe_liq = normalize_key(row.get("COE"))
        liquidacion = data.get("liquidacion") if isinstance(data.get("liquidacion"), dict) else {}
        cuit_comprador = normalize_key(
            liquidacion.get("cuitComprador") or row.get("CUIT_RECEPTOR") or row.get("CUIT_EMISOR_HTML")
        )

        for cert in _iter_certificados(data):
            coe_cert = ""
            if cert.get("coe") not in (None, ""):
                coe_cert = normalize_key(cert.get("coe"))
            elif normalize_key(cert.get("tipoCertificadoDeposito")) == TIPO_CERT_DEPOSITO_ELECTRONICO:
                coe_cert = normalize_key(cert.get("nroCertificadoDeposito"))

            if not coe_cert:
                continue

            links.append({
                "COE_LIQUIDACION": coe_liq,
                "COE_CERTIFICADO": coe_cert,
                "KG": 0.0 if es_ajuste else to_float(cert.get("pesoNeto")),
                "ES_AJUSTE": es_ajuste,
                "FECHA": normalize_text(row.get("FECHA_EMISION")),
                "CUIT_COMPRADOR": cuit_comprador,
            })

    return links


def cert_coes_from_lpg(lpg_rows: Iterable[Dict[str, Any]]) -> List[str]:
    """COE de certificados referenciados en LPG, para descubrirlos.

    Incluye los de liquidaciones anuladas: el certificado sigue existiendo (y
    al anularse la liquidacion recupera el saldo), solo no suma kilos liquidados.
    """

    return sorted({link["COE_CERTIFICADO"] for link in lpg_cert_links(lpg_rows, incluir_anuladas=True)})


# -- busqueda por saldo -------------------------------------------------------
def certificados_from_saldo_response(response: Any) -> List[Dict[str, Any]]:
    """Items `certificado[]` de una respuesta cgBuscarCertConSaldoDisponible."""

    if not isinstance(response, dict):
        return []
    items = response.get("certificado")
    if isinstance(items, dict):
        items = [items]
    return [item for item in items or [] if isinstance(item, dict) and item.get("coe") not in (None, "")]


def codigos_from_response(response: Any) -> List[Dict[str, str]]:
    """Pares {codigo, descripcion} de cualquier tabla de parametros WSLPG.

    Las tablas (granos, campanias, grados, tipos de certificado) devuelven
    listas de `codigoDescripcion{codigo, descripcion}` envueltas de distinta
    forma; se buscan recursivamente todos los dicts con ambas claves.
    """

    found: List[Dict[str, str]] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if "codigo" in value and "descripcion" in value:
                found.append({
                    "codigo": normalize_key(value.get("codigo")),
                    "descripcion": normalize_text(value.get("descripcion")),
                })
                return
            for nested in value.values():
                walk(nested)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(response)
    return [item for item in found if item["codigo"]]


# -- encadenado / existentes -------------------------------------------------
def chained_deposit_coes(cert_records: Iterable[Dict[str, Any]]) -> List[str]:
    """COE de los depositos de origen de retiros/transferencias."""

    return sorted({
        normalize_key(record.get("COE_CERT_DEPOSITO_ORIGEN"))
        for record in cert_records
        if normalize_key(record.get("COE_CERT_DEPOSITO_ORIGEN"))
    })


def coes_con_saldo_sin_cambios(cert_rows: Iterable[Dict[str, Any]], saldos: Dict[str, Any]) -> List[str]:
    """Certificados de CERT que la busqueda por saldo informa con los mismos kilos disponibles.

    `saldos` es {COE: kilosDisponibles} de cgBuscarCertConSaldoDisponible.
    Estos certificados no se vuelven a consultar con cgConsultarXCoe: lo que
    cambia en un certificado activo (liquidaciones, retiros, transferencias)
    cambia su saldo. Se consultan igual los anulados, los que no tienen saldo
    guardado y los depositos sin calidad informada (grado y factor vacios).
    """

    coes = set()
    for row in cert_rows:
        coe = normalize_key(row.get("COE"))
        if coe not in saldos or normalize_text(saldos[coe]) == "":
            continue
        if normalize_text(row.get("ESTADO")).upper() == "AN" or normalize_text(row.get("KILOS_DISPONIBLES")) == "":
            continue
        sin_calidad = not normalize_text(row.get("COD_GRADO")) and not normalize_text(row.get("VALOR_FACTOR"))
        if normalize_text(row.get("TIPO_CERTIFICADO")).upper() == "P" and sin_calidad:
            continue
        if abs(to_float(row.get("KILOS_DISPONIBLES")) - to_float(saldos[coe])) < 0.01:
            coes.add(coe)
    return sorted(coes)


def existing_coes_to_refresh(cert_rows: Iterable[Dict[str, Any]]) -> List[str]:
    """Certificados ya guardados que pueden cambiar: no anulados y con saldo.

    Los anulados o sin saldo no vuelven a consultarse (estado final).
    """

    coes = set()
    for row in cert_rows:
        coe = normalize_key(row.get("COE"))
        if not coe:
            continue
        estado = normalize_text(row.get("ESTADO")).upper()
        saldo = to_float(row.get("KILOS_DISPONIBLES"))
        if estado != "AN" and (saldo > 0 or normalize_text(row.get("KILOS_DISPONIBLES")) == ""):
            coes.add(coe)
    return sorted(coes)


def to_float(value: Any) -> float:
    """Convierte numeros de SOAP o de Google Sheets (incluido formato es-AR)."""

    if value in (None, ""):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)

    text = normalize_text(value).replace(" ", "")
    if not text:
        return 0.0

    if "," in text and "." in text:
        # El ultimo separador es el decimal: "1.234,56" o "1,234.56".
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    elif text.count(".") > 1:
        text = text.replace(".", "")

    try:
        return float(text)
    except ValueError:
        return 0.0


def granos_from_rows(rows: Iterable[Dict[str, Any]], keys: List[str]) -> List[str]:
    codes = {normalize_key(first_available(row, keys)) for row in rows}
    return sorted(code for code in codes if code.isdigit())
