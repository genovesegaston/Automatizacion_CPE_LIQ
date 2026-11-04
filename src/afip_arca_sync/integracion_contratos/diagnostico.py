"""Corre el motor de referencia sobre copias de las fuentes y arma el diagnostico.

Sirve para dos cosas: (1) medir cobertura y calidad de datos antes de tocar
nada (Fase 1) y (2) obtener las cifras esperadas con las que se coteja el
libro de Google Sheets despues de cada cambio (Fase 4).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Dict, List

import openpyxl

from . import motor as m
from .semillas import Semillas, _filas, _num, _texto


def _cargar_lpg(wb_cpe) -> List[dict]:
    out = []
    for _, r in _filas(wb_cpe["LPG"]):
        coe = m.id_texto(r.get("COE"))
        if not coe:
            continue
        try:
            j = json.loads(r.get("RAW_JSON") or "{}")
        except json.JSONDecodeError:
            j = {}
        liq = j.get("liquidacion") or {}
        nro = liq.get("numeroContrato") or m.id_texto(r.get("NRO_CONTRATO"))
        fecha = r.get("FECHA_EMISION")
        out.append(
            dict(
                coe=coe,
                fecha=fecha.date() if isinstance(fecha, datetime) else None,
                tipo=str(r.get("TIPO_LIQUIDACION") or ""),
                cuit=m.id_texto(liq.get("cuitComprador") or r.get("CUIT_RECEPTOR")),
                cod=m.id_texto(liq.get("codGrano") or r.get("GRANO")),
                camp=m.id_texto(liq.get("campaniaPPal")),
                kg=_num(r.get("KG")) or 0.0,
                nro=m.id_texto(nro),
                canje=str(liq.get("esCanje") or ""),
                coe_aj=m.id_texto(r.get("COE_AJUSTADO")),
                denominacion=str(r.get("DENOMINACION_HTML") or ""),
            )
        )
    return out


def _contexto(s: Semillas, liq2024: Dict[str, str], decisiones: Dict[str, str] | None = None,
              alias_todos_aprobados: bool = False) -> m.Contexto:
    alias = {m.norm_nombre(a["alias"]): a for a in s.alias}
    granos = {g["nombre"]: g["cod"] for g in s.granos}
    estados = _estados(s)
    contratos = {}
    claves = defaultdict(list)
    for c in s.contratos:
        a = alias.get(m.norm_nombre(c["contraparte"]), {})
        contratos[c["id"]] = m.ContratoRef(
            id=c["id"],
            cuit=a.get("cuit", ""),
            cod_grano=granos.get(m.norm_nombre(c["grano"]), ""),
            campania=m.campania_codigo(c["campania"]),
            tipo=c["tipo"],
            estado=estados[c["id"]].estado,
            alias_aprobado=alias_todos_aprobados or a.get("estado") == "APROBADO",
        )
        if c["clave"]:
            claves[c["clave"]].append(c["id"])
    eqs: Dict[str, Dict[str, List[str]]] = defaultdict(lambda: defaultdict(list))
    for e in s.equivalencias:
        eqs[m.clave_contrato(e["referencia"])][e["estado"]].append(e["id_contrato"])
    return m.Contexto(contratos, dict(claves), eqs, liq2024, decisiones or {})


def _estados(s: Semillas) -> Dict[str, m.EstadoContrato]:
    eventos = [
        m.EventoContrato(e["id_contrato"], e["tipo"], e["estado"], e["tn"] or 0, e["precio"], e["mes_nuevo"])
        for e in s.eventos
    ]
    return {c["id"]: m.estado_contrato(c["id"], c["tn"], c["mes"], eventos) for c in s.contratos}


def correr(path_cereales: str, path_cpe_lpg: str, s: Semillas) -> dict:
    wb_cer = openpyxl.load_workbook(path_cereales, read_only=True, data_only=True)
    wb_cpe = openpyxl.load_workbook(path_cpe_lpg, read_only=True, data_only=True)
    res: dict = {}

    liq2024 = {}
    dup_liq = Counter()
    for _, r in _filas(wb_cer["LIQ.2024"]):
        coe = m.id_texto(r.get("C.O.E."))
        if coe:
            dup_liq[coe] += 1
            liq2024.setdefault(coe, _texto(r.get("N° DE CONTRATO")))
    res["liq2024_filas"] = sum(dup_liq.values())
    res["liq2024_coe_repetidos"] = sum(1 for v in dup_liq.values() if v > 1)

    lpgs = _cargar_lpg(wb_cpe)
    res["lpg_total"] = len(lpgs)
    res["lpg_por_tipo"] = dict(Counter(l["tipo"] for l in lpgs))
    res["lpg_coe_duplicados"] = len(lpgs) - len({l["coe"] for l in lpgs})
    normales = [l for l in lpgs if l["tipo"] == "LPG"]
    res["lpg_con_nro_arca"] = sum(1 for l in normales if l["nro"])
    res["lpg_en_liq2024"] = sum(1 for l in normales if l["coe"] in liq2024)
    res["lpg_en_liq2024_con_contrato"] = sum(1 for l in normales if liq2024.get(l["coe"]))
    res["lpg_escanje"] = dict(Counter(l["canje"] or "(vacio)" for l in normales))

    resultados = {}
    for etiqueta, todos in (("actual", False), ("alias_aprobados", True)):
        ctx = _contexto(s, liq2024, alias_todos_aprobados=todos)
        decs = {l["coe"]: m.decidir_lpg(
            m.LPGRef(l["coe"], l["tipo"], l["cuit"], l["cod"], l["camp"], l["kg"], l["nro"], l["canje"]), ctx)
            for l in lpgs}
        resultados[etiqueta] = decs
        niveles = Counter(d.nivel for d in decs.values())
        res[f"niveles_{etiqueta}"] = dict(niveles)
        res[f"metodos_{etiqueta}"] = {f"{n}|{me}": c for (n, me), c in Counter((d.nivel, d.metodo) for d in decs.values()).items()}
        res[f"motivos_C_{etiqueta}"] = dict(Counter(d.motivo for d in decs.values() if d.nivel == "C"))
        tn = defaultdict(float)
        for l in normales:
            d = decs[l["coe"]]
            if d.nivel in ("A", "B"):
                tn[(d.id_evaluado, d.nivel)] += l["kg"] / 1000
        res[f"tn_por_contrato_{etiqueta}"] = {f"{k[0]}|{k[1]}": round(v, 3) for k, v in tn.items()}
    res["_decisiones"] = resultados
    res["_lpgs"] = lpgs

    # Casos de prueba sobre datos reales
    id_por_clave = {c["clave"]: c["id"] for c in s.contratos if c["clave"]}
    act = resultados["actual"]
    t01_id = id_por_clave.get("876140738")
    t01 = [l for l in normales if act[l["coe"]].id_evaluado == t01_id]
    res["T01"] = dict(contrato=t01_id, coes=len(t01), tn=round(sum(l["kg"] for l in t01) / 1000, 3),
                      niveles=dict(Counter(act[l["coe"]].nivel for l in t01)))
    d02 = act.get("330131961439")
    res["T02"] = dict(id=d02.id_evaluado, esperado=id_por_clave.get("1000516784"), nivel=d02.nivel,
                      metodo=d02.metodo, motivo=d02.motivo)
    d03 = act.get("330131351678")
    res["T03"] = dict(id=d03.id_evaluado, nivel=d03.nivel, motivo=d03.motivo,
                      ref_liq2024=liq2024.get("330131351678"))
    multi = [d for d in act.values() if d.metodo == "MULTIPLES_CANDIDATOS"]
    res["T04"] = dict(lpg_con_multiples_candidatos=len(multi), todas_en_C=all(d.nivel == "C" for d in multi))
    estados = _estados(s)
    a_fijar = [c for c in s.contratos if c["condicion"] == "a fijar"]
    res["T05"] = dict(contratos_a_fijar=len(a_fijar),
                      activos_indebidos=sum(1 for c in a_fijar if estados[c["id"]].estado == m.ESTADO_ACTIVO))
    res["estados_contrato"] = dict(Counter(e.estado for e in estados.values()))

    # Entregas
    cp_peso = {}
    for _, r in _filas(wb_cpe["CP"]):
        ctg = m.id_texto(r.get("CTG"))
        if ctg:
            cp_peso[ctg] = _num(r.get("PESO_NETO_DESCARGA"))
    claves = defaultdict(list)
    for c in s.contratos:
        if c["clave"]:
            claves[c["clave"]].append(c["id"])
    movs = []
    for hoja, enc in (("PRINCIPAL", 1), ("PRINCIPAL LAJITAS", 2)):
        for _, r in _filas(wb_cer[hoja], enc):
            if str(r.get("TIPO_DE_OPERACIÓN") or "").strip() not in ("VENTA", "CARTA DE AJUSTE"):
                continue
            if not r.get("FECHA"):
                continue
            ctg = m.id_texto(r.get("CTG"))
            movs.append(dict(ctg=ctg if ctg.isdigit() else "", kg=_num(r.get("KILOS DESCARGA")) or 0.0,
                             ref=m.clave_contrato(r.get("CONTRATO"))))
    kg_ctg = defaultdict(float)
    n_ctg = Counter()
    for mv in movs:
        if mv["ctg"]:
            kg_ctg[mv["ctg"]] += mv["kg"]
            n_ctg[mv["ctg"]] += 1
    ent = Counter()
    tn_estado = defaultdict(float)
    tn_validas = 0.0
    for mv in movs:
        kg_cpe = cp_peso.get(mv["ctg"]) if mv["ctg"] else None
        tot = kg_ctg[mv["ctg"]] if mv["ctg"] else mv["kg"]
        est = m.estado_peso_entrega(mv["kg"], kg_cpe, tot)
        tn = m.tn_valida_entrega(est, mv["kg"], kg_cpe, True, tot, n_ctg[mv["ctg"]] or 1)
        ent[est] += 1
        tn_estado[est] += tn
        tn_validas += tn
        if not mv["ref"]:
            ent["SIN_CONTRATO"] += 1
        elif mv["ref"] in claves:
            ent["CONTRATO_ENCONTRADO"] += 1
        else:
            ent["CONTRATO_NO_ENCONTRADO"] += 1
    res["entregas_filas"] = len(movs)
    res["entregas_tn_validas"] = round(tn_validas, 1)
    ctg_vistos = n_ctg
    res["entregas"] = dict(ent)
    res["entregas_tn_por_estado_peso"] = {k: round(v, 1) for k, v in tn_estado.items()}
    res["entregas_ctg_repetidos"] = sum(1 for v in ctg_vistos.values() if v > 1)
    return res
