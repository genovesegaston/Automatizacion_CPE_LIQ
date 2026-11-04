"""Carga inicial (semillas) del libro de integracion a partir de copias de las fuentes.

Lee exportaciones .xlsx de CEREALES MACONDO, CONTRATOS 2026 MACONDO y
cpe_lpg_lsg_macondo_auto (nunca las modifica) y arma las tablas que el libro
necesita como datos tipeados: maestro de contratos, contrapartes y alias,
diccionario de granos, eventos de fijacion iniciales y equivalencias
propuestas. Todo lo que es inferencia queda en estado PROPUESTO/PROPUESTA
para que ADMI-INF lo apruebe; solo se aprueba por regla lo que coincide
literalmente con el padron de ARCA o con el diccionario oficial de granos.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Dict, List, Optional

import openpyxl

from .motor import (
    campania_codigo,
    clave_contrato,
    clave_razon_social,
    id_texto,
    norm_nombre,
    primer_dia_mes,
)

FECHA_CARGA = "2026-11-04"
USUARIO_CARGA = "CARGA_INICIAL"

# Referencias de corredor que no son numeros de contrato.
NO_SON_CONTRATO = {"ZENI", "CANCELADO"}

# Propuestas de alias -> CUIT. La evidencia queda escrita en la tabla.
# Solo se aprueban automaticamente las que coinciden con el padron (ver _alias).
ALIAS_PROPUESTOS = {
    "BUNGE": ("30700869918", "Abreviatura usada en CEREALES; CUIT de BUNGE ARGENTINA S A en padron ARCA"),
    "BUNGE ARGENTINA S. A. (CESION NERA)": ("30700869918", "PLANILLA: contratos Bunge cedidos (NERA); confirmar titular"),
    "BUNGE ARGENTINA S. A.(COSTOS)": ("30700869918", "PLANILLA: canje Bunge por costos (ferti/flete)"),
    "AGD": ("30502874353", "Sigla de ACEITERA GENERAL DEHEZA S.A. (padron ARCA)"),
    "ACEITERA GENERAL DEHEZA S.A. (EXTRA)": ("30502874353", "PLANILLA: venta extra AGD"),
    "MONSANTO": ("30503508725", "LIQ.2024 registra como MONSANTO COE cuyo comprador en ARCA es CUIT 30503508725 (AGRO BAYER S. R. L.)"),
    "LDC": ("30526712729", "Sigla de LDC ARGENTINA S.A. (padron ARCA)"),
    "COFCO": ("33506737449", "Abreviatura de COFCO INTERNATIONAL ARGENTINA S.A."),
    "KUMAGRO": ("30551535440", "Contrato KUMAGRO del maestro registrado a GROBOCOPATEL HERMANOS; confirmar"),
    "BARRACON SRL": ("30711552924", "CUIT del comprador BARRACON S.R.L. en LPG de ARCA"),
    "PETROANDINA": ("", "CUIT no encontrado en padron ni en LPG: completar"),
    "PETROANDINA S.R.L": ("", "CUIT no encontrado en padron ni en LPG: completar"),
    "MACRO": ("", "CUIT no encontrado: completar"),
    "YERBA BUENA": ("", "CUIT no encontrado: completar"),
}

# Nombre de grano en planillas internas -> codigo ARCA. Se aprueba por regla
# cuando el nombre coincide con dic_granos; el resto queda PROPUESTO.
GRANOS_PROPUESTOS = {
    "SOJA": "23",
    "MAIZ": "19",
    "MAIZ FLYNT": "26",
    "MAIZ FYLNT": "26",
    "MAIZ FLINT": "26",
    "CARTAMO": "32",
    "SORGO": "22",
    "SORGO GRANIFERO": "22",
    "TRIGO": "15",
    "GARBANZO": "59",
    "POROTO MUNG": "74",
    "POROTO NEGRO": "75",
    "POROTO ALUBIA": "33",
    "MAIZ PISINGALLO": "27",
    "CHIA": "62",
    "SESAMO": "78",
}


@dataclass
class Semillas:
    contrapartes: List[dict] = field(default_factory=list)
    alias: List[dict] = field(default_factory=list)
    granos: List[dict] = field(default_factory=list)
    contratos: List[dict] = field(default_factory=list)
    eventos: List[dict] = field(default_factory=list)
    equivalencias: List[dict] = field(default_factory=list)
    observaciones: List[str] = field(default_factory=list)


def _filas(ws, fila_encabezado: int = 1):
    filas = ws.iter_rows(min_row=fila_encabezado, values_only=True)
    encabezado = [str(c).strip() if c is not None else "" for c in next(filas)]
    for n, valores in enumerate(filas, start=fila_encabezado + 1):
        yield n, dict(zip(encabezado, valores))


def _num(v) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v else None
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def _fecha(v) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


def _texto(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return id_texto(v) if v.is_integer() else repr(v)
    return str(v).strip()


def construir_semillas(path_cereales: str, path_contratos2026: str, path_cpe_lpg: str) -> Semillas:
    s = Semillas()
    wb_cer = openpyxl.load_workbook(path_cereales, read_only=True, data_only=True)
    wb_c26 = openpyxl.load_workbook(path_contratos2026, read_only=True, data_only=True)
    wb_cpe = openpyxl.load_workbook(path_cpe_lpg, read_only=True, data_only=True)

    padron = {}
    for _, r in _filas(wb_cpe["padron_cuit"]):
        cuit = id_texto(r.get("CUIT"))
        if cuit:
            padron[cuit] = (str(r.get("RAZON_SOCIAL") or "").strip(), str(r.get("ESTADO") or ""))
    razon_a_cuit = {clave_razon_social(rs): c for c, (rs, _) in padron.items()}

    dic_granos = {}
    for _, r in _filas(wb_cpe["dic_granos"]):
        cod = id_texto(r.get("COD_GRANO"))
        if cod:
            dic_granos[cod] = str(r.get("NOMBRE_GRANO") or "")

    # ---------------- contratos (CEREALES MACONDO / CONTRATOS) ----------------
    contratos = []
    for n, r in _filas(wb_cer["CONTRATOS"]):
        contraparte = _texto(r.get("CONTRAPARTE"))
        if not contraparte:
            continue
        corredor = _texto(r.get("CORREDOR"))
        comprobante = _texto(r.get("Nº. COMPROBANTE"))
        obs = []
        nro = comprobante
        if not nro and corredor and norm_nombre(corredor) not in NO_SON_CONTRATO:
            nro, corredor = corredor, ""
            obs.append("Nro tomado de la columna CORREDOR")
        if not nro:
            obs.append("Sin numero de contrato")
        if norm_nombre(corredor) == "CANCELADO":
            obs.append("Marcado 'cancelado' en la fuente")
        tipo_fuente = _texto(r.get("TIPO DE CONTRATO"))
        tipo = "CANJE" if "CANJE" in tipo_fuente.upper() else ("VENTA" if tipo_fuente else "")
        if not tipo:
            tipo = "VENTA"
            obs.append("Tipo vacio en la fuente: se asume VENTA (confirmar)")
        if nro and not any(ch.isdigit() for ch in nro):
            obs.append("Referencia descriptiva, sin Nro formal: posible venta spot (confirmar)")
        mes = _fecha(r.get("MES CUMPLIMIENTO"))
        cond = norm_nombre(r.get("CONDICION"))
        precio = _num(r.get("PRECIO (USD)"))
        tn = _num(r.get("CANTIDAD TN")) or 0.0
        tn_fij = _num(r.get("CANTIDAD FIJADA"))
        contratos.append(
            dict(
                fila=n,
                nro=nro,
                contraparte=contraparte,
                corredor=corredor,
                tipo=tipo,
                campania=_texto(r.get("CAMPAÑA")),
                grano=_texto(r.get("GRANO")),
                tn=tn,
                moneda="USD",
                mes=primer_dia_mes(mes) if mes else None,
                desde=_fecha(r.get("ENTREGA DESDE")),
                hasta=_fecha(r.get("ENTREGA HASTA")),
                destino=_texto(r.get("DESTINO")),
                condicion=cond.lower() if cond else "",
                precio=precio,
                tn_fijada=tn_fij,
                obs=obs,
            )
        )

    for i, c in enumerate(contratos, start=1):
        c["id"] = f"CTR-{i:04d}"
        c["clave"] = clave_contrato(c["nro"])

    # Referencias duplicadas dentro del maestro
    por_clave = defaultdict(list)
    for c in contratos:
        if c["clave"]:
            por_clave[c["clave"]].append(c)
    for clave, cs in por_clave.items():
        if len(cs) > 1:
            for c in cs:
                c["obs"].append(f"Nro repetido en {len(cs)} filas del maestro")

    # ---------------- PLANILLA y CONTRATOS 2627 (finanzas) ----------------
    planilla = []
    for hoja in ("PLANILLA", "CONTRATOS 2627"):
        for n, r in _filas(wb_c26[hoja]):
            if not r.get("MES") and not r.get("CLIENTE"):
                continue
            planilla.append(
                dict(
                    hoja=hoja,
                    fila=n,
                    clave=clave_contrato(r.get("CONTRATO Nº")),
                    nro=_texto(r.get("CONTRATO Nº")),
                    cliente=_texto(r.get("CLIENTE")),
                    grano=_texto(r.get("GRANO")),
                    tn=_num(r.get("COMPROMETIDAS")),
                    precio=_num(r.get("PRECIO FIJADO")),
                    tipo=_texto(r.get("TIPO")),
                    mes=_fecha(r.get("MES")),
                )
            )

    # ---------------- eventos de fijacion iniciales ----------------
    ev_n = 0

    def evento(c, tipo, tn, precio, estado, autorizado, documento, motivo, mes_nuevo=None):
        nonlocal ev_n
        ev_n += 1
        s.eventos.append(
            dict(
                id=f"EVT-{ev_n:04d}",
                id_contrato=c["id"],
                tipo=tipo,
                fecha_efecto=None,
                tn=tn,
                precio=precio,
                moneda="USD" if precio is not None else "",
                mes_nuevo=mes_nuevo,
                estado=estado,
                autorizado_por=autorizado,
                documento=documento,
                motivo=motivo,
                usuario=USUARIO_CARGA,
                fecha_carga=FECHA_CARGA,
            )
        )

    for c in contratos:
        doc_cer = f"CEREALES MACONDO!CONTRATOS fila {c['fila']}"
        if "cancelado" in " ".join(c["obs"]).lower():
            evento(c, "ANULACION", None, None, "PENDIENTE_APROBACION", "",
                   doc_cer, "La fuente marca el contrato como cancelado; requiere anulacion autorizada")
        fijado = c["condicion"] == "fijado"
        tn_ev = c["tn_fijada"] if c["tn_fijada"] else c["tn"]
        if fijado and c["precio"] and c["tn"] > 0:
            if c["tn_fijada"] and c["tn_fijada"] > c["tn"]:
                c["obs"].append("Cantidad fijada mayor a la comprometida")
            evento(c, "FIJACION_PRECIO", min(tn_ev, c["tn"]), c["precio"], "APROBADO",
                   "Registro existente en CEREALES (carga inicial)", doc_cer,
                   "Condicion 'Fijado' con precio en la fuente")
        elif fijado and c["tn"] > 0:
            filas = [p for p in planilla if c["clave"] and p["clave"] == c["clave"] and p["precio"]]
            if filas:
                for p in filas:
                    evento(c, "FIJACION_PRECIO", p["tn"] or 0, p["precio"], "APROBADO",
                           "Registro existente en CONTRATOS 2026 (carga inicial)",
                           f"CONTRATOS 2026 MACONDO!{p['hoja']} fila {p['fila']}",
                           "CEREALES dice 'Fijado' sin precio; precio tomado de la planilla de Finanzas")
                tn_pl = sum(p["tn"] or 0 for p in filas)
                if c["tn_fijada"] and abs(tn_pl - c["tn_fijada"]) > 0.01:
                    c["obs"].append(
                        f"Fijacion discrepante: CEREALES {c['tn_fijada']:g} tn vs PLANILLA {tn_pl:g} tn"
                    )
            else:
                c["obs"].append("Condicion 'Fijado' sin precio en ninguna fuente: queda PENDIENTE_FIJACION")
        elif c["condicion"] == "a fijar" and c["precio"]:
            c["obs"].append("Condicion 'a fijar' con precio cargado: confirmar fijacion antes de activar")
        elif not c["condicion"]:
            c["obs"].append("Condicion vacia en la fuente")

    # ---------------- contrapartes y alias ----------------
    nombres = defaultdict(set)
    for c in contratos:
        nombres[c["contraparte"]].add("CEREALES MACONDO!CONTRATOS")
    for p in planilla:
        if p["cliente"]:
            nombres[p["cliente"]].add(f"CONTRATOS 2026 MACONDO!{p['hoja']}")

    cuits_usados = {}
    for nombre in sorted(nombres):
        cuit_padron = razon_a_cuit.get(clave_razon_social(nombre))
        if cuit_padron:
            cuit, estado = cuit_padron, "APROBADO"
            evid = "Coincidencia exacta con la razon social del padron ARCA"
            validado = "REGLA_PADRON_EXACTO"
        elif norm_nombre(nombre) in ALIAS_PROPUESTOS:
            cuit, evid = ALIAS_PROPUESTOS[norm_nombre(nombre)]
            estado, validado = "PROPUESTO", ""
        else:
            cuit, evid, estado, validado = "", "Sin propuesta: completar CUIT", "PROPUESTO", ""
        cuits_usados.setdefault(cuit or f"SINCUIT:{norm_nombre(nombre)}", nombre)
        s.alias.append(
            dict(alias=nombre, cuit=cuit, estado=estado, fuente="; ".join(sorted(nombres[nombre])),
                 evidencia=evid, validado_por=validado, fecha=FECHA_CARGA if validado else "")
        )

    n_cp = 0
    for clave_cp in sorted(cuits_usados):
        n_cp += 1
        cp_id = f"CP-{n_cp:03d}"
        if clave_cp.startswith("SINCUIT:"):
            razon = cuits_usados[clave_cp]
            s.contrapartes.append(dict(id=cp_id, razon=razon, cuit="", fuente="Planillas internas",
                                       estado_padron="CUIT FALTANTE"))
        else:
            razon, est = padron.get(clave_cp, (cuits_usados[clave_cp], "NO ENCONTRADO EN PADRON"))
            s.contrapartes.append(dict(id=cp_id, razon=razon, cuit=clave_cp,
                                       fuente="padron_cuit (ARCA)" if clave_cp in padron else "LPG ARCA",
                                       estado_padron=est))
    cuit_a_cp = {cp["cuit"] or f"SINCUIT:{norm_nombre(cp['razon'])}": cp["id"] for cp in s.contrapartes}
    for a in s.alias:
        a["contraparte_id"] = cuit_a_cp.get(a["cuit"] or f"SINCUIT:{norm_nombre(a['alias'])}", "")

    # ---------------- granos ----------------
    nombres_grano = {norm_nombre(c["grano"]) for c in contratos if c["grano"]}
    nombres_grano |= {norm_nombre(p["grano"]) for p in planilla if p["grano"]}
    for hoja, enc in (("PRINCIPAL", 1), ("PRINCIPAL LAJITAS", 2)):
        for _, r in _filas(wb_cer[hoja], enc):
            if r.get("GRANO"):
                nombres_grano.add(norm_nombre(r.get("GRANO")))
    oficiales = {norm_nombre(v): k for k, v in dic_granos.items()}
    for nombre in sorted(nombres_grano):
        if nombre in oficiales:
            s.granos.append(dict(nombre=nombre, cod=oficiales[nombre], estado="APROBADO",
                                 evidencia="Igual al nombre oficial de dic_granos (ARCA)"))
        elif nombre in GRANOS_PROPUESTOS:
            cod = GRANOS_PROPUESTOS[nombre]
            s.granos.append(dict(nombre=nombre, cod=cod, estado="PROPUESTO",
                                 evidencia=f"Equivalente a '{dic_granos.get(cod, '?')}' (cod {cod}); confirmar"))
        else:
            s.granos.append(dict(nombre=nombre, cod="", estado="PROPUESTO",
                                 evidencia="Sin codigo ARCA: completar"))

    # ---------------- equivalencias propuestas ----------------
    claves_maestro = defaultdict(list)
    for c in contratos:
        if c["clave"]:
            claves_maestro[c["clave"]].append(c["id"])

    liq = {}
    for _, r in _filas(wb_cer["LIQ.2024"]):
        coe = id_texto(r.get("C.O.E."))
        if coe:
            liq.setdefault(coe, _texto(r.get("N° DE CONTRATO")))

    arca_a_refs = defaultdict(lambda: defaultdict(set))
    for _, r in _filas(wb_cpe["LPG"]):
        coe = id_texto(r.get("COE"))
        if not coe or r.get("TIPO_LIQUIDACION") != "LPG":
            continue
        try:
            j = json.loads(r.get("RAW_JSON") or "{}")
        except json.JSONDecodeError:
            continue
        nro = (j.get("liquidacion") or {}).get("numeroContrato")
        ref = liq.get(coe, "")
        if nro and ref:
            arca_a_refs[id_texto(nro)][ref].add(coe)

    eq_n = 0

    def equivalencia(ref, tipo_ref, id_ctr, estado, evidencia):
        nonlocal eq_n
        eq_n += 1
        s.equivalencias.append(
            dict(id=f"EQ-{eq_n:04d}", referencia=ref, tipo_ref=tipo_ref, id_contrato=id_ctr,
                 estado=estado, evidencia=evidencia, fuente="Carga inicial (analisis automatico)",
                 validado_por="", fecha="", justificacion="")
        )

    for nro_arca, refs in sorted(arca_a_refs.items()):
        if clave_contrato(nro_arca) in claves_maestro:
            continue
        destinos = {}
        for ref, coes in refs.items():
            for id_ctr in claves_maestro.get(clave_contrato(ref), []):
                destinos.setdefault(id_ctr, set()).update(coes)
        if not destinos:
            continue
        conflicto = len(destinos) > 1
        for id_ctr, coes in sorted(destinos.items()):
            evid = (f"{len(coes)} COE de ARCA con este numero estan imputados en LIQ.2024 al contrato "
                    f"({', '.join(sorted(coes)[:3])}{'...' if len(coes) > 3 else ''})")
            if conflicto:
                evid = "CONFLICTO: el mismo numero ARCA aparece imputado a varios contratos. " + evid
            equivalencia(nro_arca, "NRO_CONTRATO_ARCA", id_ctr, "PROPUESTA", evid)

    # Referencias de PLANILLA que no existen en el maestro pero coinciden en contraparte,
    # grano, toneladas y precio con un contrato cuyo numero difiere (errores de tipeo).
    for p in planilla:
        if not p["clave"] or p["clave"] in claves_maestro or not any(ch.isdigit() for ch in p["nro"]):
            continue
        for c in contratos:
            mismo = (
                norm_nombre(c["grano"]) == norm_nombre(p["grano"])
                and c["tn"] == (p["tn"] or -1)
                and c["precio"] is not None
                and p["precio"] is not None
                and abs(c["precio"] - p["precio"]) < 0.01
                and c["clave"] not in {q["clave"] for q in planilla}
                and _distancia(c["clave"], p["clave"]) <= 2
            )
            if mismo:
                equivalencia(p["nro"], "NRO_PLANILLA_FINANZAS", c["id"], "PROPUESTA",
                             f"PLANILLA fila {p['fila']}: mismo grano, tn y precio; numero difiere en "
                             f"{_distancia(c['clave'], p['clave'])} caracter(es) del maestro ({c['nro']})")

    s.contratos = contratos
    s.observaciones.append(f"{len(contratos)} contratos cargados desde CEREALES MACONDO!CONTRATOS")
    return s


def _distancia(a: str, b: str) -> int:
    """Distancia de Levenshtein (para proponer correcciones de tipeo, nunca para imputar)."""

    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


__all__ = ["Semillas", "construir_semillas", "campania_codigo"]
