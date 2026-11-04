"""Reglas de negocio de la integracion (replica en Python de las formulas del libro).

Cada funcion de este modulo tiene su equivalente en una columna o tabla del
libro de Google Sheets. Mantener ambas versiones alineadas: si cambia una
regla, cambiar la formula, esta funcion y su test.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Mapping, Optional, Sequence

# --------------------------------------------------------------------------
# Normalizaciones
# --------------------------------------------------------------------------


def clave_contrato(valor) -> str:
    """Clave de comparacion de un numero/referencia de contrato.

    Formula equivalente (columna CLAVE_NRO): mayusculas, solo letras y
    digitos, sin ceros a la izquierda. ``0876207597`` y ``876207597``
    comparten clave; ``25/16944/5`` -> ``25169445``.
    El texto original se conserva aparte, nunca se reemplaza.
    """

    if valor is None:
        return ""
    if isinstance(valor, bool):
        return ""
    if isinstance(valor, (int, float)):
        if valor != valor:  # NaN
            return ""
        if float(valor).is_integer():
            texto = str(int(valor))
        else:
            # Numero con decimales (p. ej. 99.1000429374 cargado como numero):
            # se conservan solo los digitos, como hace la formula del libro.
            texto = re.sub(r"0+$", "", f"{valor * 10**10:.0f}")
    else:
        # Igual que REGEXREPLACE(UPPER(x),"[^A-Z0-9]","") en el libro.
        texto = re.sub(r"[^A-Z0-9]", "", str(valor).upper())
    return re.sub(r"^0+", "", texto)


def quitar_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def norm_nombre(valor) -> str:
    """Normaliza nombres (granos, alias de contrapartes): mayusculas, sin acentos, espacios simples.

    Equivale a la expresion NORM() del libro (SUBSTITUTE de vocales acentuadas, U con dieresis y enie).
    """

    if valor is None or (isinstance(valor, float) and valor != valor):
        return ""
    texto = re.sub(r"\s+", " ", str(valor)).strip().upper()
    for a, b in zip("ÁÉÍÓÚÜÑ", "AEIOUUN"):
        texto = texto.replace(a, b)
    return texto


def clave_razon_social(valor) -> str:
    """Razon social sin puntuacion ni espacios: 'BUNGE ARGENTINA S. A.' == 'BUNGE ARGENTINA S A'."""

    return re.sub(r"[^A-Z0-9]", "", norm_nombre(valor))


def id_texto(valor) -> str:
    """COE, CTG y CUIT como texto canonico (sin '.0' ni notacion cientifica)."""

    if valor is None:
        return ""
    if isinstance(valor, float):
        if valor != valor:
            return ""
        return str(int(valor)) if valor.is_integer() else str(valor)
    if isinstance(valor, int):
        return str(valor)
    texto = str(valor).strip()
    return texto[:-2] if texto.endswith(".0") else texto


def campania_codigo(valor) -> str:
    """'25/26' -> '2526'; 2526 -> '2526'."""

    return re.sub(r"[^0-9]", "", id_texto(valor))


def primer_dia_mes(d: date) -> date:
    return date(d.year, d.month, 1)


def sumar_meses(d: date, n: int) -> date:
    total = d.year * 12 + (d.month - 1) + n
    return date(total // 12, total % 12 + 1, 1)


# --------------------------------------------------------------------------
# Contratos
# --------------------------------------------------------------------------

ESTADO_ACTIVO = "ACTIVO"
ESTADO_PENDIENTE_FIJACION = "PENDIENTE_FIJACION"
ESTADO_ANULADO = "ANULADO"


@dataclass
class EventoContrato:
    id_contrato: str
    tipo: str  # FIJACION_PRECIO | ANULACION | REPROGRAMACION_MES
    estado: str  # APROBADO | PENDIENTE_APROBACION | RECHAZADO
    tn: float = 0.0
    precio: Optional[float] = None
    mes_nuevo: Optional[date] = None


@dataclass
class EstadoContrato:
    estado: str
    tn_fijadas: float
    precio_ponderado: Optional[float]
    tn_obligacion_activa: float
    tn_pendiente_fijacion: float
    mes_base: Optional[date]


def estado_contrato(
    id_contrato: str,
    tn_comprometidas: float,
    mes_original: Optional[date],
    eventos: Iterable[EventoContrato],
) -> EstadoContrato:
    """Estado contractual derivado de eventos aprobados (columna ESTADO_CONTRACTUAL).

    - ANULADO si existe una anulacion aprobada.
    - ACTIVO si hay toneladas con precio fijado (fijacion aprobada).
    - PENDIENTE_FIJACION en otro caso: visible en cartera, sin obligacion exigible.
    La obligacion activa es min(TN fijadas, TN comprometidas).
    """

    aprobados = [e for e in eventos if e.id_contrato == id_contrato and e.estado == "APROBADO"]
    anulado = any(e.tipo == "ANULACION" for e in aprobados)
    fij = [e for e in aprobados if e.tipo == "FIJACION_PRECIO"]
    tn_fij = sum(e.tn or 0 for e in fij)
    precio = None
    if tn_fij > 0:
        precio = sum((e.tn or 0) * (e.precio or 0) for e in fij) / tn_fij
    reprog = [e for e in aprobados if e.tipo == "REPROGRAMACION_MES" and e.mes_nuevo]
    mes_base = reprog[-1].mes_nuevo if reprog else mes_original
    comp = tn_comprometidas or 0.0
    if anulado:
        return EstadoContrato(ESTADO_ANULADO, tn_fij, precio, 0.0, 0.0, mes_base)
    oblig = min(tn_fij, comp) if tn_fij > 0 else 0.0
    estado = ESTADO_ACTIVO if tn_fij > 0 else ESTADO_PENDIENTE_FIJACION
    return EstadoContrato(estado, tn_fij, precio, oblig, max(0.0, comp - tn_fij), mes_base)


# --------------------------------------------------------------------------
# Arrastre mensual (REPROGRAMACION_MENSUAL)
# --------------------------------------------------------------------------


@dataclass
class FilaProyeccion:
    mes: date
    tn_plan_activo: float
    tn_entregadas_mes: float
    tn_pendiente_inicio: float
    tn_arrastre_recibido: float
    tn_pendiente_fin: float
    tn_proyectada: float


def proyeccion_contrato(
    tn_obligacion: float,
    mes_base: date,
    entregas_por_mes: Mapping[date, float],
    meses: Sequence[date],
    mes_corte: date,
) -> List[FilaProyeccion]:
    """Proyeccion mensual con arrastre de saldos (misma regla que la hoja REPROGRAMACION).

    - Antes del mes base no hay plan (las entregas tempranas descuentan saldo).
    - Pendiente al inicio del mes = max(0, obligacion - entregado acumulado previo).
    - Arrastre recibido = pendiente al inicio, en meses posteriores al mes base.
    - Meses anteriores al corte muestran lo que estaba pendiente ese mes (historia).
    - Desde el corte, el saldo se proyecta una sola vez, en max(mes base, mes de corte):
      no se acumula en meses siguientes ni se duplica.
    El contrato original (mes, toneladas) no se modifica.
    """

    filas = []
    mes_proy = max(mes_base, mes_corte)
    for mes in meses:
        previo = sum(v for m, v in entregas_por_mes.items() if m < mes)
        en_mes = entregas_por_mes.get(mes, 0.0)
        if mes < mes_base:
            pend_ini = pend_fin = 0.0
        else:
            pend_ini = max(0.0, tn_obligacion - previo)
            pend_fin = max(0.0, tn_obligacion - previo - en_mes)
        arrastre = pend_ini if mes > mes_base else 0.0
        if mes < mes_corte:
            proy = pend_ini
        else:
            proy = pend_ini if mes == mes_proy else 0.0
        filas.append(
            FilaProyeccion(
                mes=mes,
                tn_plan_activo=tn_obligacion if mes == mes_base else 0.0,
                tn_entregadas_mes=en_mes,
                tn_pendiente_inicio=pend_ini,
                tn_arrastre_recibido=arrastre,
                tn_pendiente_fin=pend_fin,
                tn_proyectada=proy,
            )
        )
    return filas


# --------------------------------------------------------------------------
# Entregas fisicas
# --------------------------------------------------------------------------

PESO_VERIFICADO_CPE = "VERIFICADO_CPE"
PESO_DIFERENCIA = "DIFERENCIA_PESO_CPE"
PESO_DECLARADO = "DECLARADO_PLANILLA"
PESO_NO_VERIFICADO = "PESO_NO_VERIFICADO"


def estado_peso_entrega(
    kg_planilla: Optional[float],
    kg_cpe: Optional[float],
    kg_planilla_mismo_ctg: Optional[float] = None,
    peso_sospechoso: float = 30000,
    tolerancia_kg: float = 0,
) -> str:
    """Clasifica el peso de una entrega (columna ESTADO_PESO).

    La CPE de ARCA (peso neto de descarga) prevalece cuando existe. Un mismo
    CTG puede repartirse en varias filas (lotes/contratos): se compara la suma
    de esas filas con la CPE. Sin CPE, un peso vacio o igual al valor de
    respaldo (30.000 kg) no se certifica.
    """

    total = kg_planilla_mismo_ctg if kg_planilla_mismo_ctg is not None else (kg_planilla or 0)
    if kg_cpe and kg_cpe > 0:
        if abs(total - kg_cpe) > tolerancia_kg:
            return PESO_DIFERENCIA
        return PESO_VERIFICADO_CPE
    if not kg_planilla or kg_planilla <= 0 or kg_planilla == peso_sospechoso:
        return PESO_NO_VERIFICADO
    return PESO_DECLARADO


def tn_valida_entrega(
    estado_peso: str,
    kg_planilla: Optional[float],
    kg_cpe: Optional[float],
    aceptar_declarado: bool,
    kg_planilla_mismo_ctg: Optional[float] = None,
    filas_mismo_ctg: int = 1,
) -> float:
    """Toneladas que cuentan como entregadas (columna TN_VALIDAS).

    Con diferencia contra la CPE se reparte el peso CPE en proporcion a los kilos
    de cada fila del mismo CTG, de modo que un camion nunca se cuenta dos veces.
    """

    kg_planilla = kg_planilla or 0
    total = kg_planilla_mismo_ctg if kg_planilla_mismo_ctg is not None else kg_planilla
    if estado_peso == PESO_VERIFICADO_CPE:
        return kg_planilla / 1000
    if estado_peso == PESO_DIFERENCIA:
        parte = kg_planilla / total if total else 1 / max(filas_mismo_ctg, 1)
        return (kg_cpe or 0) * parte / 1000
    if estado_peso == PESO_DECLARADO and aceptar_declarado:
        return kg_planilla / 1000
    return 0.0


# --------------------------------------------------------------------------
# Motor de asociacion LPG <-> contratos
# --------------------------------------------------------------------------


@dataclass
class ContratoRef:
    id: str
    cuit: str
    cod_grano: str
    campania: str
    tipo: str  # VENTA | CANJE
    estado: str
    alias_aprobado: bool


@dataclass
class LPGRef:
    coe: str
    tipo_liquidacion: str  # LPG | LPG_AJUSTE
    cuit_comprador: str
    cod_grano: str
    campania: str
    kg: float
    nro_contrato_arca: str = ""
    es_canje: str = ""


@dataclass
class Contexto:
    contratos: Dict[str, ContratoRef]
    clave_a_contratos: Dict[str, List[str]]  # clave normalizada -> ids del maestro
    equivalencias: Dict[str, Dict[str, List[str]]]  # clave -> {"APROBADA": [...], "PROPUESTA": [...]}
    liq2024: Dict[str, str]  # COE -> referencia de contrato registrada por ADMI-INF
    decisiones_manuales: Dict[str, str]  # COE -> id destino validado
    liq2024_como_validado: bool = True


@dataclass
class Decision:
    nivel: str  # A | B | C | AJ
    id_evaluado: str = ""
    metodo: str = ""
    estado: str = ""
    motivo: str = ""
    accion: str = ""
    n_candidatos: int = 0
    candidatos: List[str] = field(default_factory=list)


def resolver_referencia(clave: str, ctx: Contexto, incluir_propuestas: bool = False) -> List[str]:
    """Contratos a los que apunta una referencia.

    Si la clave existe en el maestro se usa el maestro; si no, las equivalencias
    APROBADAS (y las PROPUESTAS solo si se piden). Igual que las columnas
    N_REF_* / ID_REF_* de LPG_NORMALIZADAS.
    """

    if not clave:
        return []
    if clave in ctx.clave_a_contratos:
        return list(ctx.clave_a_contratos[clave])
    eq = ctx.equivalencias.get(clave, {})
    ids = list(eq.get("APROBADA", []))
    if incluir_propuestas and not ids:
        ids = list(eq.get("PROPUESTA", []))
    return ids


def candidatos_por_atributos(lpg: LPGRef, ctx: Contexto) -> List[str]:
    return [
        c.id
        for c in ctx.contratos.values()
        if c.cuit == lpg.cuit_comprador
        and c.cod_grano == lpg.cod_grano
        and c.campania == lpg.campania
        and c.estado != ESTADO_ANULADO
    ]


def decidir_lpg(lpg: LPGRef, ctx: Contexto) -> Decision:
    """Nivel A/B/C de una LPG (columnas NIVEL, METODO, MOTIVO de LPG_NORMALIZADAS).

    Prioridad: decision manual validada > LIQ.2024 (historico de ADMI-INF) >
    numero ARCA exacto o equivalencia aprobada > equivalencia propuesta >
    candidato unico por CUIT+grano+campania. Toda contradiccion de CUIT,
    grano o campania bloquea (nivel C). Sin evidencia validada, a lo sumo B.
    """

    if lpg.tipo_liquidacion != "LPG":
        if lpg.kg and lpg.kg > 0:
            return Decision("C", metodo="AJUSTE", estado="AJUSTE_CON_PESO_REVISAR",
                            motivo="Ajuste con kilos: definir efecto en toneladas (decision 12)",
                            accion="ADMI-INF: revisar ajuste y COE ajustado")
        return Decision("AJ", metodo="AJUSTE", estado="AJUSTE_SIN_EFECTO_TN",
                        motivo="Ajuste sin kilos: afecta importes, no toneladas")

    manual = ctx.decisiones_manuales.get(lpg.coe, "")
    ids_liq = resolver_referencia(clave_contrato(ctx.liq2024.get(lpg.coe, "")), ctx)
    ids_arca = resolver_referencia(clave_contrato(lpg.nro_contrato_arca), ctx)
    ids_arca_prop = (
        []
        if ids_arca
        else [
            i
            for i in ctx.equivalencias.get(clave_contrato(lpg.nro_contrato_arca), {}).get("PROPUESTA", [])
        ]
    )
    cands = candidatos_por_atributos(lpg, ctx)

    if manual:
        return Decision("A", manual, "MANUAL", "VALIDADA_MANUAL", "Decision validada por ADMI-INF")

    multiples = [x for x in (ids_liq, ids_arca, ids_arca_prop) if len(x) > 1]
    if multiples:
        return Decision("C", "", "REFERENCIA_AMBIGUA", "PENDIENTE_REVISION",
                        "La referencia apunta a mas de un contrato", "ADMI-INF: elegir contrato",
                        len(multiples[0]), multiples[0])

    id_liq = ids_liq[0] if ids_liq else ""
    id_arca = ids_arca[0] if ids_arca else ""
    id_prop = ids_arca_prop[0] if ids_arca_prop else ""

    if id_liq:
        id_eval, metodo = id_liq, "HISTORICO_LIQ2024"
    elif id_arca:
        id_eval, metodo = id_arca, "NRO_ARCA_O_EQUIVALENCIA"
    elif id_prop:
        id_eval, metodo = id_prop, "EQUIVALENCIA_PROPUESTA"
    elif len(cands) == 1:
        id_eval, metodo = cands[0], "CANDIDATO_UNICO"
    elif len(cands) > 1:
        return Decision("C", "", "MULTIPLES_CANDIDATOS", "PENDIENTE_REVISION",
                        f"{len(cands)} contratos con mismo CUIT, grano y campania",
                        "ADMI-INF: elegir contrato o registrar venta spot", len(cands), cands)
    else:
        return Decision("C", "", "SIN_CANDIDATOS", "PENDIENTE_IDENTIFICACION",
                        "Sin numero de contrato ni candidato en el maestro",
                        "ADMI-INF: identificar contrato, venta spot o alta faltante", 0, [])

    obs = []
    if id_liq and id_arca and id_liq != id_arca:
        obs.append("REFERENCIAS CONTRADICTORIAS")
    c = ctx.contratos.get(id_eval)
    if c is None:
        obs.append("CONTRATO INEXISTENTE")
    else:
        if c.cuit != lpg.cuit_comprador:
            obs.append("CUIT DISTINTO")
        if c.cod_grano != lpg.cod_grano:
            obs.append("GRANO DISTINTO")
        if lpg.campania and c.campania != lpg.campania:
            obs.append("CAMPANIA DISTINTA")
        if c.estado == ESTADO_ANULADO:
            obs.append("CONTRATO ANULADO")
    if obs:
        return Decision("C", id_eval, metodo, "PENDIENTE_REVISION", "; ".join(obs),
                        "ADMI-INF: resolver contradiccion", len(cands), cands)

    evidencia_validada = metodo == "NRO_ARCA_O_EQUIVALENCIA" or (
        metodo == "HISTORICO_LIQ2024" and ctx.liq2024_como_validado
    )
    if evidencia_validada and c.alias_aprobado:
        return Decision("A", id_eval, metodo, "VALIDADA_AUTO", "Referencia validada y controles OK",
                        "", len(cands), cands)
    motivo = "Propuesta: "
    motivo += "alias de contraparte sin aprobar" if evidencia_validada else "evidencia no validada"
    return Decision("B", id_eval, metodo, "PROPUESTA", motivo,
                    "ADMI-INF: aprobar o rechazar propuesta", len(cands), cands)
