"""Reglas de la integracion de contratos / LPG (replica Python de las formulas del libro)."""

from __future__ import annotations

from datetime import date

from afip_arca_sync.integracion_contratos import motor as m


def _meses(desde: date, n: int):
    return [m.sumar_meses(desde, i) for i in range(n)]


# ---------------------------------------------------------------- normalizacion

def test_clave_contrato_normaliza_sin_perder_original():
    assert m.clave_contrato("0876207597") == "876207597"
    assert m.clave_contrato(876207597) == "876207597"
    assert m.clave_contrato("25/16944/5") == "25169445"
    assert m.clave_contrato(99.1000429374) == "991000429374"
    assert m.clave_contrato("") == ""
    assert m.clave_contrato(None) == ""


def test_id_texto_y_campania():
    assert m.id_texto(30708762233.0) == "30708762233"
    assert m.id_texto("330131961439") == "330131961439"
    assert m.campania_codigo("25/26") == "2526"
    assert m.campania_codigo(2526) == "2526"


def test_norm_nombre_quita_acentos():
    assert m.norm_nombre(" Maíz  Flynt ") == "MAIZ FLYNT"


# ---------------------------------------------------------------- contratos

def test_contrato_sin_fijacion_queda_pendiente_y_sin_obligacion():  # T05
    e = m.estado_contrato("C1", 1000, date(2026, 11, 1), [])
    assert e.estado == m.ESTADO_PENDIENTE_FIJACION
    assert e.tn_obligacion_activa == 0
    assert e.tn_pendiente_fijacion == 1000


def test_fijacion_parcial_y_precio_ponderado():
    ev = [
        m.EventoContrato("C1", "FIJACION_PRECIO", "APROBADO", 500, 220),
        m.EventoContrato("C1", "FIJACION_PRECIO", "APROBADO", 500, 227),
        m.EventoContrato("C1", "FIJACION_PRECIO", "PENDIENTE_APROBACION", 650, 230),
    ]
    e = m.estado_contrato("C1", 1650, date(2026, 9, 1), ev)
    assert e.estado == m.ESTADO_ACTIVO
    assert e.tn_obligacion_activa == 1000
    assert e.tn_pendiente_fijacion == 650
    assert round(e.precio_ponderado, 2) == 223.5


def test_anulacion_aprobada_detiene_obligacion():
    ev = [
        m.EventoContrato("C1", "FIJACION_PRECIO", "APROBADO", 300, 320),
        m.EventoContrato("C1", "ANULACION", "APROBADO"),
    ]
    e = m.estado_contrato("C1", 300, date(2026, 5, 1), ev)
    assert e.estado == m.ESTADO_ANULADO
    assert e.tn_obligacion_activa == 0


def test_reprogramacion_cambia_mes_base_no_el_original():
    ev = [
        m.EventoContrato("C1", "FIJACION_PRECIO", "APROBADO", 100, 300),
        m.EventoContrato("C1", "REPROGRAMACION_MES", "APROBADO", mes_nuevo=date(2026, 10, 1)),
    ]
    e = m.estado_contrato("C1", 100, date(2026, 7, 1), ev)
    assert e.mes_base == date(2026, 10, 1)


# ---------------------------------------------------------------- arrastre

def test_arrastre_julio_agosto():  # T07
    meses = _meses(date(2026, 6, 1), 5)
    entregas = {date(2026, 7, 1): 500.0, date(2026, 8, 1): 500.0}
    filas = {f.mes: f for f in m.proyeccion_contrato(1000, date(2026, 7, 1), entregas, meses, date(2026, 8, 1))}
    jul, ago, sep = filas[date(2026, 7, 1)], filas[date(2026, 8, 1)], filas[date(2026, 9, 1)]
    assert jul.tn_plan_activo == 1000 and jul.tn_pendiente_fin == 500 and jul.tn_proyectada == 1000
    assert ago.tn_arrastre_recibido == 500 and ago.tn_proyectada == 500 and ago.tn_pendiente_fin == 0
    assert sep.tn_proyectada == 0 and sep.tn_arrastre_recibido == 0
    assert filas[date(2026, 6, 1)].tn_proyectada == 0


