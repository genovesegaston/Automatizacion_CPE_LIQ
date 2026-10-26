"""Construye la hoja unificada `TRAZABILIDAD`: Carta de Porte -> Certificado de
deposito -> Retiros/Transferencias -> Liquidacion.

Una fila por Carta de Porte (CTG) de la hoja CP. Ademas, para que ningun
documento quede afuera:
- CERTIFICADO_SIN_CP: certificados de deposito o preexistentes cuyas CTG no
  estan en CP (o que no informan CTG).
- RETIRO_TRANSFERENCIA_SIN_DEPOSITO: retiros/transferencias cuyo deposito de
  origen no esta en CERT.
- LPG_SIN_CERTIFICADO: liquidaciones que no referencian ningun certificado
  (sin contar las anuladas).

Las columnas con sufijo `_CERT` son del certificado completo (se repiten en
cada CTG del mismo certificado); las `_CTG` son de esa carta de porte.

Cruces (todos en memoria, sin consultar AFIP):
- CTG -> certificado: hoja CERT_CTG.
- certificado -> liquidaciones y kilos liquidados: RAW_JSON de LPG
  (`certificados.certificado[]`, ver cert/discovery.lpg_cert_links).
- deposito -> retiros/transferencias: CERT.COE_CERT_DEPOSITO_ORIGEN.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Optional

from afip_arca_sync.cert.diccionarios import (
    build_codigos_index,
    build_plantas_index,
    formatear_campania,
    traducir,
)
from afip_arca_sync.cert.discovery import es_liquidacion_anulada, parse_fecha, to_float
from afip_arca_sync.cert.lector import build_liquidaciones_index, nombre_planta
from afip_arca_sync.common.text_utils import normalize_key, normalize_text
from afip_arca_sync.cpe.lector import (
    build_granos_index,
    build_localidades_index,
    build_padron_index,
    get_nombre_localidad,
)

TRAZABILIDAD_COLUMNS = [
    "ORIGEN_FILA",
    "CTG",
    "FECHA_CP",
    "GRANO",
    "CAMPAÑA",
    "ORIGEN",
    "PLANTA_DESTINO",
    "ESTADO_CP",
    "KG_DESCARGADOS",
    "COE_CERTIFICADO",
    "TIPO_CERTIFICADO",
    "FECHA_CERTIFICACION",
    "PLANTA_CERTIFICADORA",
    "KG_CERTIFICADOS_CTG",
    "MERMAS_KG_CTG",
    "KG_CERTIFICADOS_CERT",
    "KG_LIQUIDADOS_CERT",
    "KG_RETIRADOS_TRANSFERIDOS_CERT",
    "KG_DISPONIBLES_CERT",
    "COES_RETIRO_TRANSFERENCIA",
    "COES_LIQUIDACION",
    "FECHA_ULTIMA_LIQUIDACION",
    "COMPRADOR",
    "ESTADO_TRAZABILIDAD",
    "DIAS_CP_A_LIQUIDACION",
]

ORIGEN_CP = "CARTA_DE_PORTE"
ORIGEN_CERT_SIN_CP = "CERTIFICADO_SIN_CP"
ORIGEN_RT_SIN_DEPOSITO = "RETIRO_TRANSFERENCIA_SIN_DEPOSITO"
ORIGEN_LPG_SIN_CERT = "LPG_SIN_CERTIFICADO"

# Tolerancia en kilos para considerar un certificado totalmente liquidado.
TOLERANCIA_KG = 1.0


class _Contexto:
    """Indices compartidos para construir las filas."""

    def __init__(
        self,
        cert_rows: List[Dict[str, Any]],
        cert_ctg_rows: List[Dict[str, Any]],
        lpg_rows: List[Dict[str, Any]],
        padron_rows: Optional[List[Dict[str, Any]]],
        dic_granos_rows: Optional[List[Dict[str, Any]]],
        dic_localidades_rows: Optional[List[Dict[str, Any]]],
        dic_plantas_rows: Optional[List[Dict[str, Any]]],
        dic_codigos_rows: Optional[List[Dict[str, Any]]],
    ):
        self.padron = build_padron_index(padron_rows)
        self.granos = build_granos_index(dic_granos_rows)
        self.localidades = build_localidades_index(dic_localidades_rows)
        self.plantas = build_plantas_index(dic_plantas_rows)
        self.codigos = build_codigos_index(dic_codigos_rows)
        self.liquidaciones = build_liquidaciones_index(lpg_rows)

        self.cert_by_coe: Dict[str, Dict[str, Any]] = {
            normalize_key(row.get("COE")): row for row in cert_rows if normalize_key(row.get("COE"))
        }

        self.ctg_to_cert: Dict[str, Dict[str, Any]] = {}
        self.ctgs_by_cert: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in cert_ctg_rows:
            coe = normalize_key(row.get("COE_CERTIFICADO"))
            ctg = normalize_key(row.get("NRO_CTG"))
            if not coe:
                continue
            self.ctgs_by_cert[coe].append(row)
            cert = self.cert_by_coe.get(coe, {})
            # Si una CTG figura en mas de un certificado, gana el no anulado.
            if ctg and (ctg not in self.ctg_to_cert or normalize_text(cert.get("ESTADO")).upper() != "AN"):
                self.ctg_to_cert[ctg] = row

        self.hijos_by_deposito: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in cert_rows:
            origen = normalize_key(row.get("COE_CERT_DEPOSITO_ORIGEN"))
            if origen:
                self.hijos_by_deposito[origen].append(row)

    def cuit_nombre(self, cuit: Any) -> str:
        cuit = normalize_key(cuit)
        return self.padron.get(cuit, cuit)


def _metricas_certificado(ctx: _Contexto, coe: str) -> Dict[str, Any]:
    cert = ctx.cert_by_coe.get(coe, {})
    anulado = normalize_text(cert.get("ESTADO")).upper() == "AN"

    kg_cert = to_float(cert.get("PESO_NETO_CERTIFICADO"))
    disponible_informado = normalize_text(cert.get("KILOS_DISPONIBLES")) != ""
    kg_disp = to_float(cert.get("KILOS_DISPONIBLES"))

    liquidacion = ctx.liquidaciones.get(coe, {"kg": 0.0, "coes": [], "links": []})
    kg_liq = liquidacion["kg"]

    hijos = [h for h in ctx.hijos_by_deposito.get(coe, []) if normalize_text(h.get("ESTADO")).upper() != "AN"]
    kg_rt_conocido = sum(to_float(h.get("PESO_NETO_CERTIFICADO")) for h in hijos)

    # Lo que salio del deposito y no se liquido ni queda disponible se
    # considera retirado/transferido (los retiros/transferencias no siempre
    # se pueden descubrir por WS: ver cert/discovery).
    kg_rt_inferido = max(0.0, kg_cert - kg_liq - kg_disp) if disponible_informado else 0.0
    kg_rt = 0.0 if anulado else max(kg_rt_conocido, kg_rt_inferido)

    fechas_liq = [parse_fecha(link["FECHA"]) for link in liquidacion["links"]]
    fechas_liq = [f for f in fechas_liq if f]
    compradores = []
    for link in liquidacion["links"]:
        nombre = ctx.cuit_nombre(link["CUIT_COMPRADOR"])
        if nombre and nombre not in compradores:
            compradores.append(nombre)

    if not cert:
        estado = "Liquidada (certificado no consultado)" if kg_liq > 0 else ""
    elif anulado:
        estado = "Certificado anulado"
    elif kg_liq > 0 and (kg_liq >= kg_cert - TOLERANCIA_KG or (disponible_informado and kg_disp <= 0 and kg_rt <= 0)):
        estado = "Liquidada total"
    elif kg_liq > 0:
        estado = "Liquidada parcial"
    elif kg_rt > 0 and disponible_informado and kg_disp <= TOLERANCIA_KG:
        estado = "Retirada/Transferida"
    elif kg_rt > 0:
        estado = "Certificada con retiros/transferencias parciales"
    else:
        estado = "Certificada con saldo"

    return {
        "cert": cert,
        "KG_CERTIFICADOS_CERT": round(kg_cert, 2) if cert else "",
        "KG_LIQUIDADOS_CERT": round(kg_liq, 2),
        "KG_RETIRADOS_TRANSFERIDOS_CERT": round(kg_rt, 2) if cert else "",
        "KG_DISPONIBLES_CERT": round(kg_disp, 2) if cert and disponible_informado else "",
        "COES_RETIRO_TRANSFERENCIA": ", ".join(normalize_key(h.get("COE")) for h in hijos),
        "COES_LIQUIDACION": ", ".join(liquidacion["coes"]),
        "fecha_ultima_liq": max(fechas_liq) if fechas_liq else None,
        "COMPRADOR": ", ".join(compradores),
        "ESTADO_TRAZABILIDAD": estado,
    }


def _columnas_certificado(ctx: _Contexto, coe: str) -> Dict[str, Any]:
    metricas = _metricas_certificado(ctx, coe)
    cert = metricas.pop("cert")
    fecha_liq = metricas.pop("fecha_ultima_liq")

    return {
        "COE_CERTIFICADO": coe,
        "TIPO_CERTIFICADO": traducir(ctx.codigos, "TIPO_CERTIFICADO", cert.get("TIPO_CERTIFICADO")),
        "FECHA_CERTIFICACION": normalize_text(cert.get("FECHA_CERTIFICACION")),
        "PLANTA_CERTIFICADORA": nombre_planta(cert, ctx.plantas, ctx.padron) if cert else "",
        "FECHA_ULTIMA_LIQUIDACION": fecha_liq.isoformat() if fecha_liq else "",
        "_fecha_liq": fecha_liq,
        **metricas,
    }


def _dias(desde: Optional[date], hasta: Optional[date]) -> Any:
    if desde and hasta:
        return (hasta - desde).days
    return ""


def _fila_cp(ctx: _Contexto, cp: Dict[str, Any]) -> Dict[str, Any]:
    ctg = normalize_key(cp.get("CTG"))
    cod_grano = normalize_key(cp.get("COD_GRANO"))
    kg_descargados = to_float(cp.get("PESO_NETO_DESCARGA"))
    estado_cp_codigo = normalize_text(cp.get("ESTADO")).upper()

    nro_planta = normalize_key(cp.get("PLANTA_DESTINO"))
    planta = ctx.plantas.get(nro_planta, {})
    planta_nombre = planta.get("RAZON_SOCIAL_TITULAR") or ctx.padron.get(normalize_key(cp.get("CUIT_DESTINO")), "")
    planta_destino = f"{planta_nombre} (planta {nro_planta})" if planta_nombre and nro_planta else (
        planta_nombre or (f"Planta {nro_planta}" if nro_planta else "")
    )

    fila: Dict[str, Any] = {
        "ORIGEN_FILA": ORIGEN_CP,
        "CTG": ctg,
        "FECHA_CP": normalize_text(cp.get("FECHA_EMISION")),
        "GRANO": ctx.granos.get(cod_grano, cod_grano),
        "CAMPAÑA": formatear_campania(cp.get("COSECHA"), ctx.codigos),
        "ORIGEN": get_nombre_localidad(cp, ctx.localidades),
        "PLANTA_DESTINO": planta_destino,
        "ESTADO_CP": traducir(ctx.codigos, "ESTADO_CPE", estado_cp_codigo),
        "KG_DESCARGADOS": kg_descargados if kg_descargados else "",
    }

    cert_ctg = ctx.ctg_to_cert.get(ctg)

    if cert_ctg:
        coe = normalize_key(cert_ctg.get("COE_CERTIFICADO"))
        columnas = _columnas_certificado(ctx, coe)
        fecha_liq = columnas.pop("_fecha_liq")
        fila.update(columnas)
        fila["KG_CERTIFICADOS_CTG"] = to_float(cert_ctg.get("PESO_NETO_CONFIRMADO"))
        fila["MERMAS_KG_CTG"] = round(
            to_float(cert_ctg.get("MERMA_SECADO_KG")) + to_float(cert_ctg.get("MERMA_ZARANDEO_KG")), 2
        )
        fila["DIAS_CP_A_LIQUIDACION"] = _dias(parse_fecha(cp.get("FECHA_EMISION")), fecha_liq)
    elif estado_cp_codigo == "AN":
        fila["ESTADO_TRAZABILIDAD"] = "Carta de porte anulada"
    elif kg_descargados > 0:
        fila["ESTADO_TRAZABILIDAD"] = "Descargada sin certificar"
    else:
        fila["ESTADO_TRAZABILIDAD"] = "Sin descarga informada"

    return fila


def _fila_certificado(ctx: _Contexto, coe: str, origen: str, cert_ctg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cert = ctx.cert_by_coe.get(coe, {})
    cod_grano = normalize_key(cert.get("COD_GRANO"))
    columnas = _columnas_certificado(ctx, coe)
    columnas.pop("_fecha_liq")

    fila: Dict[str, Any] = {
        "ORIGEN_FILA": origen,
        "CTG": normalize_key(cert_ctg.get("NRO_CTG") or cert_ctg.get("NRO_CARTA_PORTE")) if cert_ctg else "",
        "GRANO": ctx.granos.get(cod_grano, cod_grano),
        "CAMPAÑA": formatear_campania(cert.get("CAMPANIA"), ctx.codigos),
        **columnas,
    }

    if cert_ctg:
        fila["KG_CERTIFICADOS_CTG"] = to_float(cert_ctg.get("PESO_NETO_CONFIRMADO"))
        fila["MERMAS_KG_CTG"] = round(
            to_float(cert_ctg.get("MERMA_SECADO_KG")) + to_float(cert_ctg.get("MERMA_ZARANDEO_KG")), 2
        )

    return fila


def _filas_lpg_sin_certificado(ctx: _Contexto, lpg_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    coes_con_cert = {
        link["COE_LIQUIDACION"] for entry in ctx.liquidaciones.values() for link in entry["links"]
    }
    filas = []

    for row in lpg_rows:
        coe = normalize_key(row.get("COE"))
        if not coe or coe in coes_con_cert or normalize_text(row.get("TIPO_LIQUIDACION")).upper().endswith("AJUSTE"):
            continue
        if es_liquidacion_anulada(row):
            continue

        cod_grano = normalize_key(row.get("GRANO"))
        filas.append({
            "ORIGEN_FILA": ORIGEN_LPG_SIN_CERT,
            "GRANO": ctx.granos.get(cod_grano, cod_grano),
            "KG_LIQUIDADOS_CERT": to_float(row.get("KG")),
            "COES_LIQUIDACION": coe,
            "FECHA_ULTIMA_LIQUIDACION": normalize_text(row.get("FECHA_EMISION")),
            "COMPRADOR": ctx.cuit_nombre(row.get("CUIT_RECEPTOR") or row.get("CUIT_EMISOR_HTML")),
            "ESTADO_TRAZABILIDAD": "Liquidada sin certificado",
        })

    return filas


def build_trazabilidad_rows(
    cp_rows: List[Dict[str, Any]],
    cert_rows: List[Dict[str, Any]],
    cert_ctg_rows: List[Dict[str, Any]],
    lpg_rows: List[Dict[str, Any]],
    padron_rows: Optional[List[Dict[str, Any]]] = None,
    dic_granos_rows: Optional[List[Dict[str, Any]]] = None,
    dic_localidades_rows: Optional[List[Dict[str, Any]]] = None,
    dic_plantas_rows: Optional[List[Dict[str, Any]]] = None,
    dic_codigos_rows: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    ctx = _Contexto(
        cert_rows, cert_ctg_rows, lpg_rows, padron_rows,
        dic_granos_rows, dic_localidades_rows, dic_plantas_rows, dic_codigos_rows,
    )

    filas: List[Dict[str, Any]] = []
    ctgs_en_cp = set()

    cp_ordenadas = sorted(
        (cp for cp in cp_rows if normalize_key(cp.get("CTG"))),
        key=lambda cp: parse_fecha(cp.get("FECHA_EMISION")) or date.min,
        reverse=True,
    )
    for cp in cp_ordenadas:
        ctgs_en_cp.add(normalize_key(cp.get("CTG")))
        filas.append(_fila_cp(ctx, cp))

    for coe, cert in sorted(ctx.cert_by_coe.items()):
        tipo = normalize_text(cert.get("TIPO_CERTIFICADO")).upper()

        if tipo in ("R", "T"):
            origen = normalize_key(cert.get("COE_CERT_DEPOSITO_ORIGEN"))
            if origen not in ctx.cert_by_coe:
                filas.append(_fila_certificado(ctx, coe, ORIGEN_RT_SIN_DEPOSITO))
            continue

        ctgs = ctx.ctgs_by_cert.get(coe, [])
        sin_cp = [c for c in ctgs if normalize_key(c.get("NRO_CTG")) not in ctgs_en_cp]

        if not ctgs:
            filas.append(_fila_certificado(ctx, coe, ORIGEN_CERT_SIN_CP))
        for cert_ctg in sin_cp:
            filas.append(_fila_certificado(ctx, coe, ORIGEN_CERT_SIN_CP, cert_ctg))

    # Certificados referenciados por una LPG que todavia no se pudieron
    # consultar en WSLPG (no estan en CERT): se muestran igual.
    for coe in sorted(set(ctx.liquidaciones) - set(ctx.cert_by_coe)):
        filas.append(_fila_certificado(ctx, coe, ORIGEN_CERT_SIN_CP))

    filas.extend(_filas_lpg_sin_certificado(ctx, lpg_rows))

    return [{column: fila.get(column, "") for column in TRAZABILIDAD_COLUMNS} for fila in filas]