def test_arrastre_no_se_acumula_despues_del_corte():
    meses = _meses(date(2026, 7, 1), 6)
    filas = m.proyeccion_contrato(1000, date(2026, 7, 1), {date(2026, 7, 1): 400.0}, meses, date(2026, 9, 1))
    proy = {f.mes: f.tn_proyectada for f in filas}
    assert proy[date(2026, 9, 1)] == 600
    assert proy[date(2026, 10, 1)] == 0 and proy[date(2026, 11, 1)] == 0


def test_arrastre_cruza_anio():
    meses = _meses(date(2026, 11, 1), 4)
    filas = {f.mes: f for f in m.proyeccion_contrato(300, date(2026, 12, 1), {}, meses, date(2027, 1, 1))}
    assert filas[date(2027, 1, 1)].tn_arrastre_recibido == 300
    assert filas[date(2027, 1, 1)].tn_proyectada == 300


def test_entrega_excedente_no_genera_saldo_negativo():
    meses = _meses(date(2026, 5, 1), 2)
    filas = m.proyeccion_contrato(300, date(2026, 5, 1), {date(2026, 5, 1): 330.0}, meses, date(2026, 5, 1))
    assert filas[0].tn_pendiente_fin == 0 and filas[1].tn_pendiente_inicio == 0


# ---------------------------------------------------------------- entregas

def test_peso_respaldo_30000_no_se_certifica():  # T11
    est = m.estado_peso_entrega(30000, None)
    assert est == m.PESO_NO_VERIFICADO
    assert m.tn_valida_entrega(est, 30000, None, True) == 0


def test_peso_cpe_prevalece_y_reparte_ctg_en_varias_filas():
    est = m.estado_peso_entrega(15000, 31000, kg_planilla_mismo_ctg=30000)
    assert est == m.PESO_DIFERENCIA
    tn = m.tn_valida_entrega(est, 15000, 31000, True, kg_planilla_mismo_ctg=30000, filas_mismo_ctg=2)
    assert round(tn, 3) == 15.5
    assert m.estado_peso_entrega(15000, 30000, kg_planilla_mismo_ctg=30000) == m.PESO_VERIFICADO_CPE


def test_peso_declarado_depende_del_parametro():
    est = m.estado_peso_entrega(28000, None)
    assert est == m.PESO_DECLARADO
    assert m.tn_valida_entrega(est, 28000, None, True) == 28
    assert m.tn_valida_entrega(est, 28000, None, False) == 0


# ---------------------------------------------------------------- motor LPG

CUIT_BUNGE = "30700869918"
CUIT_BAYER = "30503508725"


def _ctx(alias_ok=True, liq2024=None, eqs=None, decisiones=None):
    contratos = {
        "CTR-1": m.ContratoRef("CTR-1", CUIT_BAYER, "23", "2526", "CANJE", m.ESTADO_ACTIVO, alias_ok),
        "CTR-2": m.ContratoRef("CTR-2", CUIT_BUNGE, "19", "2526", "VENTA", m.ESTADO_ACTIVO, alias_ok),
        "CTR-3": m.ContratoRef("CTR-3", CUIT_BUNGE, "19", "2526", "VENTA", m.ESTADO_ACTIVO, alias_ok),
        "CTR-4": m.ContratoRef("CTR-4", "30711575185", "23", "2526", "VENTA", m.ESTADO_ACTIVO, alias_ok),
    }
    claves = {"876140738": ["CTR-1"], "1000516784": ["CTR-2"], "1000516787": ["CTR-3"], "HUEVOSKSRLCONTRATO": ["CTR-4"]}
    return m.Contexto(contratos, claves, eqs or {}, liq2024 or {}, decisiones or {})


def _lpg(coe, cuit, grano, nro="", tipo="LPG", kg=30000):
    return m.LPGRef(coe, tipo, cuit, grano, "2526", kg, nro)


def test_t01_denominacion_distinta_se_resuelve_por_cuit_y_liq2024():
    ctx = _ctx(liq2024={"330131953920": "876140738"})
    d = m.decidir_lpg(_lpg("330131953920", CUIT_BAYER, "23"), ctx)
    assert d.nivel == "A" and d.id_evaluado == "CTR-1"


def test_t02_numero_arca_distinto_requiere_equivalencia():
    sin_eq = _ctx()
    d = m.decidir_lpg(_lpg("330131961439", CUIT_BUNGE, "19", nro="7202689696227"), sin_eq)
    assert d.nivel == "C" and d.metodo == "MULTIPLES_CANDIDATOS"
    propuesta = _ctx(eqs={"7202689696227": {"PROPUESTA": ["CTR-2"]}})
    d = m.decidir_lpg(_lpg("330131961439", CUIT_BUNGE, "19", nro="7202689696227"), propuesta)
    assert d.nivel == "B" and d.id_evaluado == "CTR-2"
    aprobada = _ctx(eqs={"7202689696227": {"APROBADA": ["CTR-2"]}})
    d = m.decidir_lpg(_lpg("330131961439", CUIT_BUNGE, "19", nro="7202689696227"), aprobada)
    assert d.nivel == "A" and d.id_evaluado == "CTR-2"


def test_t03_contradiccion_de_grano_bloquea():
    ctx = _ctx(liq2024={"330131351678": "HUEVOS K SRL CONTRATO"})
    d = m.decidir_lpg(_lpg("330131351678", "30711575185", "19"), ctx)
    assert d.nivel == "C" and "GRANO DISTINTO" in d.motivo


def test_t04_varios_candidatos_no_se_imputan():
    d = m.decidir_lpg(_lpg("1", CUIT_BUNGE, "19"), _ctx())
    assert d.nivel == "C" and d.n_candidatos == 2 and d.id_evaluado == ""


def test_alias_no_aprobado_limita_a_nivel_b():
    ctx = _ctx(alias_ok=False, liq2024={"9": "1000516784"})
    d = m.decidir_lpg(_lpg("9", CUIT_BUNGE, "19"), ctx)
    assert d.nivel == "B" and d.estado == "PROPUESTA"


def test_equivalencia_en_conflicto_es_ambigua():
    ctx = _ctx(eqs={"504202567911127": {"PROPUESTA": ["CTR-2", "CTR-3"]}})
    d = m.decidir_lpg(_lpg("2", CUIT_BUNGE, "19", nro="504202567911127"), ctx)
    assert d.nivel == "C" and d.metodo == "REFERENCIA_AMBIGUA"


def test_decision_manual_prevalece():
    ctx = _ctx(decisiones={"3": "SPOT-0001"})
    d = m.decidir_lpg(_lpg("3", CUIT_BUNGE, "19"), ctx)
    assert d.nivel == "A" and d.id_evaluado == "SPOT-0001" and d.metodo == "MANUAL"


def test_ajustes_no_imputan_toneladas():  # T09
    ctx = _ctx()
    assert m.decidir_lpg(_lpg("4", CUIT_BUNGE, "19", tipo="LPG_AJUSTE", kg=0), ctx).nivel == "AJ"
    assert m.decidir_lpg(_lpg("5", CUIT_BUNGE, "19", tipo="LPG_AJUSTE", kg=29200), ctx).estado == "AJUSTE_CON_PESO_REVISAR"


def test_reproceso_es_idempotente():  # T10
    ctx = _ctx(liq2024={"330131953920": "876140738"})
    lpg = _lpg("330131953920", CUIT_BAYER, "23")
    assert m.decidir_lpg(lpg, ctx) == m.decidir_lpg(lpg, ctx)
