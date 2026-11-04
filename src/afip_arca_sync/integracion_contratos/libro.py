"""Genera el libro "INTEGRACION CONTRATOS LPG MACONDO" (.xlsx para convertir a Google Sheets).

El libro lee las fuentes con IMPORTRANGE (solo lectura) y calcula todo con
formulas de Google Sheets (LET, MAP, LAMBDA, FILTER, XLOOKUP, VSTACK...). Los
datos tipeados son solo la carga inicial del maestro y las tablas que
ADMI-INF mantiene (eventos, decisiones, alias, equivalencias, ventas spot).

Las referencias entre tablas se arman desde un registro de columnas para no
escribir letras a mano. Restricciones verificadas al convertir .xlsx a Google
Sheets: no usar rangos abiertos (A2:A) fuera de cadenas de IMPORTRANGE, y no
pasar arrays calculados como argumento de retorno de XLOOKUP.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Sequence

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from . import VERSION_REGLAS
from .semillas import Semillas

ID_CEREALES = "1_pj1UVvQZgQNvSnxVnIvnGcvPOYk5bYyuYzv12KH_Wo"
ID_CPE_LPG = "16WbEsCETHf97y5veXGOQQc-9kcrvIuODwqZyJaMA0fQ"
ID_CONTRATOS26 = "1bb0Sg5TrHWjzY8JFNi5r8FUUIO6slLEpX2dsnyyAvwc"

FONT = "Arial"
AZUL_ENCABEZADO = "1F3864"
COLOR_INPUT = "0000FF"
COLOR_ENLACE_EXTERNO = "C00000"
AMARILLO = "FFF2CC"
GRIS_CALC = "F2F2F2"

# --------------------------------------------------------------------------
# Expresiones reutilizables
# --------------------------------------------------------------------------


def KEY(x: str) -> str:
    """Clave de contrato (= motor.clave_contrato)."""

    return (
        f'IF({x}="","",REGEXREPLACE(IF(ISNUMBER({x}),IF({x}=INT({x}),TEXT({x},"0"),'
        f'REGEXREPLACE(TEXT({x}*10^10,"0"),"0+$","")),REGEXREPLACE(UPPER({x}),"[^A-Z0-9]","")),"^0+",""))'
    )


def TXT(x: str) -> str:
    """COE/CTG/CUIT como texto (= motor.id_texto)."""

    return f'IF({x}="","",IF(ISNUMBER({x}),TEXT({x},"0"),TRIM({x})))'


def NORM(x: str) -> str:
    """Nombre normalizado (= motor.norm_nombre)."""

    e = f'UPPER(TRIM(REGEXREPLACE(TO_TEXT({x}),"\\s+"," ")))'
    for a, b in zip("ÁÉÍÓÚÜÑ", "AEIOUUN"):
        e = f'SUBSTITUTE({e},"{a}","{b}")'
    return e


# --------------------------------------------------------------------------
# Registro de tablas
# --------------------------------------------------------------------------


@dataclass
class Tabla:
    nombre: str
    columnas: List[str]
    filas: int  # ultima fila de datos considerada por las formulas
    prefijo: str = ""
    clave: str = ""  # columna que marca filas con datos
    fila_encabezado: int = 1

    def letra(self, col: str) -> str:
        return get_column_letter(self.columnas.index(col) + 1)

    def idx(self, col: str) -> int:
        return self.columnas.index(col) + 1

    def nombre_rango(self, col: str) -> str:
        limpio = col.replace("Ñ", "N").replace("ñ", "n")
        return f"{self.prefijo}_{limpio}"

    def a1(self, col: str) -> str:
        l = self.letra(col)
        return f"'{self.nombre}'!${l}${self.fila_encabezado + 1}:${l}${self.filas}"

    def r(self, col: str) -> str:
        """Rango con nombre de la columna (p. ej. CM_TN_OBLIGACION_ACTIVA)."""

        RANGOS_USADOS[self.nombre_rango(col)] = self.a1(col)
        return self.nombre_rango(col)

    def f(self, col: str) -> str:
        """Columna filtrada a las filas con datos (todas las f() de una tabla quedan alineadas)."""

        return f'FILTER({self.r(col)},{self.r(self.clave or self.columnas[0])}<>"")'


RANGOS_USADOS: Dict[str, str] = {}


def MAP(tabla: Tabla, pares: Sequence[tuple], cuerpo: str) -> str:
    """Columna calculada fila a fila sobre el rango acotado de la tabla; filas vacias quedan en blanco."""

    clave = tabla.clave or tabla.columnas[0]
    pares = list(pares)
    nombres = [c for c, _ in pares]
    if clave in nombres:
        pk = pares[nombres.index(clave)][1]
    else:
        pk = "x_key"
        pares = [(clave, pk)] + pares
    arrays = ",".join(tabla.r(c) for c, _ in pares)
    params = ",".join(p for _, p in pares)
    return f'=MAP({arrays},LAMBDA({params},IF({pk}="","",{cuerpo})))'


# --------------------------------------------------------------------------
# Definicion de tablas
# --------------------------------------------------------------------------

PAR = "PARAMETROS"

CM_INPUTS = [
    "ID_CONTRATO_INTERNO", "NRO_CONTRATO_COMERCIAL", "CONTRAPARTE_ORIGEN", "CORREDOR", "TIPO",
    "CAMPAÑA", "GRANO_ORIGEN", "TN_COMPROMETIDAS_ORIGINALES", "MONEDA_PRECIO", "PRECIO_ORIGEN",
    "CONDICION_ORIGEN", "TN_FIJADA_ORIGEN", "PRECIO_FINANZAS", "TN_FIJADA_FINANZAS", "DOC_FINANZAS",
    "MES_ENTREGA_ORIGINAL", "ENTREGA_DESDE", "ENTREGA_HASTA", "DESTINO", "DOCUMENTO_ORIGEN",
    "OBSERVACIONES_CARGA", "AUTORIZADO_POR", "FECHA_AUTORIZACION", "FECHA_CARGA", "USUARIO_CARGA", "CLAVE_CARGA",
]
CM = Tabla("CONTRATOS_MAESTRO", CM_INPUTS + [
    # calculadas
    "CLAVE_NRO", "CONTRAPARTE_ID", "CUIT_CONTRAPARTE", "ESTADO_ALIAS", "COD_GRANO", "CAMPAÑA_COD",
    "TN_FIJADA_INICIAL", "PRECIO_INICIAL", "TN_FIJADAS", "PRECIO_FIJADO_PONDERADO", "ANULADO",
    "ESTADO_CONTRACTUAL", "MES_BASE_PROYECCION",
    "TN_OBLIGACION_ACTIVA", "TN_PENDIENTE_FIJACION", "TN_ENTREGADAS_VALIDAS", "TN_ENTREGADAS_NO_CONTABILIZADAS",
    "TN_LIQUIDADAS_VALIDADAS", "TN_LIQUIDADAS_PROPUESTAS", "TN_PENDIENTE_ENTREGA", "TN_EXCEDENTE",
    "TN_PENDIENTE_LIQUIDACION", "VALOR_PENDIENTE_USD", "INGRESO_COMERCIAL_PENDIENTE_USD",
    "VALOR_CANJE_PENDIENTE_NO_CAJA_USD", "VIGENTE_EN_FUENTE", "ALERTAS",
], 601, "CM")

# Staging del maestro: CEREALES!CONTRATOS normalizado, mismas columnas que CM_INPUTS
STC = Tabla("STG_CONTRATOS", CM_INPUTS + ["CLAVE_NRO"], 601, "STC")

# Equivalencias sugeridas (numero ARCA x imputacion historica de LIQ.2024), calculadas
SUG = Tabla("EQUIVALENCIAS_SUGERIDAS", [
    "CLAVE_ARCA", "ID_CONTRATO", "N_COE", "CONTRATOS_PARA_ESTA_CLAVE", "ESTADO_EN_TABLA", "ESTADO_SUGERENCIA",
    "NRO_CONTRATO_MAESTRO", "CONTRAPARTE", "EJEMPLO_COE",
], 1001, "SUG")

EV = Tabla("EVENTOS_CONTRATO", [
    "ID_EVENTO", "ID_CONTRATO", "TIPO_EVENTO", "FECHA_EFECTO", "TN", "PRECIO", "MONEDA", "MES_NUEVO",
    "ESTADO", "AUTORIZADO_POR", "DOCUMENTO", "MOTIVO", "USUARIO", "FECHA_CARGA",
    "NRO_CONTRATO", "CONTROL",
], 1501, "EV")
EV_INPUTS = EV.columnas[:14]

OP = Tabla("OPERACIONES_PUNTUALES", [
    "ID_OPERACION", "FECHA_ORDEN", "AUTORIZACION_DIRECCION", "CONTRAPARTE", "GRANO", "CAMPAÑA",
    "TN_OPERACION", "PRECIO", "MONEDA", "MES_ENTREGA_PREVISTA", "TIPO", "REFERENCIA_DOCUMENTAL",
    "REFERENCIA_LOGISTICA", "ESTADO", "FECHA_CARGA", "USUARIO",
    "CUIT", "COD_GRANO", "CLAVE_REF_LOGISTICA", "TN_ENTREGADAS", "TN_LIQUIDADAS", "TN_PENDIENTE",
    "INGRESO_PREVISTO_USD", "ALERTAS",
], 301, "OP")
OP_INPUTS = OP.columnas[:16]

LPG = Tabla("LPG_NORMALIZADAS", [
    "COE", "FECHA_EMISION", "MES_EMISION", "TIPO_LIQUIDACION", "TIPO_AJUSTE", "COE_AJUSTADO",
    "CUIT_COMPRADOR", "COD_GRANO", "CAMPAÑA", "KG", "TN", "NRO_CONTRATO_ARCA", "ES_CANJE_ARCA",
    "IMPORTE_TOTAL_ARS", "DENOMINACION_ARCA", "FECHA_SYNC",
    # motor
    "REF_LIQ2024", "CLAVE_LIQ2024", "N_REF_LIQ2024", "ID_REF_LIQ2024", "CLAVE_ARCA", "N_REF_ARCA",
    "ID_REF_ARCA", "N_PROPUESTAS_ARCA", "ID_PROPUESTA_ARCA", "ID_DECISION_MANUAL", "N_CANDIDATOS",
    "ID_CANDIDATO_UNICO", "CANDIDATOS", "METODO", "ID_EVALUADO", "CONTROLES", "ALIAS_APROBADO",
    "NIVEL", "ESTADO_IMPUTACION", "ID_CONTRATO_IMPUTADO", "MOTIVO", "SIGUIENTE_ACCION", "COE_REPETIDO",
], 3001, "LPG")

DEC = Tabla("DECISIONES_LPG", [
    "ID_DECISION", "COE", "TIPO_DESTINO", "ID_DESTINO", "TN_IMPUTADAS", "ESTADO", "USUARIO", "FECHA",
    "MOTIVO", "EVIDENCIA", "VERSION_REGLAS",
    "COE_ESTADO", "TN_EFECTIVAS", "FECHA_EMISION", "MES_EMISION", "DIAS_SYNC_A_DECISION", "CONTROL",
], 1501, "DEC")
DEC_INPUTS = DEC.columnas[:11]

IMP = Tabla("IMPUTACIONES_LPG", [
    "COE", "FECHA_EMISION", "MES_EMISION", "ORIGEN", "TIPO_DESTINO", "ID_DESTINO", "TN_IMPUTADAS",
    "METODO", "NIVEL", "ESTADO", "MOTIVO", "VERSION_REGLAS",
    "GRANO_DESTINO", "CAMPAÑA_DESTINO", "TIPO_OPERACION",
], 4001, "IMP")

ENT = Tabla("ENTREGAS_FISICAS", [
    "ID_ENTREGA", "FUENTE", "FILA_ORIGEN", "FECHA", "MES", "CAMPAÑA", "TIPO_OPERACION", "CAMPO",
    "GRANO", "DESTINATARIO", "DESTINO", "CARTA_PORTE", "CTG", "REF_CONTRATO", "KG_PLANILLA",
    # calculadas
    "CTG_VALIDO", "FILAS_MISMO_CTG", "KG_PLANILLA_MISMO_CTG", "KG_CPE", "ESTADO_PESO", "TN_VALIDAS",
    "TN_NO_CONTABILIZADAS", "CLAVE_REF", "COD_GRANO", "N_CONTRATOS_REF", "ID_CONTRATO_REF",
    "ID_OPERACION_SPOT", "ESTADO_ASIGNACION", "ID_CONTRATO_ASIGNADO", "OBSERVACIONES",
], 8001, "ENT")

REP = Tabla("REPROGRAMACION_MENSUAL", [
    "ID_CONTRATO", "MES", "TIPO", "GRANO", "CAMPAÑA", "ESTADO", "MES_BASE", "MES_ORIGINAL",
    "TN_OBLIGACION", "TN_PLAN_ORIGINAL", "TN_PLAN_ACTIVO", "TN_ENTREGADAS_MES", "TN_ENTREGADAS_PREVIAS",
    "TN_PENDIENTE_INICIO", "TN_ARRASTRE_RECIBIDO", "TN_PENDIENTE_FIN", "TN_PROYECTADA",
    "TN_LIQUIDADAS_MES", "PRECIO_APLICABLE", "INGRESO_COMERCIAL_PROYECTADO_USD",
    "VALOR_CANJE_NO_CAJA_USD", "ETIQUETA_ARRASTRE", "TN_PENDIENTE_FIJACION_MES_ORIGINAL",
], 14401, "REP")

CON = Tabla("CONCILIACION_PLANILLA", [
    "HOJA", "FILA", "MES", "GRANO", "CLIENTE", "CONTRATO_NRO", "TIPO", "COMPROMETIDAS",
    "ENTREGADAS_MANUAL", "PRECIO_FIJADO", "PXQ", "FLETE_ESTIMADO", "FLETE", "RET_Y_DEDUCC",
    "NETO_A_COBRAR", "LIQUIDADO_TN",
    "CLAVE", "N_CONTRATOS", "ID_CONTRATO", "ESTADO_VINCULO", "TN_MAESTRO", "DIF_TN",
    "ENTREGADAS_INTEGRADAS", "DIF_ENTREGADAS", "LIQUIDADAS_INTEGRADAS", "PRECIO_MAESTRO",
    "DIF_PRECIO", "OBSERVACIONES",
], 1001, "CON")

EQ = Tabla("EQUIVALENCIAS_CONTRATOS", [
    "ID_EQUIVALENCIA", "REFERENCIA", "TIPO_REFERENCIA", "ID_CONTRATO", "ESTADO", "EVIDENCIA", "FUENTE",
    "VALIDADO_POR", "FECHA_VALIDACION", "JUSTIFICACION",
    "CLAVE", "CLAVE_ESTADO", "NRO_CONTRATO_MAESTRO", "CONTRAPARTE", "CONTROL",
], 601, "EQ")
EQ_INPUTS = EQ.columnas[:10]

AL = Tabla("ALIAS_CONTRAPARTES", [
    "ALIAS", "CONTRAPARTE_ID", "ESTADO", "FUENTE", "EVIDENCIA", "VALIDADO_POR", "FECHA_VALIDACION",
    "JUSTIFICACION", "CUIT", "RAZON_SOCIAL", "CLAVE_NORM",
], 301, "AL")
AL_INPUTS = AL.columnas[:8]

MC = Tabla("MAESTRO_CONTRAPARTES", ["CONTRAPARTE_ID", "RAZON_SOCIAL", "CUIT", "FUENTE", "ESTADO_PADRON"], 301, "MC")

GR = Tabla("DICCIONARIO_GRANOS", [
    "NOMBRE_ORIGEN", "COD_GRANO", "ESTADO", "EVIDENCIA", "CLAVE_NORM", "NOMBRE_ARCA", "",
    "COD_ARCA", "NOMBRE_OFICIAL_ARCA",
], 201, "GR")

CP = Tabla("STG_CP", ["CTG", "PESO_NETO_DESCARGA"], 15001, "CPE")
LQ = Tabla("STG_LIQ2024", ["COE", "NRO_CONTRATO", "CONTRAPARTE", "GRANO", "FECHA"], 4001, "LQ")

PARAMETROS = [
    # nombre, valor, descripcion, estado
    ("P_ID_CEREALES", ID_CEREALES, "ID del Google Sheet CEREALES MACONDO (fuente de contratos, movimientos y LIQ.2024). Solo lectura.", "CONFIRMADO"),
    ("P_ID_CPE", ID_CPE_LPG, "ID del Google Sheet cpe_lpg_lsg_macondo_auto (LPG, CP, dic_granos). Solo lectura.", "CONFIRMADO"),
    ("P_ID_CONTRATOS26", ID_CONTRATOS26, "ID del Google Sheet CONTRATOS 2026 MACONDO (PLANILLA, CONTRATOS 2627, AUXILIAR). Solo lectura.", "CONFIRMADO"),
    ("P_FECHA_CORTE", date(2026, 11, 4), "Fecha de corte de la proyeccion. Actualizar al cierre de cada mes.", "CONFIRMADO"),
    ("P_MES_CORTE", "=EOMONTH(P_FECHA_CORTE,-1)+1", "Primer dia del mes de corte (calculado).", "CALCULADO"),
    ("P_MES_INICIO", date(2026, 1, 1), "Primer mes de REPROGRAMACION_MENSUAL y del tablero.", "CONFIRMADO"),
    ("P_MESES", 24, "Cantidad de meses proyectados (el tablero muestra 24 filas).", "CONFIRMADO"),
    ("P_REGLA_ARRASTRE", "MES_SIGUIENTE", "El saldo pendiente pasa al mes siguiente; Direccion puede reprogramar con un evento REPROGRAMACION_MES (decision 3).", "HIPOTESIS_PROVISIONAL"),
    ("P_LIQ2024_VALIDADO", "SI", "SI: la imputacion historica de LIQ.2024 (ADMI-INF) cuenta como evidencia validada para nivel A. NO: queda como propuesta (nivel B).", "HIPOTESIS_PROVISIONAL"),
    ("P_ACEPTAR_DECLARADO", "SI", "SI: entregas sin CPE pero con kilos de planilla distintos de 30.000 cuentan como entregadas (marcadas DECLARADO_PLANILLA). NO: solo cuentan las verificadas con CPE (decision 13).", "HIPOTESIS_PROVISIONAL"),
    ("P_PESO_SOSPECHOSO", 30000, "Kilos usados como respaldo en PRINCIPAL cuando falta el peso: nunca se certifican sin CPE.", "CONFIRMADO"),
    ("P_TOL_PESO_KG", 0, "Tolerancia en kg entre planilla y CPE para considerar el peso verificado.", "HIPOTESIS_PROVISIONAL"),
    ("P_TOL_EXCESO_TN", 0, "Toneladas de exceso de entrega toleradas antes de alertar (decision 7).", "HIPOTESIS_PROVISIONAL"),
    ("P_VERSION_REGLAS", VERSION_REGLAS, "Version de las reglas del motor; se graba en cada imputacion.", "CONFIRMADO"),
    ("P_CUIT_MACONDO", "30708762233", "CUIT de Macondo SRL (vendedor en las LPG).", "CONFIRMADO"),
    ("P_FLETE_REF_USD_TN", f'=IFERROR(IMPORTRANGE(P_ID_CONTRATOS26,"AUXILIAR!A2"),"sin acceso")', "Flete estimado ponderado de CONTRATOS 2026 (referencia; el libro no lo descuenta).", "REFERENCIA"),
    ("P_MONEDA", "USD", "Moneda de precios contractuales. Los importes LPG estan en ARS y no se convierten (decision 5).", "CONFIRMADO"),
]


# --------------------------------------------------------------------------
# Construccion
# --------------------------------------------------------------------------


class Libro:
    def __init__(self, s: Semillas):
        self.s = s
        self.wb = Workbook()
        self.wb.remove(self.wb.active)
        self.fuentes: List[list] = []
        self.notas: List[tuple] = []

    # ---------- estilos ----------
    def encabezado(self, ws, tabla: Tabla, inputs: Sequence[str] = ()):
        fila = tabla.fila_encabezado
        for i, h in enumerate(tabla.columnas, start=1):
            if not h:
                continue
            c = ws.cell(fila, i, h)
            c.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO if h in inputs or not inputs else "44546A")
            c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.freeze_panes = ws.cell(fila + 1, 2)
        ws.row_dimensions[fila].height = 30

    def anchos(self, ws, tabla: Tabla, por_defecto=14, especiales: Optional[Dict[str, int]] = None):
        especiales = especiales or {}
        for i, h in enumerate(tabla.columnas, start=1):
            ws.column_dimensions[get_column_letter(i)].width = especiales.get(h, por_defecto)

    def reservar_filas(self, ws, hasta: int):
        """Asegura que la grilla tenga filas suficientes para los resultados en cascada."""

        ws.cell(hasta, 1).font = Font(name=FONT, size=10)

    def formula(self, ws, tabla: Tabla, col: str, f: str):
        c = ws.cell(tabla.fila_encabezado + 1, tabla.idx(col), f)
        c.font = Font(name=FONT, size=10)

    def valor(self, ws, fila, col, v, entrada=True, fmt=None):
        c = ws.cell(fila, col, v)
        c.font = Font(name=FONT, size=10, color=COLOR_INPUT if entrada else "000000")
        if fmt:
            c.number_format = fmt
        return c

    def formato_cols(self, ws, tabla: Tabla, cols: Sequence[str], fmt: str, hasta: Optional[int] = None):
        """Formato de numero por columna (estilo de columna, no celda por celda, para que el archivo sea liviano)."""

        for col in cols:
            ws.column_dimensions[tabla.letra(col)].number_format = fmt

    def lista(self, ws, rango: str, opciones: Sequence[str]):
        dv = DataValidation(type="list", formula1='"' + ",".join(opciones) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(rango)

    def nota(self, hoja, texto: str):
        """Las notas van a la seccion HOJAS de LEEME (sin comentarios de celda: el archivo debe ser liviano)."""

        nombre = hoja if isinstance(hoja, str) else hoja.title
        self.notas.append((nombre, texto))

    def fuente(self, *fila):
        self.fuentes.append(list(fila))

    # ---------- hojas ----------
    def construir(self) -> Workbook:
        RANGOS_USADOS.clear()
        self.wb.create_sheet("LEEME")
        self.h_tablero()
        self.h_control()
        self.h_cola_lpg()
        self.h_cola_entregas()
        self.h_contratos()
        self.h_eventos()
        self.h_operaciones()
        self.h_lpg()
        self.h_decisiones()
        self.h_imputaciones()
        self.h_entregas()
        self.h_reprogramacion()
        self.h_conciliacion()
        self.h_equivalencias()
        self.h_sugeridas()
        self.h_alias()
        self.h_contrapartes()
        self.h_granos()
        self.h_parametros()
        self.h_pruebas()
        self.h_historial()
        self.h_auditoria()
        self.h_stg_contratos()
        self.h_stg()
        self.h_fuentes()
        self.h_leeme()
        for nombre, ref in sorted(RANGOS_USADOS.items()):
            self.wb.defined_names[nombre] = DefinedName(nombre, attr_text=ref)
        return self.wb

    # LEEME --------------------------------------------------------------
    def h_leeme(self):
        ws = self.wb["LEEME"]
        ws.column_dimensions["A"].width = 130
        lineas = [
            ("INTEGRACION DE CONTRATOS, ENTREGAS, LPG Y PROYECCION COMERCIAL - MACONDO SRL", "t"),
            (f"Prototipo para validacion de ADMI-INF, Finanzas y Direccion. Reglas {VERSION_REGLAS}. Las fuentes se leen con IMPORTRANGE y nunca se modifican. Documentacion completa: docs/integracion_contratos/README.md del repositorio Automatizacion_CPE_LIQ.", ""),
            ("PRIMER USO (una sola vez, despues de ejecutar instalarIntegracion)", "h"),
            ("1. Permitir acceso a las fuentes: en STG_CONTRATOS!A2, LPG_NORMALIZADAS!A2, ENTREGAS_FISICAS!A2, CONCILIACION_PLANILLA!A2, STG_CP!A2, STG_LIQ2024!A2 y DICCIONARIO_GRANOS!H2, si la celda muestra #REF!, pasar el mouse y hacer clic en 'Permitir acceso'. Son tres archivos: CEREALES MACONDO, cpe_lpg_lsg_macondo_auto y CONTRATOS 2026 MACONDO.", ""),
            ("2. Revisar CONTRATOS_MAESTRO (se llena desde STG_CONTRATOS) y, validada la carga, congelarlo con el menu Macondo > Congelar maestro de contratos. Desde ahi los contratos no cambian aunque cambie CEREALES; las altas se suman con Macondo > Incorporar contratos nuevos.", ""),
            ("3. ALIAS_CONTRAPARTES: aprobar o rechazar las filas PROPUESTO (BUNGE, AGD, LDC, MONSANTO...) con VALIDADO_POR y FECHA. Sin alias aprobado una LPG no pasa de nivel B.", ""),
            ("4. EQUIVALENCIAS_SUGERIDAS: copiar a EQUIVALENCIAS_CONTRATOS las que se aprueben o rechacen. Las de CONFLICTO no se aprueban sin ver el comprobante.", ""),
            ("5. DICCIONARIO_GRANOS: completar codigos y aprobar equivalencias (p. ej. MAIZ FLYNT = 26). 6. Menu Macondo > Activar bitacora de ediciones y Proteger hojas calculadas.", ""),
            ("NIVELES DEL MOTOR LPG", "h"),
            ("A: imputacion validada (decision manual, LIQ.2024 o numero ARCA/equivalencia aprobada; CUIT, grano y campaña coinciden; alias aprobado). B: propuesta, se informa aparte. C: excepcion bloqueada hasta decision de ADMI-INF. AJ: ajuste sin kilos.", ""),
            ("CONVENCIONES", "h"),
            ("Azul: dato tipeado. Negro: formula. Verde: vinculo interno. Rojo: lectura de otro archivo. Encabezado gris: columna calculada. Amarillo: hipotesis o dato pendiente de aprobacion. Toneladas netas; precios en USD; importes LPG en ARS sin convertir. Ingreso comercial previsto no es cobro.", ""),
            ("CIERRE MENSUAL", "h"),
            ("Resolver COLA_LPG y COLA_ENTREGAS; registrar eventos de contratos; actualizar P_FECHA_CORTE; guardar corte (Macondo > Guardar corte de proyeccion); verificar PRUEBAS.", ""),
        ]
        lineas += [("", ""), ("HOJAS", "h")]
        lineas += [(f"{hoja}: {texto}", "") for hoja, texto in self.notas]
        for i, (txt, tipo) in enumerate(lineas, start=1):
            c = ws.cell(i, 1, txt)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if tipo == "t":
                c.font = Font(name=FONT, bold=True, size=14, color=AZUL_ENCABEZADO)
            elif tipo == "h":
                c.font = Font(name=FONT, bold=True, size=11, color=AZUL_ENCABEZADO)
            else:
                c.font = Font(name=FONT, size=10)

    # STAGING DE CONTRATOS ----------------------------------------------------
    def h_stg_contratos(self):
        ws = self.wb.create_sheet(STC.nombre)
        self.encabezado(ws, STC)
        ex = "^(ZENI|CANCELADO)$"
        txt = lambda x: f'IF(ISNUMBER({x}),IF({x}=INT({x}),TEXT({x},"0"),TO_TEXT({x})),TRIM(TO_TEXT({x})))'
        ffin = (f'SUMIFS({CON.r("COMPROMETIDAS")},{CON.r("CLAVE")},x_k,{CON.r("PRECIO_FIJADO")},">0")')
        pfin = (f'IFERROR(SUMPRODUCT(({CON.r("CLAVE")}=x_k)*ISNUMBER({CON.r("PRECIO_FIJADO")})*'
                f'IFERROR({CON.r("COMPROMETIDAS")}*{CON.r("PRECIO_FIJADO")},0))/{ffin},"")')
        dfin = (f'IFERROR("CONTRATOS 2026 MACONDO filas "&TEXTJOIN(", ",TRUE,FILTER({CON.r("HOJA")}&" "&{CON.r("FILA")},'
                f'{CON.r("CLAVE")}=x_k,ISNUMBER({CON.r("PRECIO_FIJADO")}))),"")')
        f = (
            '=LET(v_d,IMPORTRANGE(P_ID_CEREALES,"CONTRATOS!A2:U"),v_n,SEQUENCE(ROWS(v_d))+1,'
            'v_f,FILTER(HSTACK(v_n,v_d),INDEX(v_d,,1)<>""),v_r,ROWS(v_f),'
            f'v_cor,MAP(INDEX(v_f,,3),LAMBDA(x_v,{txt("x_v")})),'
            f'v_cmp,MAP(INDEX(v_f,,4),LAMBDA(x_v,{txt("x_v")})),'
            f'v_nro,MAP(v_cmp,v_cor,LAMBDA(x_c,x_k,IF(x_c<>"",x_c,IF(OR(x_k="",REGEXMATCH(UPPER(x_k),"{ex}")),"",x_k)))),'
            f'v_corr,MAP(v_cmp,v_cor,LAMBDA(x_c,x_k,IF(AND(x_c="",x_k<>"",NOT(REGEXMATCH(UPPER(x_k),"{ex}"))),"",x_k))),'
            'v_tipo,MAP(INDEX(v_f,,5),LAMBDA(x_v,IF(REGEXMATCH(UPPER(TO_TEXT(x_v)),"CANJE"),"CANJE","VENTA"))),'
            'v_cond,MAP(INDEX(v_f,,12),LAMBDA(x_v,LOWER(TRIM(TO_TEXT(x_v))))),'
            'v_mes,MAP(INDEX(v_f,,11),LAMBDA(x_v,IF(ISNUMBER(x_v),EOMONTH(x_v,-1)+1,""))),'
            f'v_k,MAP(v_nro,LAMBDA(x_n,{KEY("x_n")})),'
            f'v_tf,MAP(v_k,LAMBDA(x_k,IF(x_k="",0,{ffin}))),'
            f'v_pf,MAP(v_k,v_tf,LAMBDA(x_k,x_t,IF(x_t=0,"",{pfin}))),'
            f'v_df,MAP(v_k,v_tf,LAMBDA(x_k,x_t,IF(x_t=0,"",{dfin}))),'
            f'v_base,MAP(v_k,INDEX(v_f,,2),INDEX(v_f,,7),INDEX(v_f,,6),LAMBDA(x_k,x_c,x_g,x_ca,x_k&"|"&{NORM("x_c")}&"|"&{NORM("x_g")}&"|"&x_ca)),'
            'v_cc,MAP(SEQUENCE(v_r),LAMBDA(x_i,INDEX(v_base,x_i)&"|"&COUNTIF(ARRAY_CONSTRAIN(v_base,x_i,1),INDEX(v_base,x_i)))),'
            'v_obs,MAP(v_cmp,v_cor,v_nro,INDEX(v_f,,5),v_cond,INDEX(v_f,,13),INDEX(v_f,,8),INDEX(v_f,,9),v_tf,v_k,'
            'LAMBDA(x_c,x_k,x_n,x_t,x_co,x_p,x_tn,x_tf,x_fin,x_key,TEXTJOIN("; ",TRUE,'
            'IF(AND(x_c="",x_n<>""),"Nro tomado de la columna CORREDOR",""),IF(x_n="","Sin numero de contrato",""),'
            'IF(UPPER(x_k)="CANCELADO","Marcado cancelado en la fuente: requiere anulacion autorizada",""),'
            'IF(TO_TEXT(x_t)="","Tipo vacio en la fuente: se asume VENTA (confirmar)",""),'
            'IF(AND(x_n<>"",NOT(REGEXMATCH(x_n,"\\d"))),"Referencia descriptiva, sin Nro formal: posible venta spot (confirmar)",""),'
            'IF(x_co="","Condicion vacia en la fuente",""),'
            'IF(AND(x_co="a fijar",N(x_p)>0),"Condicion a fijar con precio cargado: confirmar fijacion antes de activar",""),'
            'IF(AND(x_co="fijado",N(x_p)=0,x_fin=0),"Condicion Fijado sin precio en ninguna fuente: queda PENDIENTE_FIJACION",""),'
            'IF(AND(x_co="fijado",N(x_p)=0,x_fin>0,N(x_tf)>0,ABS(x_fin-N(x_tf))>0.01),"Fijacion discrepante: CEREALES "&x_tf&" tn vs PLANILLA "&x_fin&" tn",""),'
            'IF(AND(x_co="fijado",N(x_p)>0,N(x_tf)>N(x_tn)),"Cantidad fijada mayor a la comprometida",""),'
            f'IF(AND(x_key<>"",COUNTIF(v_k,x_key)>1),"Nro repetido en "&COUNTIF(v_k,x_key)&" filas de la fuente","")))),'
            'HSTACK(MAP(SEQUENCE(v_r),LAMBDA(x_i,"CTR-"&TEXT(x_i,"0000"))),v_nro,INDEX(v_f,,2),v_corr,v_tipo,INDEX(v_f,,6),INDEX(v_f,,7),'
            'INDEX(v_f,,8),MAP(v_k,LAMBDA(x_v,"USD")),INDEX(v_f,,13),v_cond,INDEX(v_f,,9),v_pf,MAP(v_tf,LAMBDA(x_v,IF(x_v=0,"",x_v))),v_df,'
            'v_mes,INDEX(v_f,,19),INDEX(v_f,,20),INDEX(v_f,,18),MAP(INDEX(v_f,,1),LAMBDA(x_v,"CEREALES MACONDO!CONTRATOS fila "&x_v)),'
            'v_obs,MAP(v_k,LAMBDA(x_v,"")),MAP(v_k,LAMBDA(x_v,"")),MAP(v_k,LAMBDA(x_v,TEXT(P_FECHA_CORTE,"yyyy-mm-dd"))),'
            'MAP(v_k,LAMBDA(x_v,"CARGA_INICIAL")),v_cc,v_k))'
        )
        c = ws.cell(2, 1, f)
        c.font = Font(name=FONT, size=10, color=COLOR_ENLACE_EXTERNO)
        self.formato_cols(ws, STC, ["MES_ENTREGA_ORIGINAL", "ENTREGA_DESDE", "ENTREGA_HASTA"], "yyyy-mm-dd")
        self.anchos(ws, STC, 13, {"OBSERVACIONES_CARGA": 50, "CLAVE_CARGA": 40, "DOCUMENTO_ORIGEN": 30})
        self.reservar_filas(ws, STC.filas)
        self.nota(STC.nombre, "Vista normalizada de CEREALES MACONDO!CONTRATOS (IMPORTRANGE, solo lectura), con las mismas columnas "
                  "A:Z que CONTRATOS_MAESTRO. Reglas: Nro = comprobante o, si falta, columna CORREDOR (salvo ZENI/cancelado); tipo VENTA/CANJE; "
                  "precio y TN fijadas de Finanzas cuando CEREALES dice Fijado sin precio. Es la fuente de la carga inicial y de las altas nuevas.")
        self.fuente(f"{STC.nombre}!A1:AA", "CEREALES MACONDO + CONTRATOS 2026 MACONDO", "CONTRATOS (A:U) y PLANILLA/CONTRATOS 2627",
                    "IMPORTRANGE en vivo", 'IMPORTRANGE(P_ID_CEREALES,"CONTRATOS!A2:U")', "", "Cada recalculo", "",
                    "Normalizacion de Nro, tipo, condicion y mes; observaciones de calidad", "Base de la carga del maestro")

    # CONTRATOS ------------------------------------------------------------
    def h_contratos(self):
        ws = self.wb.create_sheet(CM.nombre)
        self.encabezado(ws, CM, CM_INPUTS)
        rango_stc = ",".join(STC.r(c) for c in CM_INPUTS)
        c = ws.cell(2, 1, f'=IFERROR(FILTER(HSTACK({rango_stc}),{STC.r("ID_CONTRATO_INTERNO")}<>""),"")')
        c.font = Font(name=FONT, size=10, color="008000")
        T = CM
        idc = "x_id"
        self.formula(ws, T, "CLAVE_NRO", MAP(T, [("NRO_CONTRATO_COMERCIAL", "x_n")], KEY("x_n")))
        self.formula(ws, T, "CONTRAPARTE_ID", MAP(T, [("CONTRAPARTE_ORIGEN", "x_c")],
                     f'XLOOKUP({NORM("x_c")},{AL.r("CLAVE_NORM")},{AL.r("CONTRAPARTE_ID")},"")'))
        self.formula(ws, T, "CUIT_CONTRAPARTE", MAP(T, [("CONTRAPARTE_ID", "x_c")],
                     f'IF(x_c="","",XLOOKUP(x_c,{MC.r("CONTRAPARTE_ID")},{MC.r("CUIT")},""))'))
        self.formula(ws, T, "ESTADO_ALIAS", MAP(T, [("CONTRAPARTE_ORIGEN", "x_c")],
                     f'XLOOKUP({NORM("x_c")},{AL.r("CLAVE_NORM")},{AL.r("ESTADO")},"SIN ALIAS")'))
        self.formula(ws, T, "COD_GRANO", MAP(T, [("GRANO_ORIGEN", "x_g")],
                     f'XLOOKUP({NORM("x_g")},{GR.r("CLAVE_NORM")},{GR.r("COD_GRANO")},"")'))
        self.formula(ws, T, "CAMPAÑA_COD", MAP(T, [("CAMPAÑA", "x_c")], 'REGEXREPLACE(TO_TEXT(x_c),"[^0-9]","")'))
        self.formula(ws, T, "TN_FIJADA_INICIAL", MAP(T, [("CONDICION_ORIGEN", "x_co"), ("PRECIO_ORIGEN", "x_p"), ("TN_FIJADA_ORIGEN", "x_f"),
                                                       ("TN_COMPROMETIDAS_ORIGINALES", "x_t"), ("PRECIO_FINANZAS", "x_pf"), ("TN_FIJADA_FINANZAS", "x_tf")],
                     'IF(OR(x_co<>"fijado",N(x_t)<=0),0,IF(N(x_p)>0,MIN(IF(N(x_f)>0,x_f,x_t),x_t),IF(N(x_pf)>0,MIN(N(x_tf),x_t),0)))'))
        self.formula(ws, T, "PRECIO_INICIAL", MAP(T, [("TN_FIJADA_INICIAL", "x_i"), ("PRECIO_ORIGEN", "x_p"), ("PRECIO_FINANZAS", "x_pf")],
                     'IF(x_i=0,"",IF(N(x_p)>0,x_p,x_pf))'))
        self.formula(ws, T, "TN_FIJADAS", MAP(T, [("ID_CONTRATO_INTERNO", idc), ("TN_FIJADA_INICIAL", "x_i")],
                     f'x_i+SUMIFS({EV.r("TN")},{EV.r("ID_CONTRATO")},{idc},{EV.r("TIPO_EVENTO")},"FIJACION_PRECIO",{EV.r("ESTADO")},"APROBADO")'))
        self.formula(ws, T, "PRECIO_FIJADO_PONDERADO", MAP(T, [("ID_CONTRATO_INTERNO", idc), ("TN_FIJADAS", "x_f"), ("TN_FIJADA_INICIAL", "x_i"), ("PRECIO_INICIAL", "x_pi")],
                     f'IF(x_f=0,"",(x_i*N(x_pi)+SUMPRODUCT(({EV.r("ID_CONTRATO")}={idc})*({EV.r("TIPO_EVENTO")}="FIJACION_PRECIO")*'
                     f'({EV.r("ESTADO")}="APROBADO")*IFERROR({EV.r("TN")}*{EV.r("PRECIO")},0)))/x_f)'))
        self.formula(ws, T, "ANULADO", MAP(T, [("ID_CONTRATO_INTERNO", idc)],
                     f'COUNTIFS({EV.r("ID_CONTRATO")},{idc},{EV.r("TIPO_EVENTO")},"ANULACION",{EV.r("ESTADO")},"APROBADO")>0'))
        self.formula(ws, T, "ESTADO_CONTRACTUAL", MAP(T, [("ANULADO", "x_a"), ("TN_FIJADAS", "x_f")],
                     'IF(x_a,"ANULADO",IF(x_f>0,"ACTIVO","PENDIENTE_FIJACION"))'))
        self.formula(ws, T, "MES_BASE_PROYECCION", MAP(T, [("ID_CONTRATO_INTERNO", idc), ("MES_ENTREGA_ORIGINAL", "x_m")],
                     f'LET(x_k,COUNTIFS({EV.r("ID_CONTRATO")},{idc},{EV.r("TIPO_EVENTO")},"REPROGRAMACION_MES",{EV.r("ESTADO")},"APROBADO"),'
                     f'IF(x_k=0,x_m,INDEX(FILTER({EV.r("MES_NUEVO")},{EV.r("ID_CONTRATO")}={idc},{EV.r("TIPO_EVENTO")}="REPROGRAMACION_MES",{EV.r("ESTADO")}="APROBADO"),x_k)))'))
        self.formula(ws, T, "TN_OBLIGACION_ACTIVA", MAP(T, [("ESTADO_CONTRACTUAL", "x_e"), ("TN_FIJADAS", "x_f"), ("TN_COMPROMETIDAS_ORIGINALES", "x_t")],
                     'IF(x_e="ACTIVO",MIN(x_f,N(x_t)),0)'))
        self.formula(ws, T, "TN_PENDIENTE_FIJACION", MAP(T, [("ESTADO_CONTRACTUAL", "x_e"), ("TN_FIJADAS", "x_f"), ("TN_COMPROMETIDAS_ORIGINALES", "x_t")],
                     'IF(x_e="ANULADO",0,MAX(0,N(x_t)-x_f))'))
        self.formula(ws, T, "TN_ENTREGADAS_VALIDAS", MAP(T, [("ID_CONTRATO_INTERNO", idc)],
                     f'SUMIFS({ENT.r("TN_VALIDAS")},{ENT.r("ID_CONTRATO_ASIGNADO")},{idc})'))
        self.formula(ws, T, "TN_ENTREGADAS_NO_CONTABILIZADAS", MAP(T, [("ID_CONTRATO_INTERNO", idc)],
                     f'SUMIFS({ENT.r("TN_NO_CONTABILIZADAS")},{ENT.r("ID_CONTRATO_REF")},{idc})'))
        self.formula(ws, T, "TN_LIQUIDADAS_VALIDADAS", MAP(T, [("ID_CONTRATO_INTERNO", idc)],
                     f'SUMIFS({IMP.r("TN_IMPUTADAS")},{IMP.r("ID_DESTINO")},{idc},{IMP.r("ESTADO")},"VALIDADA*")'))
        self.formula(ws, T, "TN_LIQUIDADAS_PROPUESTAS", MAP(T, [("ID_CONTRATO_INTERNO", idc)],
                     f'SUMIFS({IMP.r("TN_IMPUTADAS")},{IMP.r("ID_DESTINO")},{idc},{IMP.r("ESTADO")},"PROPUESTA")'))
        self.formula(ws, T, "TN_PENDIENTE_ENTREGA", MAP(T, [("TN_OBLIGACION_ACTIVA", "x_o"), ("TN_ENTREGADAS_VALIDAS", "x_e")], "MAX(0,x_o-x_e)"))
        self.formula(ws, T, "TN_EXCEDENTE", MAP(T, [("TN_ENTREGADAS_VALIDAS", "x_e"), ("TN_COMPROMETIDAS_ORIGINALES", "x_t")],
                     "MAX(0,x_e-N(x_t)-P_TOL_EXCESO_TN)"))
        self.formula(ws, T, "TN_PENDIENTE_LIQUIDACION", MAP(T, [("TN_ENTREGADAS_VALIDAS", "x_e"), ("TN_LIQUIDADAS_VALIDADAS", "x_l")], "MAX(0,x_e-x_l)"))
        self.formula(ws, T, "VALOR_PENDIENTE_USD", MAP(T, [("TN_PENDIENTE_ENTREGA", "x_p"), ("PRECIO_FIJADO_PONDERADO", "x_pr")], "x_p*N(x_pr)"))
        self.formula(ws, T, "INGRESO_COMERCIAL_PENDIENTE_USD", MAP(T, [("TIPO", "x_t"), ("VALOR_PENDIENTE_USD", "x_v")], 'IF(x_t="VENTA",x_v,0)'))
        self.formula(ws, T, "VALOR_CANJE_PENDIENTE_NO_CAJA_USD", MAP(T, [("TIPO", "x_t"), ("VALOR_PENDIENTE_USD", "x_v")], 'IF(x_t="CANJE",x_v,0)'))
        self.formula(ws, T, "VIGENTE_EN_FUENTE", MAP(T, [("CLAVE_CARGA", "x_k")], f'COUNTIF({STC.r("CLAVE_CARGA")},x_k)>0'))
        self.formula(ws, T, "ALERTAS", MAP(T, [
            ("NRO_CONTRATO_COMERCIAL", "x_n"), ("CUIT_CONTRAPARTE", "x_cu"), ("ESTADO_ALIAS", "x_al"),
            ("COD_GRANO", "x_g"), ("TN_EXCEDENTE", "x_ex"), ("ESTADO_CONTRACTUAL", "x_e"),
            ("TN_ENTREGADAS_VALIDAS", "x_en"), ("CLAVE_NRO", "x_k"), ("TN_LIQUIDADAS_VALIDADAS", "x_l"),
            ("TN_LIQUIDADAS_PROPUESTAS", "x_lp"), ("TN_ENTREGADAS_NO_CONTABILIZADAS", "x_nc"), ("VIGENTE_EN_FUENTE", "x_vi"),
            ("OBSERVACIONES_CARGA", "x_ob")],
            'TEXTJOIN("; ",TRUE,IF(x_n="","SIN NRO",""),IF(x_cu="","SIN CUIT",""),IF(x_al<>"APROBADO","ALIAS "&x_al,""),'
            'IF(x_g="","GRANO SIN CODIGO",""),IF(x_ex>0,"EXCEDENTE "&TEXT(x_ex,"0.00")&" TN",""),'
            'IF(AND(x_e="PENDIENTE_FIJACION",x_en>0),"ENTREGAS SIN FIJACION",""),'
            f'IF(AND(x_k<>"",COUNTIF({CM.r("CLAVE_NRO")},x_k)>1),"NRO REPETIDO EN MAESTRO",""),'
            'IF(x_l+x_lp>x_en+0.5,"LIQUIDADO MAYOR A ENTREGADO",""),'
            'IF(x_nc>0,"ENTREGAS SIN PESO VERIFICADO",""),IF(NOT(x_vi),"YA NO COINCIDE CON CEREALES",""),'
            'IF(REGEXMATCH(x_ob,"discrepante|cancelado|a fijar con precio"),"REVISAR OBSERVACION DE CARGA",""))'))
        self.formato_cols(ws, T, ["MES_ENTREGA_ORIGINAL", "ENTREGA_DESDE", "ENTREGA_HASTA", "MES_BASE_PROYECCION"], "yyyy-mm-dd")
        self.formato_cols(ws, T, ["TN_COMPROMETIDAS_ORIGINALES", "TN_FIJADA_ORIGEN", "TN_FIJADA_FINANZAS", "TN_FIJADA_INICIAL", "TN_FIJADAS",
                                  "TN_OBLIGACION_ACTIVA", "TN_PENDIENTE_FIJACION", "TN_ENTREGADAS_VALIDAS", "TN_ENTREGADAS_NO_CONTABILIZADAS",
                                  "TN_LIQUIDADAS_VALIDADAS", "TN_LIQUIDADAS_PROPUESTAS", "TN_PENDIENTE_ENTREGA",
                                  "TN_EXCEDENTE", "TN_PENDIENTE_LIQUIDACION", "PRECIO_ORIGEN", "PRECIO_FINANZAS", "PRECIO_INICIAL",
                                  "PRECIO_FIJADO_PONDERADO"], "#,##0.00")
        self.formato_cols(ws, T, ["VALOR_PENDIENTE_USD", "INGRESO_COMERCIAL_PENDIENTE_USD", "VALOR_CANJE_PENDIENTE_NO_CAJA_USD"], "#,##0")
        self.anchos(ws, T, 13, {"ID_CONTRATO_INTERNO": 12, "NRO_CONTRATO_COMERCIAL": 22, "CONTRAPARTE_ORIGEN": 26,
                                "DOCUMENTO_ORIGEN": 30, "OBSERVACIONES_CARGA": 45, "ALERTAS": 45, "CLAVE_CARGA": 30, "DOC_FINANZAS": 30})
        self.reservar_filas(ws, CM.filas)
        self.nota(CM.nombre, "Maestro de contratos. Columnas A:Z = datos del contrato; el resto, calculadas. En el prototipo A2 contiene una "
                  "formula que copia STG_CONTRATOS: para congelar el maestro (contratos inmutables) usar el menu Macondo > Congelar maestro, "
                  "o copiar A2:Z y pegar solo valores. Despues, los cambios de precio, anulaciones y meses se registran en EVENTOS_CONTRATO "
                  "y las altas nuevas con Macondo > Incorporar contratos nuevos.")

    # EVENTOS -------------------------------------------------------------
    def h_eventos(self):
        ws = self.wb.create_sheet(EV.nombre)
        self.encabezado(ws, EV, EV_INPUTS)
        T = EV
        self.formula(ws, T, "NRO_CONTRATO", MAP(T, [("ID_CONTRATO", "x_i")],
                     f'XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("NRO_CONTRATO_COMERCIAL")},"")'))
        self.formula(ws, T, "CONTROL", MAP(T, [("ID_CONTRATO", "x_i"), ("TIPO_EVENTO", "x_t"), ("TN", "x_tn"), ("PRECIO", "x_p"),
                                             ("MES_NUEVO", "x_m"), ("ESTADO", "x_e"), ("AUTORIZADO_POR", "x_a")],
                     f'TEXTJOIN("; ",TRUE,IF(COUNTIF({CM.r("ID_CONTRATO_INTERNO")},x_i)=0,"CONTRATO INEXISTENTE",""),'
                     'IF(AND(x_t="FIJACION_PRECIO",OR(N(x_tn)<=0,N(x_p)<=0)),"FIJACION SIN TN O PRECIO",""),'
                     'IF(AND(x_t="REPROGRAMACION_MES",x_m=""),"FALTA MES_NUEVO",""),'
                     'IF(AND(x_e="APROBADO",x_a=""),"APROBADO SIN AUTORIZANTE",""))'))
        self.lista(ws, "C2:C2000", ["FIJACION_PRECIO", "ANULACION", "REPROGRAMACION_MES"])
        self.lista(ws, "I2:I2000", ["APROBADO", "PENDIENTE_APROBACION", "RECHAZADO"])
        self.formato_cols(ws, T, ["FECHA_EFECTO", "MES_NUEVO"], "yyyy-mm-dd", 300)
        self.anchos(ws, T, 14, {"AUTORIZADO_POR": 32, "DOCUMENTO": 36, "MOTIVO": 45, "CONTROL": 30})
        self.nota(ws, "Toda fijacion, anulacion o reprogramacion requiere ESTADO=APROBADO, AUTORIZADO_POR y DOCUMENTO. "
                            "Los eventos de carga inicial reflejan registros existentes en CEREALES / CONTRATOS 2026.")

    # OPERACIONES PUNTUALES ------------------------------------------------
    def h_operaciones(self):
        ws = self.wb.create_sheet(OP.nombre)
        self.encabezado(ws, OP, OP_INPUTS)
        T = OP
        idc = "x_id"
        self.formula(ws, T, "CUIT", MAP(T, [("CONTRAPARTE", "x_c")],
                     f'IFERROR(XLOOKUP(XLOOKUP({NORM("x_c")},{AL.r("CLAVE_NORM")},{AL.r("CONTRAPARTE_ID")},""),{MC.r("CONTRAPARTE_ID")},{MC.r("CUIT")},""),"")'))
        self.formula(ws, T, "COD_GRANO", MAP(T, [("GRANO", "x_g")],
                     f'XLOOKUP({NORM("x_g")},{GR.r("CLAVE_NORM")},{GR.r("COD_GRANO")},"")'))
        self.formula(ws, T, "CLAVE_REF_LOGISTICA", MAP(T, [("REFERENCIA_LOGISTICA", "x_r")], KEY("x_r")))
        self.formula(ws, T, "TN_ENTREGADAS", MAP(T, [("ID_OPERACION", idc)],
                     f'SUMIFS({ENT.r("TN_VALIDAS")},{ENT.r("ID_OPERACION_SPOT")},{idc})'))
        self.formula(ws, T, "TN_LIQUIDADAS", MAP(T, [("ID_OPERACION", idc)],
                     f'SUMIFS({IMP.r("TN_IMPUTADAS")},{IMP.r("ID_DESTINO")},{idc},{IMP.r("ESTADO")},"VALIDADA*")'))
        self.formula(ws, T, "TN_PENDIENTE", MAP(T, [("ESTADO", "x_e"), ("TN_OPERACION", "x_t"), ("TN_ENTREGADAS", "x_en")],
                     'IF(x_e="AUTORIZADA",MAX(0,N(x_t)-x_en),0)'))
        self.formula(ws, T, "INGRESO_PREVISTO_USD", MAP(T, [("TN_PENDIENTE", "x_p"), ("PRECIO", "x_pr")], "x_p*N(x_pr)"))
        self.formula(ws, T, "ALERTAS", MAP(T, [("AUTORIZACION_DIRECCION", "x_a"), ("ESTADO", "x_e"), ("CUIT", "x_c"),
                                             ("COD_GRANO", "x_g"), ("CLAVE_REF_LOGISTICA", "x_k")],
                     f'TEXTJOIN("; ",TRUE,IF(AND(x_e="AUTORIZADA",x_a=""),"AUTORIZADA SIN DOCUMENTO DE DIRECCION",""),'
                     'IF(x_c="","SIN CUIT",""),IF(x_g="","GRANO SIN CODIGO",""),'
                     f'IF(AND(x_k<>"",COUNTIF({CM.r("CLAVE_NRO")},x_k)>0),"REFERENCIA IGUAL A UN CONTRATO DEL MAESTRO: posible doble computo",""))'))
        self.lista(ws, "N2:N500", ["PENDIENTE_AUTORIZACION", "AUTORIZADA", "ANULADA", "CUMPLIDA"])
        self.lista(ws, "K2:K500", ["VENTA_SPOT"])
        self.formato_cols(ws, T, ["FECHA_ORDEN", "MES_ENTREGA_PREVISTA", "FECHA_CARGA"], "yyyy-mm-dd", 200)
        self.anchos(ws, T, 15, {"AUTORIZACION_DIRECCION": 28, "REFERENCIA_DOCUMENTAL": 28, "ALERTAS": 45})
        self.nota(ws, "Venta puntual ordenada por Direccion, sin contrato a futuro. ID sugerido: SPOT-0001. "
                            "REFERENCIA_LOGISTICA = texto con que Campo/Logistica la carga en la columna CONTRATO de PRINCIPAL. "
                            "Las LPG se vinculan desde DECISIONES_LPG con TIPO_DESTINO=SPOT.")

    # LPG -----------------------------------------------------------------
    def h_lpg(self):
        ws = self.wb.create_sheet(LPG.nombre)
        self.encabezado(ws, LPG, LPG.columnas[:16])
        t = TXT
        spill = (
            '=LET(v_d,IMPORTRANGE(P_ID_CPE,"LPG!A2:W"),v_f,FILTER(v_d,INDEX(v_d,,1)<>""),v_j,INDEX(v_f,,11),'
            f'v_coe,MAP(INDEX(v_f,,1),LAMBDA(x_v,{t("x_v")})),'
            'v_fec,INDEX(v_f,,2),'
            'v_mes,MAP(v_fec,LAMBDA(x_v,IF(ISNUMBER(x_v),EOMONTH(x_v,-1)+1,""))),'
            f'v_caj,MAP(INDEX(v_f,,23),LAMBDA(x_v,{t("x_v")})),'
            f'v_cuit,MAP(v_j,INDEX(v_f,,6),LAMBDA(x_j,x_r,IFERROR(REGEXEXTRACT(x_j,"""cuitComprador"": (\\d+)"),{t("x_r")}))),'
            f'v_cod,MAP(v_j,INDEX(v_f,,7),LAMBDA(x_j,x_g,IFERROR(REGEXEXTRACT(x_j,"""codGrano"": (\\d+)"),{t("x_g")}))),'
            'v_camp,MAP(v_j,LAMBDA(x_j,IFERROR(REGEXEXTRACT(x_j,"""campaniaPPal"": (\\d+)"),""))),'
            'v_kg,MAP(INDEX(v_f,,8),LAMBDA(x_v,N(x_v))),'
            'v_tn,MAP(v_kg,LAMBDA(x_v,x_v/1000)),'
            f'v_nro,MAP(v_j,INDEX(v_f,,22),LAMBDA(x_j,x_v,IF({t("x_v")}<>"",{t("x_v")},IFERROR(REGEXEXTRACT(x_j,"""numeroContrato"": (\\d+)"),"")))),'
            'v_canje,MAP(v_j,LAMBDA(x_j,IFERROR(REGEXEXTRACT(x_j,"""esCanje"": ""(\\w)"""),""))),'
            'HSTACK(v_coe,v_fec,v_mes,INDEX(v_f,,4),INDEX(v_f,,19),v_caj,v_cuit,v_cod,v_camp,v_kg,v_tn,v_nro,v_canje,'
            'INDEX(v_f,,9),INDEX(v_f,,15),INDEX(v_f,,10)))'
        )
        c = ws.cell(2, 1, spill)
        c.font = Font(name=FONT, size=10, color=COLOR_ENLACE_EXTERNO)
        self.nota(ws, "Fuente: cpe_lpg_lsg_macondo_auto!LPG via IMPORTRANGE (solo lectura). Una fila por COE. "
                            "CUIT comprador, grano, campaña, numero de contrato ARCA y esCanje salen de RAW_JSON; "
                            "si faltan, de las columnas visibles.")
        T = LPG
        cm = CM
        refs = lambda clave: (
            f'IF({clave}="",0,IF(COUNTIF({cm.r("CLAVE_NRO")},{clave})>0,COUNTIF({cm.r("CLAVE_NRO")},{clave}),'
            f'COUNTIFS({EQ.r("CLAVE")},{clave},{EQ.r("ESTADO")},"APROBADA")))'
        )
        ids = lambda clave, n: (
            f'IF({n}<>1,"",IF(COUNTIF({cm.r("CLAVE_NRO")},{clave})>0,XLOOKUP({clave},{cm.r("CLAVE_NRO")},{cm.r("ID_CONTRATO_INTERNO")}),'
            f'XLOOKUP({clave}&"|APROBADA",{EQ.r("CLAVE_ESTADO")},{EQ.r("ID_CONTRATO")},"")))'
        )
        self.formula(ws, T, "REF_LIQ2024", MAP(T, [("COE", "x_c")], f'XLOOKUP(x_c,{LQ.r("COE")},{LQ.r("NRO_CONTRATO")},"")'))
        self.formula(ws, T, "CLAVE_LIQ2024", MAP(T, [("REF_LIQ2024", "x_r")], KEY("x_r")))
        self.formula(ws, T, "N_REF_LIQ2024", MAP(T, [("CLAVE_LIQ2024", "x_k")], refs("x_k")))
        self.formula(ws, T, "ID_REF_LIQ2024", MAP(T, [("CLAVE_LIQ2024", "x_k"), ("N_REF_LIQ2024", "x_n")], ids("x_k", "x_n")))
        self.formula(ws, T, "CLAVE_ARCA", MAP(T, [("NRO_CONTRATO_ARCA", "x_r")], KEY("x_r")))
        self.formula(ws, T, "N_REF_ARCA", MAP(T, [("CLAVE_ARCA", "x_k")], refs("x_k")))
        self.formula(ws, T, "ID_REF_ARCA", MAP(T, [("CLAVE_ARCA", "x_k"), ("N_REF_ARCA", "x_n")], ids("x_k", "x_n")))
        self.formula(ws, T, "N_PROPUESTAS_ARCA", MAP(T, [("CLAVE_ARCA", "x_k"), ("N_REF_ARCA", "x_n")],
                     f'IF(OR(x_k="",x_n>0),0,COUNTIFS({EQ.r("CLAVE")},x_k,{EQ.r("ESTADO")},"PROPUESTA")+'
                     f'COUNTIFS({SUG.r("CLAVE_ARCA")},x_k,{SUG.r("ESTADO_EN_TABLA")},""))'))
        self.formula(ws, T, "ID_PROPUESTA_ARCA", MAP(T, [("CLAVE_ARCA", "x_k"), ("N_PROPUESTAS_ARCA", "x_n")],
                     f'IF(x_n<>1,"",XLOOKUP(x_k&"|PROPUESTA",{EQ.r("CLAVE_ESTADO")},{EQ.r("ID_CONTRATO")},'
                     f'IFERROR(INDEX(FILTER({SUG.r("ID_CONTRATO")},{SUG.r("CLAVE_ARCA")}=x_k,{SUG.r("ESTADO_EN_TABLA")}=""),1),"")))'))
        self.formula(ws, T, "ID_DECISION_MANUAL", MAP(T, [("COE", "x_c")],
                     f'XLOOKUP(x_c&"|VALIDADA_MANUAL",{DEC.r("COE_ESTADO")},{DEC.r("ID_DESTINO")},"")'))
        crit = (f'{cm.r("CUIT_CONTRAPARTE")},x_cu,{cm.r("COD_GRANO")},x_g,{cm.r("CAMPAÑA_COD")},x_ca,'
                f'{cm.r("ESTADO_CONTRACTUAL")},"<>ANULADO"')
        self.formula(ws, T, "N_CANDIDATOS", MAP(T, [("CUIT_COMPRADOR", "x_cu"), ("COD_GRANO", "x_g"), ("CAMPAÑA", "x_ca")],
                     f'IF(OR(x_cu="",x_g="",x_ca=""),0,COUNTIFS({crit}))'))
        filtro = (f'FILTER({cm.r("ID_CONTRATO_INTERNO")},{cm.r("CUIT_CONTRAPARTE")}=x_cu,{cm.r("COD_GRANO")}=x_g,'
                  f'{cm.r("CAMPAÑA_COD")}=x_ca,{cm.r("ESTADO_CONTRACTUAL")}<>"ANULADO")')
        self.formula(ws, T, "ID_CANDIDATO_UNICO", MAP(T, [("CUIT_COMPRADOR", "x_cu"), ("COD_GRANO", "x_g"), ("CAMPAÑA", "x_ca"), ("N_CANDIDATOS", "x_n")],
                     f'IF(x_n<>1,"",INDEX({filtro},1))'))
        self.formula(ws, T, "CANDIDATOS", MAP(T, [("CUIT_COMPRADOR", "x_cu"), ("COD_GRANO", "x_g"), ("CAMPAÑA", "x_ca"), ("N_CANDIDATOS", "x_n")],
                     f'IF(x_n<2,"",TEXTJOIN(", ",TRUE,{filtro}))'))
        self.formula(ws, T, "METODO", MAP(T, [("TIPO_LIQUIDACION", "x_t"), ("ID_DECISION_MANUAL", "x_m"), ("N_REF_LIQ2024", "x_nl"),
                                            ("N_REF_ARCA", "x_na"), ("N_PROPUESTAS_ARCA", "x_np"), ("ID_REF_LIQ2024", "x_il"),
                                            ("ID_REF_ARCA", "x_ia"), ("ID_PROPUESTA_ARCA", "x_ip"), ("N_CANDIDATOS", "x_nc")],
                     'IFS(x_t<>"LPG","AJUSTE",x_m<>"","MANUAL",OR(x_nl>1,x_na>1,x_np>1),"REFERENCIA_AMBIGUA",'
                     'x_il<>"","HISTORICO_LIQ2024",x_ia<>"","NRO_ARCA_O_EQUIVALENCIA",x_ip<>"","EQUIVALENCIA_PROPUESTA",'
                     'x_nc=1,"CANDIDATO_UNICO",x_nc>1,"MULTIPLES_CANDIDATOS",TRUE,"SIN_CANDIDATOS")'))
        self.formula(ws, T, "ID_EVALUADO", MAP(T, [("METODO", "x_me"), ("ID_DECISION_MANUAL", "x_m"), ("ID_REF_LIQ2024", "x_il"),
                                                 ("ID_REF_ARCA", "x_ia"), ("ID_PROPUESTA_ARCA", "x_ip"), ("ID_CANDIDATO_UNICO", "x_iu")],
                     'SWITCH(x_me,"MANUAL",x_m,"HISTORICO_LIQ2024",x_il,"NRO_ARCA_O_EQUIVALENCIA",x_ia,'
                     '"EQUIVALENCIA_PROPUESTA",x_ip,"CANDIDATO_UNICO",x_iu,"")'))
        lk = lambda col: f'XLOOKUP(x_i,{cm.r("ID_CONTRATO_INTERNO")},{cm.r(col)},"")'
        self.formula(ws, T, "CONTROLES", MAP(T, [("ID_EVALUADO", "x_i"), ("METODO", "x_me"), ("ID_REF_LIQ2024", "x_il"),
                                               ("ID_REF_ARCA", "x_ia"), ("CUIT_COMPRADOR", "x_cu"), ("COD_GRANO", "x_g"),
                                               ("CAMPAÑA", "x_ca")],
                     f'IF(OR(x_i="",x_me="MANUAL"),"",TEXTJOIN("; ",TRUE,'
                     'IF(AND(x_il<>"",x_ia<>"",x_il<>x_ia),"REFERENCIAS CONTRADICTORIAS",""),'
                     f'IF({lk("CUIT_CONTRAPARTE")}<>x_cu,"CUIT DISTINTO",""),'
                     f'IF({lk("COD_GRANO")}<>x_g,"GRANO DISTINTO",""),'
                     f'IF(AND(x_ca<>"",{lk("CAMPAÑA_COD")}<>x_ca),"CAMPAÑA DISTINTA",""),'
                     f'IF({lk("ESTADO_CONTRACTUAL")}="ANULADO","CONTRATO ANULADO","")))'))
        self.formula(ws, T, "ALIAS_APROBADO", MAP(T, [("ID_EVALUADO", "x_i")], f'IF(x_i="",FALSE,{lk("ESTADO_ALIAS")}="APROBADO")'))
        self.formula(ws, T, "NIVEL", MAP(T, [("TIPO_LIQUIDACION", "x_t"), ("KG", "x_kg"), ("METODO", "x_me"), ("ID_EVALUADO", "x_i"),
                                           ("CONTROLES", "x_co"), ("ALIAS_APROBADO", "x_al")],
                     'IFS(x_t<>"LPG",IF(x_kg>0,"C","AJ"),x_me="MANUAL","A",x_i="","C",x_co<>"","C",'
                     'AND(OR(x_me="NRO_ARCA_O_EQUIVALENCIA",AND(x_me="HISTORICO_LIQ2024",P_LIQ2024_VALIDADO="SI")),x_al),"A",TRUE,"B")'))
        self.formula(ws, T, "ESTADO_IMPUTACION", MAP(T, [("NIVEL", "x_n"), ("TIPO_LIQUIDACION", "x_t"), ("METODO", "x_me")],
                     'IFS(x_n="AJ","AJUSTE_SIN_EFECTO_TN",x_t<>"LPG","AJUSTE_CON_PESO_REVISAR",x_me="MANUAL","VALIDADA_MANUAL",'
                     'x_n="A","VALIDADA_AUTO",x_n="B","PROPUESTA",x_me="SIN_CANDIDATOS","PENDIENTE_IDENTIFICACION",TRUE,"PENDIENTE_REVISION")'))
        self.formula(ws, T, "ID_CONTRATO_IMPUTADO", MAP(T, [("NIVEL", "x_n"), ("ID_EVALUADO", "x_i")], 'IF(OR(x_n="A",x_n="B"),x_i,"")'))
        self.formula(ws, T, "MOTIVO", MAP(T, [("NIVEL", "x_n"), ("TIPO_LIQUIDACION", "x_t"), ("METODO", "x_me"), ("N_CANDIDATOS", "x_nc"),
                                            ("CANDIDATOS", "x_c"), ("CONTROLES", "x_co"), ("ALIAS_APROBADO", "x_al")],
                     'IFS(x_n="AJ","Ajuste sin kilos: afecta importes, no toneladas",x_t<>"LPG","Ajuste con kilos: definir efecto en toneladas (decision 12)",'
                     'x_me="MANUAL","Decision validada por ADMI-INF",x_me="REFERENCIA_AMBIGUA","La referencia apunta a mas de un contrato",'
                     'x_me="MULTIPLES_CANDIDATOS",x_nc&" contratos con mismo CUIT, grano y campaña: "&x_c,'
                     'x_me="SIN_CANDIDATOS","Sin numero de contrato ni candidato en el maestro",x_co<>"",x_co,'
                     'x_n="A","Referencia validada y controles OK",NOT(x_al),"Propuesta: alias de contraparte sin aprobar",'
                     'TRUE,"Propuesta: evidencia no validada")'))
        self.formula(ws, T, "SIGUIENTE_ACCION", MAP(T, [("NIVEL", "x_n"), ("METODO", "x_me"), ("ALIAS_APROBADO", "x_al")],
                     'IFS(OR(x_n="A",x_n="AJ"),"",AND(x_n="B",NOT(x_al)),"Aprobar alias de la contraparte o registrar decision",'
                     'x_n="B","Aprobar equivalencia o registrar decision en DECISIONES_LPG",'
                     'x_me="SIN_CANDIDATOS","Identificar contrato, venta spot o alta faltante",TRUE,"Resolver y registrar decision en DECISIONES_LPG")'))
        self.formula(ws, T, "COE_REPETIDO", MAP(T, [("COE", "x_c")], f'COUNTIF({LPG.r("COE")},x_c)>1'))
        self.formato_cols(ws, T, ["FECHA_EMISION", "FECHA_SYNC"], "yyyy-mm-dd", 1200)
        self.formato_cols(ws, T, ["MES_EMISION"], "yyyy-mm", 1200)
        self.formato_cols(ws, T, ["TN"], "#,##0.000", 1200)
        self.formato_cols(ws, T, ["IMPORTE_TOTAL_ARS"], "#,##0.00", 1200)
        self.anchos(ws, T, 13, {"COE": 15, "DENOMINACION_ARCA": 26, "CANDIDATOS": 30, "MOTIVO": 45, "SIGUIENTE_ACCION": 40, "CONTROLES": 28})
        ws.conditional_formatting.add(f"{T.letra('NIVEL')}2:{T.letra('NIVEL')}{T.filas}",
                                      CellIsRule(operator="equal", formula=['"C"'], fill=PatternFill("solid", fgColor="F4CCCC")))
        ws.conditional_formatting.add(f"{T.letra('NIVEL')}2:{T.letra('NIVEL')}{T.filas}",
                                      CellIsRule(operator="equal", formula=['"B"'], fill=PatternFill("solid", fgColor=AMARILLO)))
        self.reservar_filas(ws, T.filas)
        self.fuente(f"{T.nombre}!A1:P", "cpe_lpg_lsg_macondo_auto", "Hoja LPG (A:W)", "IMPORTRANGE en vivo",
                    'IMPORTRANGE(P_ID_CPE,"LPG!A2:W")', "", "Cada recalculo", "", "Extraccion de campos de RAW_JSON por expresion regular", "")

    # DECISIONES ------------------------------------------------------------
    def h_decisiones(self):
        ws = self.wb.create_sheet(DEC.nombre)
        self.encabezado(ws, DEC, DEC_INPUTS)
        T = DEC
        self.formula(ws, T, "COE_ESTADO", MAP(T, [("COE", "x_c"), ("ESTADO", "x_e")], f'{TXT("x_c")}&"|"&x_e'))
        self.formula(ws, T, "TN_EFECTIVAS", MAP(T, [("COE", "x_c"), ("TN_IMPUTADAS", "x_t")],
                     f'IF(x_t="",XLOOKUP({TXT("x_c")},{LPG.r("COE")},{LPG.r("TN")},0),x_t)'))
        self.formula(ws, T, "FECHA_EMISION", MAP(T, [("COE", "x_c")], f'XLOOKUP({TXT("x_c")},{LPG.r("COE")},{LPG.r("FECHA_EMISION")},"")'))
        self.formula(ws, T, "MES_EMISION", MAP(T, [("COE", "x_c")], f'XLOOKUP({TXT("x_c")},{LPG.r("COE")},{LPG.r("MES_EMISION")},"")'))
        self.formula(ws, T, "DIAS_SYNC_A_DECISION", MAP(T, [("COE", "x_c"), ("FECHA", "x_f")],
                     f'IFERROR(x_f-XLOOKUP({TXT("x_c")},{LPG.r("COE")},{LPG.r("FECHA_SYNC")}),"")'))
        self.formula(ws, T, "CONTROL", MAP(T, [("COE", "x_c"), ("TIPO_DESTINO", "x_t"), ("ID_DESTINO", "x_d"), ("ESTADO", "x_e"),
                                             ("TN_EFECTIVAS", "x_tn")],
                     f'TEXTJOIN("; ",TRUE,IF(COUNTIF({LPG.r("COE")},{TXT("x_c")})=0,"COE INEXISTENTE",""),'
                     f'IF(AND(x_t="CONTRATO",COUNTIF({CM.r("ID_CONTRATO_INTERNO")},x_d)=0),"CONTRATO INEXISTENTE",""),'
                     f'IF(AND(x_t="SPOT",COUNTIF({OP.r("ID_OPERACION")},x_d)=0),"OPERACION SPOT INEXISTENTE",""),'
                     f'IF(AND(x_e="VALIDADA_MANUAL",SUMIFS({DEC.r("TN_EFECTIVAS")},{DEC.r("COE_ESTADO")},{TXT("x_c")}&"|VALIDADA_MANUAL")>'
                     f'XLOOKUP({TXT("x_c")},{LPG.r("COE")},{LPG.r("TN")},0)+0.001),"SUMA DE TN SUPERA LA LPG",""))'))
        self.lista(ws, "C2:C2000", ["CONTRATO", "SPOT"])
        self.lista(ws, "F2:F2000", ["VALIDADA_MANUAL", "RECHAZADA", "REVERTIDA"])
        self.formato_cols(ws, T, ["FECHA", "FECHA_EMISION"], "yyyy-mm-dd", 300)
        self.formato_cols(ws, T, ["MES_EMISION"], "yyyy-mm", 300)
        self.formato_cols(ws, T, ["COE"], "@", 300)
        self.anchos(ws, T, 15, {"MOTIVO": 40, "EVIDENCIA": 40, "CONTROL": 35})
        self.nota(ws, "Una fila por imputacion manual. ID sugerido DEC-0001. TN_IMPUTADAS vacio = toda la LPG; para repartir una LPG "
                            "entre contratos cargar una fila por destino. Para corregir, no borrar: marcar REVERTIDA y cargar una nueva.")

    # IMPUTACIONES ----------------------------------------------------------
    def h_imputaciones(self):
        ws = self.wb.create_sheet(IMP.nombre)
        self.encabezado(ws, IMP)
        L, D = LPG, DEC
        motor = (f'IFERROR(FILTER(HSTACK({L.r("COE")},{L.r("FECHA_EMISION")},{L.r("MES_EMISION")},IF({L.r("COE")}<>"","MOTOR",""),'
                 f'IF({L.r("COE")}<>"","CONTRATO",""),{L.r("ID_CONTRATO_IMPUTADO")},{L.r("TN")},{L.r("METODO")},{L.r("NIVEL")},'
                 f'{L.r("ESTADO_IMPUTACION")},{L.r("MOTIVO")},IF({L.r("COE")}<>"",P_VERSION_REGLAS,"")),'
                 f'{L.r("ID_CONTRATO_IMPUTADO")}<>"",{L.r("METODO")}<>"MANUAL"),"")')
        manual = (f'IFERROR(FILTER(HSTACK({D.r("COE")},{D.r("FECHA_EMISION")},{D.r("MES_EMISION")},"DECISION "&{D.r("ID_DECISION")},'
                  f'{D.r("TIPO_DESTINO")},{D.r("ID_DESTINO")},{D.r("TN_EFECTIVAS")},IF({D.r("COE")}<>"","MANUAL",""),'
                  f'IF({D.r("COE")}<>"","A",""),{D.r("ESTADO")},{D.r("MOTIVO")},{D.r("VERSION_REGLAS")}),'
                  f'{D.r("ESTADO")}="VALIDADA_MANUAL"),"")')
        f = f'=ARRAYFORMULA(LET(v_a,{motor},v_b,{manual},v_v,VSTACK(v_a,v_b),IFERROR(FILTER(v_v,INDEX(v_v,,1)<>""),"")))'
        self.formula(ws, IMP, "COE", f)
        T = IMP
        self.formula(ws, T, "GRANO_DESTINO", MAP(T, [("TIPO_DESTINO", "x_t"), ("ID_DESTINO", "x_i")],
                     f'IF(x_t="SPOT",XLOOKUP(x_i,{OP.r("ID_OPERACION")},{OP.r("GRANO")},""),XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("GRANO_ORIGEN")},""))'))
        self.formula(ws, T, "CAMPAÑA_DESTINO", MAP(T, [("TIPO_DESTINO", "x_t"), ("ID_DESTINO", "x_i")],
                     f'IF(x_t="SPOT",XLOOKUP(x_i,{OP.r("ID_OPERACION")},{OP.r("CAMPAÑA")},""),XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("CAMPAÑA")},""))'))
        self.formula(ws, T, "TIPO_OPERACION", MAP(T, [("TIPO_DESTINO", "x_t"), ("ID_DESTINO", "x_i")],
                     f'IF(x_t="SPOT","VENTA_SPOT",XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("TIPO")},""))'))
        self.formato_cols(ws, T, ["FECHA_EMISION"], "yyyy-mm-dd", 1200)
        self.formato_cols(ws, T, ["MES_EMISION"], "yyyy-mm", 1200)
        self.formato_cols(ws, T, ["TN_IMPUTADAS"], "#,##0.000", 1200)
        self.anchos(ws, T, 14, {"COE": 15, "ORIGEN": 16, "MOTIVO": 45})
        self.nota(ws, "Libro de imputaciones (calculado, no editar). Una fila por COE y destino: motor (niveles A y B) mas decisiones "
                            "manuales validadas. Reprocesar las mismas LPG no agrega filas (idempotente). Los ajustes no imputan toneladas.")
        self.reservar_filas(ws, T.filas)

    # ENTREGAS --------------------------------------------------------------
    def h_entregas(self):
        ws = self.wb.create_sheet(ENT.nombre)
        self.encabezado(ws, ENT, ENT.columnas[:15])
        t = TXT
        # Columnas de PRINCIPAL B:V -> con FUENTE y FILA delante: B=3 C=4 D=5 E=6 F=7 G=8 I=10 M=14 N=15 S=20 T=21 V=23
        spill = (
            '=LET(v_p,IMPORTRANGE(P_ID_CEREALES,"PRINCIPAL!B2:V"),v_l,IMPORTRANGE(P_ID_CEREALES,"\'PRINCIPAL LAJITAS\'!B3:V"),'
            'v_a,HSTACK(MAP(INDEX(v_p,,1),LAMBDA(x_v,"PRINCIPAL")),SEQUENCE(ROWS(v_p))+1,v_p),'
            'v_b,HSTACK(MAP(INDEX(v_l,,1),LAMBDA(x_v,"PRINCIPAL LAJITAS")),SEQUENCE(ROWS(v_l))+2,v_l),'
            'v_t,VSTACK(v_a,v_b),'
            'v_f,FILTER(v_t,INDEX(v_t,,3)<>"",(INDEX(v_t,,5)="VENTA")+(INDEX(v_t,,5)="CARTA DE AJUSTE")),'
            f'v_ctg,MAP(INDEX(v_f,,21),LAMBDA(x_v,{t("x_v")})),'
            'v_id,MAP(INDEX(v_f,,1),INDEX(v_f,,2),v_ctg,LAMBDA(x_f,x_r,x_c,IF(x_f="PRINCIPAL","P","L")&"-"&x_r&IF(REGEXMATCH(x_c,"^\\d+$"),"-CTG"&x_c,""))),'
            'v_mes,MAP(INDEX(v_f,,3),LAMBDA(x_v,IF(ISNUMBER(x_v),EOMONTH(x_v,-1)+1,""))),'
            'v_kg,MAP(INDEX(v_f,,23),LAMBDA(x_v,N(x_v))),'
            'HSTACK(v_id,INDEX(v_f,,1),INDEX(v_f,,2),INDEX(v_f,,3),v_mes,INDEX(v_f,,4),INDEX(v_f,,5),INDEX(v_f,,8),INDEX(v_f,,10),'
            'INDEX(v_f,,14),INDEX(v_f,,15),INDEX(v_f,,20),v_ctg,INDEX(v_f,,7),v_kg))'
        )
        c = ws.cell(2, 1, spill)
        c.font = Font(name=FONT, size=10, color=COLOR_ENLACE_EXTERNO)
        self.nota(ws, "Fuente: CEREALES MACONDO!PRINCIPAL y PRINCIPAL LAJITAS via IMPORTRANGE (solo lectura). Solo movimientos de VENTA y "
                            "CARTA DE AJUSTE. El peso se verifica contra la CPE de ARCA (STG_CP); los 30.000 kg de respaldo nunca se certifican.")
        T = ENT
        self.formula(ws, T, "CTG_VALIDO", MAP(T, [("CTG", "x_c")], 'REGEXMATCH(x_c,"^\\d+$")'))
        self.formula(ws, T, "FILAS_MISMO_CTG", MAP(T, [("CTG", "x_c"), ("CTG_VALIDO", "x_v")], f'IF(x_v,COUNTIF({T.r("CTG")},x_c),1)'))
        self.formula(ws, T, "KG_PLANILLA_MISMO_CTG", MAP(T, [("CTG", "x_c"), ("CTG_VALIDO", "x_v"), ("KG_PLANILLA", "x_k")],
                     f'IF(x_v,SUMIF({T.r("CTG")},x_c,{T.r("KG_PLANILLA")}),x_k)'))
        self.formula(ws, T, "KG_CPE", MAP(T, [("CTG", "x_c"), ("CTG_VALIDO", "x_v")],
                     f'IF(x_v,N(XLOOKUP(x_c,{CP.r("CTG")},{CP.r("PESO_NETO_DESCARGA")},0)),0)'))
        self.formula(ws, T, "ESTADO_PESO", MAP(T, [("KG_CPE", "x_cpe"), ("KG_PLANILLA_MISMO_CTG", "x_tot"), ("KG_PLANILLA", "x_k")],
                     'IF(x_cpe>0,IF(ABS(x_tot-x_cpe)>P_TOL_PESO_KG,"DIFERENCIA_PESO_CPE","VERIFICADO_CPE"),'
                     'IF(OR(x_k<=0,x_k=P_PESO_SOSPECHOSO),"PESO_NO_VERIFICADO","DECLARADO_PLANILLA"))'))
        self.formula(ws, T, "TN_VALIDAS", MAP(T, [("ESTADO_PESO", "x_e"), ("KG_PLANILLA", "x_k"), ("KG_CPE", "x_cpe"),
                                                ("KG_PLANILLA_MISMO_CTG", "x_tot"), ("FILAS_MISMO_CTG", "x_n")],
                     'IFS(x_e="VERIFICADO_CPE",x_k/1000,x_e="DIFERENCIA_PESO_CPE",x_cpe*IF(x_tot>0,x_k/x_tot,1/x_n)/1000,'
                     'AND(x_e="DECLARADO_PLANILLA",P_ACEPTAR_DECLARADO="SI"),x_k/1000,TRUE,0)'))
        self.formula(ws, T, "TN_NO_CONTABILIZADAS", MAP(T, [("ESTADO_PESO", "x_e"), ("KG_PLANILLA", "x_k")],
                     'IF(OR(x_e="PESO_NO_VERIFICADO",AND(x_e="DECLARADO_PLANILLA",P_ACEPTAR_DECLARADO<>"SI")),x_k/1000,0)'))
        self.formula(ws, T, "CLAVE_REF", MAP(T, [("REF_CONTRATO", "x_r")], KEY("x_r")))
        self.formula(ws, T, "COD_GRANO", MAP(T, [("GRANO", "x_g")], f'XLOOKUP({NORM("x_g")},{GR.r("CLAVE_NORM")},{GR.r("COD_GRANO")},"")'))
        self.formula(ws, T, "N_CONTRATOS_REF", MAP(T, [("CLAVE_REF", "x_k")],
                     f'IF(x_k="",0,IF(COUNTIF({CM.r("CLAVE_NRO")},x_k)>0,COUNTIF({CM.r("CLAVE_NRO")},x_k),COUNTIFS({EQ.r("CLAVE")},x_k,{EQ.r("ESTADO")},"APROBADA")))'))
        self.formula(ws, T, "ID_CONTRATO_REF", MAP(T, [("CLAVE_REF", "x_k"), ("N_CONTRATOS_REF", "x_n")],
                     f'IF(x_n<>1,"",IF(COUNTIF({CM.r("CLAVE_NRO")},x_k)>0,XLOOKUP(x_k,{CM.r("CLAVE_NRO")},{CM.r("ID_CONTRATO_INTERNO")}),'
                     f'XLOOKUP(x_k&"|APROBADA",{EQ.r("CLAVE_ESTADO")},{EQ.r("ID_CONTRATO")},"")))'))
        self.formula(ws, T, "ID_OPERACION_SPOT", MAP(T, [("CLAVE_REF", "x_k"), ("ID_CONTRATO_REF", "x_i")],
                     f'IF(OR(x_k="",x_i<>""),"",XLOOKUP(x_k,{OP.r("CLAVE_REF_LOGISTICA")},{OP.r("ID_OPERACION")},""))'))
        self.formula(ws, T, "ESTADO_ASIGNACION", MAP(T, [("CLAVE_REF", "x_k"), ("N_CONTRATOS_REF", "x_n"), ("ID_CONTRATO_REF", "x_i"),
                                                       ("ID_OPERACION_SPOT", "x_s"), ("COD_GRANO", "x_g")],
                     f'IFS(x_k="","SIN_CONTRATO",x_n>1,"CONTRATO_AMBIGUO",x_i<>"",IF(XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("COD_GRANO")},"")<>x_g,'
                     '"GRANO_DISTINTO_AL_CONTRATO","ASIGNADA"),x_s<>"","ASIGNADA_SPOT",TRUE,"CONTRATO_NO_ENCONTRADO")'))
        self.formula(ws, T, "ID_CONTRATO_ASIGNADO", MAP(T, [("ESTADO_ASIGNACION", "x_e"), ("ID_CONTRATO_REF", "x_i")], 'IF(x_e="ASIGNADA",x_i,"")'))
        self.formula(ws, T, "OBSERVACIONES", MAP(T, [("FILAS_MISMO_CTG", "x_n"), ("ESTADO_PESO", "x_e"), ("KG_PLANILLA_MISMO_CTG", "x_tot"),
                                                   ("KG_CPE", "x_cpe"), ("KG_PLANILLA", "x_k")],
                     'TEXTJOIN("; ",TRUE,IF(x_n>1,"CTG en "&x_n&" filas",""),'
                     'IF(x_e="DIFERENCIA_PESO_CPE","Planilla "&TEXT(x_tot,"0")&" kg vs CPE "&TEXT(x_cpe,"0")&" kg",""),'
                     'IF(AND(x_e="PESO_NO_VERIFICADO",x_k=P_PESO_SOSPECHOSO),"Posible peso de respaldo de 30.000 kg",""),'
                     'IF(AND(x_e="PESO_NO_VERIFICADO",x_k<=0),"Sin kilos de descarga",""))'))
        self.formato_cols(ws, T, ["FECHA"], "yyyy-mm-dd", 1200)
        self.formato_cols(ws, T, ["MES"], "yyyy-mm", 1200)
        self.formato_cols(ws, T, ["TN_VALIDAS", "TN_NO_CONTABILIZADAS"], "#,##0.000", 1200)
        self.anchos(ws, T, 13, {"ID_ENTREGA": 24, "DESTINATARIO": 22, "DESTINO": 22, "REF_CONTRATO": 22, "OBSERVACIONES": 40})
        self.reservar_filas(ws, T.filas)
        self.fuente(f"{T.nombre}!A1:O", "CEREALES MACONDO", "Hojas PRINCIPAL (B2:V) y PRINCIPAL LAJITAS (B3:V)", "IMPORTRANGE en vivo",
                    "IMPORTRANGE(P_ID_CEREALES,...)", "TIPO_DE_OPERACIÓN = VENTA o CARTA DE AJUSTE", "Cada recalculo", "",
                    "Filtrado de movimientos de venta; peso verificado contra CPE", "")

    # REPROGRAMACION --------------------------------------------------------
    def h_reprogramacion(self):
        ws = self.wb.create_sheet(REP.nombre)
        self.encabezado(ws, REP)
        T = REP
        gen = (f'=LET(v_ids,FILTER({CM.r("ID_CONTRATO_INTERNO")},{CM.r("ID_CONTRATO_INTERNO")}<>""),v_n,ROWS(v_ids),v_m,P_MESES,'
               'MAKEARRAY(v_n*v_m,2,LAMBDA(x_i,x_j,IF(x_j=1,INDEX(v_ids,INT((x_i-1)/v_m)+1),EDATE(P_MES_INICIO,MOD(x_i-1,v_m))))))')
        self.formula(ws, T, "ID_CONTRATO", gen)
        lk = lambda col: f'XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r(col)},"")'
        for col, src in (("TIPO", "TIPO"), ("GRANO", "GRANO_ORIGEN"), ("CAMPAÑA", "CAMPAÑA"), ("ESTADO", "ESTADO_CONTRACTUAL"),
                         ("MES_BASE", "MES_BASE_PROYECCION"), ("MES_ORIGINAL", "MES_ENTREGA_ORIGINAL"),
                         ("TN_OBLIGACION", "TN_OBLIGACION_ACTIVA"), ("PRECIO_APLICABLE", "PRECIO_FIJADO_PONDERADO")):
            self.formula(ws, T, col, MAP(T, [("ID_CONTRATO", "x_i")], lk(src)))
        self.formula(ws, T, "TN_PLAN_ORIGINAL", MAP(T, [("ID_CONTRATO", "x_i"), ("MES", "x_m"), ("MES_ORIGINAL", "x_o")],
                     f'IF(x_m=x_o,N({lk("TN_COMPROMETIDAS_ORIGINALES")}),0)'))
        self.formula(ws, T, "TN_PLAN_ACTIVO", MAP(T, [("MES", "x_m"), ("MES_BASE", "x_b"), ("TN_OBLIGACION", "x_o")], 'IF(x_m=x_b,x_o,0)'))
        self.formula(ws, T, "TN_ENTREGADAS_MES", MAP(T, [("ID_CONTRATO", "x_i"), ("MES", "x_m")],
                     f'SUMIFS({ENT.r("TN_VALIDAS")},{ENT.r("ID_CONTRATO_ASIGNADO")},x_i,{ENT.r("MES")},x_m)'))
        self.formula(ws, T, "TN_ENTREGADAS_PREVIAS", MAP(T, [("ID_CONTRATO", "x_i"), ("MES", "x_m")],
                     f'SUMIFS({ENT.r("TN_VALIDAS")},{ENT.r("ID_CONTRATO_ASIGNADO")},x_i,{ENT.r("MES")},"<"&x_m)'))
        self.formula(ws, T, "TN_PENDIENTE_INICIO", MAP(T, [("MES", "x_m"), ("MES_BASE", "x_b"), ("TN_OBLIGACION", "x_o"), ("TN_ENTREGADAS_PREVIAS", "x_p")],
                     'IF(OR(x_b="",x_m<x_b),0,MAX(0,x_o-x_p))'))
        self.formula(ws, T, "TN_ARRASTRE_RECIBIDO", MAP(T, [("MES", "x_m"), ("MES_BASE", "x_b"), ("TN_PENDIENTE_INICIO", "x_pi")],
                     'IF(AND(x_b<>"",x_m>x_b),x_pi,0)'))
        self.formula(ws, T, "TN_PENDIENTE_FIN", MAP(T, [("MES", "x_m"), ("MES_BASE", "x_b"), ("TN_OBLIGACION", "x_o"),
                                                      ("TN_ENTREGADAS_PREVIAS", "x_p"), ("TN_ENTREGADAS_MES", "x_e")],
                     'IF(OR(x_b="",x_m<x_b),0,MAX(0,x_o-x_p-x_e))'))
        self.formula(ws, T, "TN_PROYECTADA", MAP(T, [("MES", "x_m"), ("MES_BASE", "x_b"), ("TN_PENDIENTE_INICIO", "x_pi")],
                     'IF(x_b="",0,IF(x_m<P_MES_CORTE,x_pi,IF(x_m=MAX(x_b,P_MES_CORTE),x_pi,0)))'))
        self.formula(ws, T, "TN_LIQUIDADAS_MES", MAP(T, [("ID_CONTRATO", "x_i"), ("MES", "x_m")],
                     f'SUMIFS({IMP.r("TN_IMPUTADAS")},{IMP.r("ID_DESTINO")},x_i,{IMP.r("MES_EMISION")},x_m,{IMP.r("ESTADO")},"VALIDADA*")'))
        self.formula(ws, T, "INGRESO_COMERCIAL_PROYECTADO_USD", MAP(T, [("TIPO", "x_t"), ("TN_PROYECTADA", "x_p"), ("PRECIO_APLICABLE", "x_pr")],
                     'IF(x_t="VENTA",x_p*N(x_pr),0)'))
        self.formula(ws, T, "VALOR_CANJE_NO_CAJA_USD", MAP(T, [("TIPO", "x_t"), ("TN_PROYECTADA", "x_p"), ("PRECIO_APLICABLE", "x_pr")],
                     'IF(x_t="CANJE",x_p*N(x_pr),0)'))
        self.formula(ws, T, "ETIQUETA_ARRASTRE", MAP(T, [("MES", "x_m"), ("TN_ARRASTRE_RECIBIDO", "x_a")],
                     'IF(x_a>0,"ARRASTRE_DESDE_"&TEXT(EDATE(x_m,-1),"yyyy-mm"),"")'))
        self.formula(ws, T, "TN_PENDIENTE_FIJACION_MES_ORIGINAL", MAP(T, [("ID_CONTRATO", "x_i"), ("MES", "x_m"), ("MES_ORIGINAL", "x_o")],
                     f'IF(x_m=x_o,N({lk("TN_PENDIENTE_FIJACION")}),0)'))
        self.formato_cols(ws, T, ["MES", "MES_BASE", "MES_ORIGINAL"], "yyyy-mm", 1200)
        self.anchos(ws, T, 13, {"ETIQUETA_ARRASTRE": 24})
        self.reservar_filas(ws, T.filas)
        self.nota(ws, "Una fila por contrato y mes (calculado). El saldo pendiente de un contrato activo pasa al mes siguiente "
                            "(ARRASTRE) hasta entregarse; el mes y las toneladas originales del contrato no cambian. Desde el mes de corte "
                            "el saldo se proyecta una sola vez. Los contratos PENDIENTE_FIJACION y ANULADO tienen obligacion 0.")

    # CONCILIACION ----------------------------------------------------------
    def h_conciliacion(self):
        ws = self.wb.create_sheet(CON.nombre)
        self.encabezado(ws, CON, CON.columnas[:16])
        spill = (
            '=LET(v_p,IMPORTRANGE(P_ID_CONTRATOS26,"PLANILLA!A2:N"),v_q,IMPORTRANGE(P_ID_CONTRATOS26,"\'CONTRATOS 2627\'!A2:N"),'
            'v_a,FILTER(HSTACK(MAP(INDEX(v_p,,1),LAMBDA(x_v,"PLANILLA")),SEQUENCE(ROWS(v_p))+1,v_p),INDEX(v_p,,3)<>""),'
            'v_b,FILTER(HSTACK(MAP(INDEX(v_q,,1),LAMBDA(x_v,"CONTRATOS 2627")),SEQUENCE(ROWS(v_q))+1,v_q),INDEX(v_q,,3)<>""),'
            'VSTACK(v_a,v_b))'
        )
        c = ws.cell(2, 1, spill)
        c.font = Font(name=FONT, size=10, color=COLOR_ENLACE_EXTERNO)
        T = CON
        self.formula(ws, T, "CLAVE", MAP(T, [("CONTRATO_NRO", "x_r")], KEY("x_r")))
        self.formula(ws, T, "N_CONTRATOS", MAP(T, [("CLAVE", "x_k")],
                     f'IF(x_k="",0,IF(COUNTIF({CM.r("CLAVE_NRO")},x_k)>0,COUNTIF({CM.r("CLAVE_NRO")},x_k),COUNTIFS({EQ.r("CLAVE")},x_k,{EQ.r("ESTADO")},"APROBADA")))'))
        self.formula(ws, T, "ID_CONTRATO", MAP(T, [("CLAVE", "x_k"), ("N_CONTRATOS", "x_n")],
                     f'IF(x_n<>1,"",IF(COUNTIF({CM.r("CLAVE_NRO")},x_k)>0,XLOOKUP(x_k,{CM.r("CLAVE_NRO")},{CM.r("ID_CONTRATO_INTERNO")}),'
                     f'XLOOKUP(x_k&"|APROBADA",{EQ.r("CLAVE_ESTADO")},{EQ.r("ID_CONTRATO")},"")))'))
        self.formula(ws, T, "ESTADO_VINCULO", MAP(T, [("CLAVE", "x_k"), ("N_CONTRATOS", "x_n")],
                     f'IFS(x_k="","SIN NRO EN PLANILLA",x_n=1,"VINCULADO",x_n>1,"AMBIGUO",'
                     f'COUNTIFS({EQ.r("CLAVE")},x_k,{EQ.r("ESTADO")},"PROPUESTA")>0,"EQUIVALENCIA PROPUESTA",TRUE,"SIN CONTRATO EN MAESTRO")'))
        lk = lambda col: f'XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r(col)},"")'
        self.formula(ws, T, "TN_MAESTRO", MAP(T, [("ID_CONTRATO", "x_i")], f'IF(x_i="","",{lk("TN_COMPROMETIDAS_ORIGINALES")})'))
        self.formula(ws, T, "DIF_TN", MAP(T, [("COMPROMETIDAS", "x_c"), ("TN_MAESTRO", "x_m")],
                     'IF(AND(ISNUMBER(x_c),ISNUMBER(x_m)),x_c-x_m,"")'))
        self.formula(ws, T, "ENTREGADAS_INTEGRADAS", MAP(T, [("ID_CONTRATO", "x_i")], f'IF(x_i="","",{lk("TN_ENTREGADAS_VALIDAS")})'))
        self.formula(ws, T, "DIF_ENTREGADAS", MAP(T, [("ENTREGADAS_MANUAL", "x_c"), ("ENTREGADAS_INTEGRADAS", "x_m")],
                     'IF(ISNUMBER(x_m),N(x_c)-x_m,"")'))
        self.formula(ws, T, "LIQUIDADAS_INTEGRADAS", MAP(T, [("ID_CONTRATO", "x_i")],
                     f'IF(x_i="","",{lk("TN_LIQUIDADAS_VALIDADAS")}+{lk("TN_LIQUIDADAS_PROPUESTAS")})'))
        self.formula(ws, T, "PRECIO_MAESTRO", MAP(T, [("ID_CONTRATO", "x_i")], f'IF(x_i="","",{lk("PRECIO_FIJADO_PONDERADO")})'))
        self.formula(ws, T, "DIF_PRECIO", MAP(T, [("PRECIO_FIJADO", "x_c"), ("PRECIO_MAESTRO", "x_m")],
                     'IF(AND(ISNUMBER(x_c),ISNUMBER(x_m)),x_c-x_m,"")'))
        self.formula(ws, T, "OBSERVACIONES", MAP(T, [("TIPO", "x_t"), ("NETO_A_COBRAR", "x_n"), ("PXQ", "x_pq"), ("COMPROMETIDAS", "x_c"),
                                                   ("PRECIO_FIJADO", "x_p"), ("ID_CONTRATO", "x_i")],
                     'TEXTJOIN("; ",TRUE,IF(AND(x_t="CANJE",N(x_n)<>0),"CANJE: NETO A COBRAR no es ingreso de caja",""),'
                     'IF(AND(ISNUMBER(x_pq),ISNUMBER(x_c),ISNUMBER(x_p)),IF(ABS(x_pq-x_c*x_p)>1,"PxQ distinto de TN x precio",""),""),'
                     f'IF(AND(x_i<>"",COUNTIF({CON.r("ID_CONTRATO")},x_i)>1),"Contrato en varias filas de la planilla",""),'
                     'IF(TO_TEXT(x_p)="A FIJAR","Precio a fijar",""))'))
        self.formato_cols(ws, T, ["MES"], "yyyy-mm", 300)
        self.anchos(ws, T, 13, {"CLIENTE": 28, "OBSERVACIONES": 45, "ESTADO_VINCULO": 22})
        self.reservar_filas(ws, T.filas)
        self.nota(ws, "Compara CONTRATOS 2026 MACONDO (PLANILLA y CONTRATOS 2627, lectura) con el maestro integrado. "
                            "ENTREGADAS_MANUAL es la copia manual actual; ENTREGADAS_INTEGRADAS sale de ENTREGAS_FISICAS.")
        self.fuente(f"{T.nombre}!A1:P", "CONTRATOS 2026 MACONDO", "Hojas PLANILLA y CONTRATOS 2627 (A:N)", "IMPORTRANGE en vivo",
                    "IMPORTRANGE(P_ID_CONTRATOS26,...)", "", "Cada recalculo", "", "Ninguno (solo vinculo y diferencias)", "")

    # EQUIVALENCIAS SUGERIDAS -------------------------------------------------
    def h_sugeridas(self):
        ws = self.wb.create_sheet(SUG.nombre)
        self.encabezado(ws, SUG)
        L = LPG
        f = (f'=IFERROR(LET(v_p,FILTER(HSTACK({L.r("CLAVE_ARCA")},{L.r("ID_REF_LIQ2024")}),{L.r("CLAVE_ARCA")}<>"",'
             f'{L.r("ID_REF_LIQ2024")}<>"",{L.r("N_REF_ARCA")}=0),UNIQUE(v_p)),"")')
        self.formula(ws, SUG, "CLAVE_ARCA", f)
        T = SUG
        self.formula(ws, T, "N_COE", MAP(T, [("CLAVE_ARCA", "x_k"), ("ID_CONTRATO", "x_i")],
                     f'COUNTIFS({L.r("CLAVE_ARCA")},x_k,{L.r("ID_REF_LIQ2024")},x_i)'))
        self.formula(ws, T, "CONTRATOS_PARA_ESTA_CLAVE", MAP(T, [("CLAVE_ARCA", "x_k")], f'COUNTIF({SUG.r("CLAVE_ARCA")},x_k)'))
        self.formula(ws, T, "ESTADO_EN_TABLA", MAP(T, [("CLAVE_ARCA", "x_k"), ("ID_CONTRATO", "x_i")],
                     f'IFERROR(INDEX(FILTER({EQ.r("ESTADO")},{EQ.r("CLAVE")}=x_k,{EQ.r("ID_CONTRATO")}=x_i),1),"")'))
        self.formula(ws, T, "ESTADO_SUGERENCIA", MAP(T, [("CONTRATOS_PARA_ESTA_CLAVE", "x_n"), ("ESTADO_EN_TABLA", "x_e")],
                     'IF(x_e<>"","DECIDIDA: "&x_e,IF(x_n>1,"CONFLICTO: misma referencia ARCA imputada a varios contratos","PROPUESTA"))'))
        self.formula(ws, T, "NRO_CONTRATO_MAESTRO", MAP(T, [("ID_CONTRATO", "x_i")],
                     f'XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("NRO_CONTRATO_COMERCIAL")},"")'))
        self.formula(ws, T, "CONTRAPARTE", MAP(T, [("ID_CONTRATO", "x_i")],
                     f'XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("CONTRAPARTE_ORIGEN")},"")'))
        self.formula(ws, T, "EJEMPLO_COE", MAP(T, [("CLAVE_ARCA", "x_k"), ("ID_CONTRATO", "x_i")],
                     f'IFERROR(INDEX(FILTER({L.r("COE")},{L.r("CLAVE_ARCA")}=x_k,{L.r("ID_REF_LIQ2024")}=x_i),1),"")'))
        self.anchos(ws, T, 16, {"ESTADO_SUGERENCIA": 50, "CONTRAPARTE": 24})
        self.reservar_filas(ws, T.filas)
        self.nota(ws, "Sugerencias calculadas: numero de contrato que ARCA informa en la LPG -> contrato al que ADMI-INF imputo esa LPG en "
                  "LIQ.2024. Mientras no se decidan cuentan como PROPUESTA (nivel B). Para aprobar o rechazar, copiar la fila en "
                  "EQUIVALENCIAS_CONTRATOS con REFERENCIA = CLAVE_ARCA y el ESTADO elegido.")

    # EQUIVALENCIAS ---------------------------------------------------------
    def h_equivalencias(self):
        ws = self.wb.create_sheet(EQ.nombre)
        self.encabezado(ws, EQ, EQ_INPUTS)
        T = EQ
        self.formula(ws, T, "CLAVE", MAP(T, [("REFERENCIA", "x_r")], KEY("x_r")))
        self.formula(ws, T, "CLAVE_ESTADO", MAP(T, [("CLAVE", "x_k"), ("ESTADO", "x_e")], 'x_k&"|"&x_e'))
        self.formula(ws, T, "NRO_CONTRATO_MAESTRO", MAP(T, [("ID_CONTRATO", "x_i")],
                     f'XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("NRO_CONTRATO_COMERCIAL")},"")'))
        self.formula(ws, T, "CONTRAPARTE", MAP(T, [("ID_CONTRATO", "x_i")],
                     f'XLOOKUP(x_i,{CM.r("ID_CONTRATO_INTERNO")},{CM.r("CONTRAPARTE_ORIGEN")},"")'))
        self.formula(ws, T, "CONTROL", MAP(T, [("CLAVE", "x_k"), ("ESTADO", "x_e"), ("ID_CONTRATO", "x_i"), ("VALIDADO_POR", "x_v")],
                     f'TEXTJOIN("; ",TRUE,IF(COUNTIF({CM.r("ID_CONTRATO_INTERNO")},x_i)=0,"CONTRATO INEXISTENTE",""),'
                     f'IF(COUNTIFS({EQ.r("CLAVE")},x_k,{EQ.r("ESTADO")},"APROBADA")>1,"REFERENCIA APROBADA PARA VARIOS CONTRATOS",""),'
                     f'IF(COUNTIF({CM.r("CLAVE_NRO")},x_k)>0,"LA REFERENCIA YA EXISTE EN EL MAESTRO",""),'
                     'IF(AND(x_e="APROBADA",x_v=""),"APROBADA SIN VALIDADOR",""))'))
        self.lista(ws, "E2:E1000", ["PROPUESTA", "APROBADA", "RECHAZADA"])
        self.lista(ws, "C2:C1000", ["NRO_CONTRATO_ARCA", "NRO_PLANILLA_FINANZAS", "REFERENCIA_LOGISTICA", "OTRA"])
        self.anchos(ws, T, 15, {"REFERENCIA": 20, "EVIDENCIA": 70, "FUENTE": 28, "CONTROL": 40, "CONTRAPARTE": 22})
        ws.conditional_formatting.add("E2:E1000", CellIsRule(operator="equal", formula=['"PROPUESTA"'], fill=PatternFill("solid", fgColor=AMARILLO)))
        self.nota(ws, "Relaciona referencias externas (numero de contrato ARCA, numero en planillas, texto de logistica) con un contrato "
                            "del maestro. Solo las APROBADAS cuentan para imputar automaticamente; las PROPUESTAS generan nivel B.")

    # ALIAS -----------------------------------------------------------------
    def h_alias(self):
        ws = self.wb.create_sheet(AL.nombre)
        self.encabezado(ws, AL, AL_INPUTS)
        for r, a in enumerate(self.s.alias, start=2):
            vals = [a["alias"], a["contraparte_id"], a["estado"], a["fuente"], a["evidencia"], a["validado_por"], a["fecha"], ""]
            for i, v in enumerate(vals, start=1):
                if v not in ("", None):
                    cell = self.valor(ws, r, i, v)
                    if i == 3 and v == "PROPUESTO":
                        cell.fill = PatternFill("solid", fgColor=AMARILLO)
        T = AL
        self.formula(ws, T, "CUIT", MAP(T, [("CONTRAPARTE_ID", "x_c")], f'XLOOKUP(x_c,{MC.r("CONTRAPARTE_ID")},{MC.r("CUIT")},"")'))
        self.formula(ws, T, "RAZON_SOCIAL", MAP(T, [("CONTRAPARTE_ID", "x_c")], f'XLOOKUP(x_c,{MC.r("CONTRAPARTE_ID")},{MC.r("RAZON_SOCIAL")},"")'))
        self.formula(ws, T, "CLAVE_NORM", MAP(T, [("ALIAS", "x_a")], NORM("x_a")))
        self.lista(ws, "C2:C500", ["APROBADO", "PROPUESTO", "RECHAZADO"])
        self.anchos(ws, T, 15, {"ALIAS": 36, "FUENTE": 40, "EVIDENCIA": 60, "RAZON_SOCIAL": 36, "CLAVE_NORM": 30})
        self.nota(ws, "Nombre con que una contraparte aparece en planillas internas -> CONTRAPARTE_ID (CUIT). APROBADO por regla solo "
                            "si coincide con la razon social del padron ARCA; el resto lo aprueba ADMI-INF.")

    def h_contrapartes(self):
        ws = self.wb.create_sheet(MC.nombre)
        self.encabezado(ws, MC, MC.columnas)
        for r, c in enumerate(self.s.contrapartes, start=2):
            for i, v in enumerate([c["id"], c["razon"], c["cuit"], c["fuente"], c["estado_padron"]], start=1):
                if v not in ("", None):
                    cell = self.valor(ws, r, i, v)
                    if i == 3:
                        cell.number_format = "@"
        self.anchos(ws, MC, 16, {"RAZON_SOCIAL": 42, "FUENTE": 24})
        self.nota(ws, "Fuente: cpe_lpg_lsg_macondo_auto!padron_cuit (ARCA), consultado 2026-10-13. CUIT como texto de 11 digitos.")

    def h_granos(self):
        ws = self.wb.create_sheet(GR.nombre)
        self.encabezado(ws, GR, GR.columnas[:4])
        for r, g in enumerate(self.s.granos, start=2):
            for i, v in enumerate([g["nombre"], g["cod"], g["estado"], g["evidencia"]], start=1):
                if v not in ("", None):
                    cell = self.valor(ws, r, i, v)
                    if i == 2:
                        cell.number_format = "@"
                    if i == 3 and v == "PROPUESTO":
                        cell.fill = PatternFill("solid", fgColor=AMARILLO)
        T = GR
        self.formula(ws, T, "CLAVE_NORM", MAP(T, [("NOMBRE_ORIGEN", "x_n")], NORM("x_n")))
        self.formula(ws, T, "NOMBRE_ARCA", MAP(T, [("COD_GRANO", "x_c")],
                     f'IFERROR(XLOOKUP(TO_TEXT(x_c),{GR.r("COD_ARCA")},{GR.r("NOMBRE_OFICIAL_ARCA")},""),"")'))
        imp = (f'=LET(v_d,IMPORTRANGE(P_ID_CPE,"dic_granos!A2:B"),v_f,FILTER(v_d,INDEX(v_d,,1)<>""),'
               f'HSTACK(MAP(INDEX(v_f,,1),LAMBDA(x_v,{TXT("x_v")})),INDEX(v_f,,2)))')
        c = ws.cell(2, GR.idx("COD_ARCA"), imp)
        c.font = Font(name=FONT, size=10, color=COLOR_ENLACE_EXTERNO)
        self.lista(ws, "C2:C300", ["APROBADO", "PROPUESTO", "RECHAZADO"])
        self.anchos(ws, T, 16, {"NOMBRE_ORIGEN": 22, "EVIDENCIA": 55, "NOMBRE_ARCA": 30, "NOMBRE_OFICIAL_ARCA": 34, "": 3})
        self.nota(ws, "Nombre de grano en planillas internas -> codigo de grano ARCA (codGrano). Las columnas H:I leen dic_granos (ARCA).")

    # PARAMETROS ------------------------------------------------------------
    def h_parametros(self):
        ws = self.wb.create_sheet(PAR)
        for i, h in enumerate(["PARAMETRO", "VALOR", "DESCRIPCION", "ESTADO"], start=1):
            c = ws.cell(1, i, h)
            c.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
        for r, (n, v, d, e) in enumerate(PARAMETROS, start=2):
            ws.cell(r, 1, n).font = Font(name=FONT, size=10, bold=True)
            es_formula = isinstance(v, str) and v.startswith("=")
            c = ws.cell(r, 2, v)
            c.font = Font(name=FONT, size=10, color="000000" if es_formula else COLOR_INPUT)
            if isinstance(v, date):
                c.number_format = "yyyy-mm-dd"
            if n == "P_MES_CORTE":
                c.number_format = "yyyy-mm-dd"
            if n == "P_CUIT_MACONDO":
                c.number_format = "@"
            if e == "HIPOTESIS_PROVISIONAL":
                c.fill = PatternFill("solid", fgColor=AMARILLO)
            ws.cell(r, 3, d).font = Font(name=FONT, size=10)
            ws.cell(r, 3).alignment = Alignment(wrap_text=True, vertical="top")
            ws.cell(r, 4, e).font = Font(name=FONT, size=10)
            self.wb.defined_names[n] = DefinedName(n, attr_text=f"{PAR}!$B${r}")
        self.lista(ws, f"B{self._fila_param('P_LIQ2024_VALIDADO')}", ["SI", "NO"])
        self.lista(ws, f"B{self._fila_param('P_ACEPTAR_DECLARADO')}", ["SI", "NO"])
        self.lista(ws, f"B{self._fila_param('P_REGLA_ARRASTRE')}", ["MES_SIGUIENTE"])
        ws.column_dimensions["A"].width = 24
        ws.column_dimensions["B"].width = 48
        ws.column_dimensions["C"].width = 95
        ws.column_dimensions["D"].width = 24
        ws.freeze_panes = "A2"
        self.nota(ws, "Fuente: definido por ADMI-INF. Fecha de corte de la version inicial: 2026-11-04.")

    def _fila_param(self, nombre):
        return [p[0] for p in PARAMETROS].index(nombre) + 2

    # TABLERO ---------------------------------------------------------------
    def h_tablero(self):
        ws = self.wb.create_sheet("TABLERO_DIRECCION")
        f = Font(name=FONT, size=10)
        ws["A1"] = "Proyeccion comercial de granos por mes - Macondo SRL"
        ws["A1"].font = Font(name=FONT, size=14, bold=True, color=AZUL_ENCABEZADO)
        ws["A2"] = "Toneladas netas. Ingreso comercial previsto en USD: no es cobro. Valor de canjes: no es ingreso de caja."
        ws["A2"].font = Font(name=FONT, size=9, italic=True)
        ws["A4"] = "FILTROS"
        ws["A4"].font = Font(name=FONT, size=10, bold=True, color=AZUL_ENCABEZADO)
        for i, (lab, val) in enumerate([("Grano", "TODOS"), ("Campaña", "TODAS"), ("Tipo", "TODOS")], start=5):
            ws.cell(i, 1, lab).font = Font(name=FONT, size=10, bold=True)
            c = ws.cell(i, 2, val)
            c.font = Font(name=FONT, size=10, color=COLOR_INPUT)
            c.fill = PatternFill("solid", fgColor=AMARILLO)
            ws.cell(i, 3, f'=IF(OR(B{i}="TODOS",B{i}="TODAS"),"*",B{i})').font = Font(name=FONT, size=9, color="808080")
        ws["C4"] = "criterio"
        ws["C4"].font = Font(name=FONT, size=8, italic=True, color="808080")
        ws["A9"] = "Mes de corte"
        ws["A9"].font = Font(name=FONT, size=10, bold=True)
        ws["B9"] = "=P_MES_CORTE"
        ws["B9"].number_format = "mmm yyyy"
        ws["B9"].font = Font(name=FONT, size=10, color="008000")
        granos = sorted({c["grano"] for c in self.s.contratos if c["grano"]})
        camps = sorted({c["campania"] for c in self.s.contratos if c["campania"]})
        self.lista(ws, "B5", ["TODOS"] + granos)
        self.lista(ws, "B6", ["TODAS"] + camps)
        self.lista(ws, "B7", ["TODOS", "VENTA", "CANJE"])

        # Cartera actual (maestro)
        ws["E4"] = "CARTERA ACTUAL (aplica los filtros)"
        ws["E4"].font = Font(name=FONT, size=10, bold=True, color=AZUL_ENCABEZADO)
        fc = f'{CM.r("GRANO_ORIGEN")},$C$5,{CM.r("CAMPAÑA")},$C$6,{CM.r("TIPO")},$C$7'
        resumen = [
            ("Contratado original (TN)", "TN_COMPROMETIDAS_ORIGINALES"),
            ("Obligacion activa (TN)", "TN_OBLIGACION_ACTIVA"),
            ("Pendiente de fijacion (TN)", "TN_PENDIENTE_FIJACION"),
            ("Entregado verificado (TN)", "TN_ENTREGADAS_VALIDAS"),
            ("Liquidado validado (TN)", "TN_LIQUIDADAS_VALIDADAS"),
            ("Liquidado propuesto (TN)", "TN_LIQUIDADAS_PROPUESTAS"),
            ("Pendiente de entrega (TN)", "TN_PENDIENTE_ENTREGA"),
            ("Pendiente de liquidacion (TN)", "TN_PENDIENTE_LIQUIDACION"),
            ("Ingreso comercial pendiente, ventas (USD)", "INGRESO_COMERCIAL_PENDIENTE_USD"),
            ("Valor pendiente de canjes, no caja (USD)", "VALOR_CANJE_PENDIENTE_NO_CAJA_USD"),
        ]
        for k, (lab, col) in enumerate(resumen):
            cl = 5 if k < 5 else 9
            r = 5 + (k % 5)
            ws.cell(r, cl, lab).font = Font(name=FONT, size=9)
            c = ws.cell(r, cl + 2, f"=SUMIFS({CM.r(col)},{fc})")
            c.font = Font(name=FONT, size=10, bold=True)
            c.number_format = "#,##0" if "USD" in lab else "#,##0.0"

        cols = [
            ("MES", None),
            ("PLAN ORIGINAL (TN)", "TN_PLAN_ORIGINAL"),
            ("OBLIGACION ACTIVA PLANIFICADA (TN)", "TN_PLAN_ACTIVO"),
            ("PENDIENTE DE FIJACION (TN)", "TN_PENDIENTE_FIJACION_MES_ORIGINAL"),
            ("ARRASTRE RECIBIDO (TN)", "TN_ARRASTRE_RECIBIDO"),
            ("PROYECCION ACTUAL (TN)", "TN_PROYECTADA"),
            ("ENTREGADAS A CONTRATOS (TN)", "TN_ENTREGADAS_MES"),
            ("LIQUIDADAS VALIDADAS (TN)", "TN_LIQUIDADAS_MES"),
            ("LIQUIDADAS PROPUESTAS (TN)", "IMP_PROPUESTAS"),
            ("SALDO AL CIERRE (TN)", "TN_PENDIENTE_FIN"),
            ("VENTAS SPOT AUTORIZADAS (TN)", "OP_TN"),
            ("INGRESO COMERCIAL PREVISTO VENTAS A FUTURO (USD)", "INGRESO_COMERCIAL_PROYECTADO_USD"),
            ("INGRESO PREVISTO VENTAS SPOT (USD)", "OP_USD"),
            ("VALOR CANJES, NO CAJA (USD)", "VALOR_CANJE_NO_CAJA_USD"),
            ("ENTREGAS DE VENTA SIN CONTRATO (TN)", "ENT_SIN"),
        ]
        fila_h = 12
        for i, (h, _) in enumerate(cols, start=1):
            c = ws.cell(fila_h, i, h)
            c.font = Font(name=FONT, size=9, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.row_dimensions[fila_h].height = 54
        filtros_rep = f'{REP.r("GRANO")},$C$5,{REP.r("CAMPAÑA")},$C$6,{REP.r("TIPO")},$C$7'
        n_meses = 24
        r0, r1 = fila_h + 1, fila_h + n_meses
        c = ws.cell(r0, 1, f"=MAP(SEQUENCE({n_meses}),LAMBDA(x_k,EDATE(P_MES_INICIO,x_k-1)))")
        c.font = f
        ws.column_dimensions["A"].number_format = "mmm yyyy"
        meses = f"$A${r0}:$A${r1}"
        for i, (titulo, src) in enumerate(cols[1:], start=2):
            if src in REP.columnas:
                cuerpo = f"SUMIFS({REP.r(src)},{REP.r('MES')},x_m,{filtros_rep})"
            elif src == "IMP_PROPUESTAS":
                cuerpo = (f'SUMIFS({IMP.r("TN_IMPUTADAS")},{IMP.r("MES_EMISION")},x_m,{IMP.r("ESTADO")},"PROPUESTA",'
                          f'{IMP.r("GRANO_DESTINO")},$C$5,{IMP.r("CAMPAÑA_DESTINO")},$C$6,{IMP.r("TIPO_OPERACION")},$C$7)')
            elif src == "OP_TN":
                cuerpo = (f'IF(OR($B$7="TODOS",$B$7="VENTA"),SUMIFS({OP.r("TN_OPERACION")},{OP.r("MES_ENTREGA_PREVISTA")},x_m,'
                          f'{OP.r("ESTADO")},"AUTORIZADA",{OP.r("GRANO")},$C$5,{OP.r("CAMPAÑA")},$C$6),0)')
            elif src == "OP_USD":
                cuerpo = (f'IF(OR($B$7="TODOS",$B$7="VENTA"),SUMIFS({OP.r("INGRESO_PREVISTO_USD")},{OP.r("MES_ENTREGA_PREVISTA")},x_m,'
                          f'{OP.r("GRANO")},$C$5,{OP.r("CAMPAÑA")},$C$6),0)')
            else:  # ENT_SIN
                cuerpo = (f'SUMIFS({ENT.r("TN_VALIDAS")},{ENT.r("MES")},x_m,{ENT.r("ESTADO_ASIGNACION")},"SIN_CONTRATO",'
                          f'{ENT.r("GRANO")},$C$5,{ENT.r("CAMPAÑA")},$C$6)')
            c = ws.cell(r0, i, f"=MAP({meses},LAMBDA(x_m,{cuerpo}))")
            c.font = f
            ws.column_dimensions[get_column_letter(i)].number_format = (
                '#,##0;(#,##0);"-"' if "USD" in titulo else '#,##0.0;(#,##0.0);"-"')
        rt = fila_h + 1 + n_meses
        ws.cell(rt, 1, "TOTAL").font = Font(name=FONT, size=10, bold=True)
        for i in range(2, len(cols) + 1):
            l = get_column_letter(i)
            c = ws.cell(rt, i, f"=SUM({l}{fila_h+1}:{l}{rt-1})")
            c.font = Font(name=FONT, size=10, bold=True)
        ws.cell(rt + 1, 1, "PROYECCION ACTUAL incluye el arrastre: en meses anteriores al corte muestra lo que estaba pendiente ese mes, "
                           "por eso su total no es un volumen a entregar. Desde el mes de corte cada saldo aparece una sola vez.").font = Font(name=FONT, size=8, italic=True)
        ws.column_dimensions["A"].width = 12
        for i in range(2, len(cols) + 1):
            ws.column_dimensions[get_column_letter(i)].width = 14
        ws.column_dimensions["E"].width = 16
        ws.column_dimensions["I"].width = 16
        ws.freeze_panes = ws.cell(fila_h + 1, 2)

    # CONTROL ---------------------------------------------------------------
    def h_control(self):
        ws = self.wb.create_sheet("CONTROL_ADMI")
        ws["A1"] = "Control de integridad - ADMI-INF"
        ws["A1"].font = Font(name=FONT, size=14, bold=True, color=AZUL_ENCABEZADO)
        L, E, C, D = LPG, ENT, CM, DEC
        n_lpg = f'COUNTIF({L.r("TIPO_LIQUIDACION")},"LPG")'
        kpis = [
            ("LPG", None, None),
            ("LPG normales sincronizadas", f"={n_lpg}", "#,##0"),
            ("LPG nivel A (imputacion validada)", f'=COUNTIFS({L.r("TIPO_LIQUIDACION")},"LPG",{L.r("NIVEL")},"A")', "#,##0"),
            ("% LPG con imputacion automatica validada", f'=IF({n_lpg}=0,0,COUNTIFS({L.r("ESTADO_IMPUTACION")},"VALIDADA_AUTO")/{n_lpg})', "0.0%"),
            ("LPG nivel B (propuestas pendientes de validar)", f'=COUNTIFS({L.r("TIPO_LIQUIDACION")},"LPG",{L.r("NIVEL")},"B")', "#,##0"),
            ("% LPG pendiente de revision (B + C)", f'=IF({n_lpg}=0,0,COUNTIFS({L.r("TIPO_LIQUIDACION")},"LPG",{L.r("NIVEL")},"<>A")/{n_lpg})', "0.0%"),
            ("LPG nivel C (excepciones)", f'=COUNTIFS({L.r("TIPO_LIQUIDACION")},"LPG",{L.r("NIVEL")},"C")', "#,##0"),
            ("   de ellas sin contrato identificable", f'=COUNTIFS({L.r("METODO")},"SIN_CANDIDATOS")', "#,##0"),
            ("   de ellas con varios contratos candidatos", f'=COUNTIFS({L.r("METODO")},"MULTIPLES_CANDIDATOS")', "#,##0"),
            ("   de ellas con referencia ambigua", f'=COUNTIFS({L.r("METODO")},"REFERENCIA_AMBIGUA")', "#,##0"),
            ("   de ellas con contradiccion de CUIT, grano o campaña", f'=COUNTIFS({L.r("TIPO_LIQUIDACION")},"LPG",{L.r("CONTROLES")},"?*")', "#,##0"),
            ("Ajustes LPG sin efecto en toneladas", f'=COUNTIFS({L.r("NIVEL")},"AJ")', "#,##0"),
            ("Ajustes LPG con kilos a revisar", f'=COUNTIFS({L.r("ESTADO_IMPUTACION")},"AJUSTE_CON_PESO_REVISAR")', "#,##0"),
            ("COE duplicados activos (objetivo 0)", f'=COUNTIF({L.r("COE_REPETIDO")},TRUE)', "#,##0"),
            ("COE repetidos en LIQ.2024 (registro historico)", f'=COUNTA({LQ.r("COE")})-COUNTUNIQUE({LQ.r("COE")})', "#,##0"),
            ("Decisiones manuales validadas / revertidas", f'=COUNTIF({D.r("ESTADO")},"VALIDADA_MANUAL")&" / "&COUNTIF({D.r("ESTADO")},"REVERTIDA")', None),
            ("Dias promedio de sincronizacion a decision", f'=IFERROR(AVERAGE({D.r("DIAS_SYNC_A_DECISION")}),"sin decisiones")', "0.0"),
            ("ENTREGAS FISICAS", None, None),
            ("Movimientos de venta leidos", f'=COUNTA({E.r("ID_ENTREGA")})', "#,##0"),
            ("TN entregadas validas", f'=SUM({E.r("TN_VALIDAS")})', "#,##0.0"),
            ("Movimientos con peso verificado por CPE", f'=COUNTIF({E.r("ESTADO_PESO")},"VERIFICADO_CPE")', "#,##0"),
            ("Movimientos con diferencia planilla vs CPE", f'=COUNTIF({E.r("ESTADO_PESO")},"DIFERENCIA_PESO_CPE")', "#,##0"),
            ("Movimientos con peso declarado sin CPE", f'=COUNTIF({E.r("ESTADO_PESO")},"DECLARADO_PLANILLA")', "#,##0"),
            ("Movimientos PESO_NO_VERIFICADO (30.000 kg o vacio)", f'=COUNTIF({E.r("ESTADO_PESO")},"PESO_NO_VERIFICADO")', "#,##0"),
            ("Filas que comparten CTG", f'=COUNTIF({E.r("FILAS_MISMO_CTG")},">1")', "#,##0"),
            ("TN de venta sin contrato asignado", f'=SUMIFS({E.r("TN_VALIDAS")},{E.r("ESTADO_ASIGNACION")},"SIN_CONTRATO")', "#,##0.0"),
            ("Movimientos con contrato no encontrado", f'=COUNTIF({E.r("ESTADO_ASIGNACION")},"CONTRATO_NO_ENCONTRADO")', "#,##0"),
            ("Movimientos con grano distinto al contrato", f'=COUNTIF({E.r("ESTADO_ASIGNACION")},"GRANO_DISTINTO_AL_CONTRATO")', "#,##0"),
            ("CONTRATOS", None, None),
            ("Contratos en maestro", f'=COUNTIF({C.r("ID_CONTRATO_INTERNO")},"?*")', "#,##0"),
            ("Contratos en CEREALES aun no incorporados al maestro", f'=IFERROR(SUMPRODUCT(--(COUNTIF({C.r("CLAVE_CARGA")},FILTER({STC.r("CLAVE_CARGA")},{STC.r("CLAVE_CARGA")}<>""))=0)),0)', "#,##0"),
            ("Contratos del maestro que ya no coinciden con CEREALES", f'=COUNTIF({C.r("VIGENTE_EN_FUENTE")},FALSE)', "#,##0"),
            ("Activos / pendientes de fijacion / anulados", f'=COUNTIF({C.r("ESTADO_CONTRACTUAL")},"ACTIVO")&" / "&COUNTIF({C.r("ESTADO_CONTRACTUAL")},"PENDIENTE_FIJACION")&" / "&COUNTIF({C.r("ESTADO_CONTRACTUAL")},"ANULADO")', None),
            ("% contratos con Nro, CUIT, grano, campaña y estado completos", f'=IFERROR(COUNTIFS({C.r("NRO_CONTRATO_COMERCIAL")},"?*",{C.r("CUIT_CONTRAPARTE")},"?*",{C.r("COD_GRANO")},"?*",{C.r("CAMPAÑA_COD")},"?*")/COUNTA({C.r("ID_CONTRATO_INTERNO")}),0)', "0.0%"),
            ("Contratos con alertas", f'=COUNTIF({C.r("ALERTAS")},"?*")', "#,##0"),
            ("Contratos con excedente de entrega", f'=COUNTIF({C.r("TN_EXCEDENTE")},">0")', "#,##0"),
            ("Diferencia total entregado vs liquidado validado (TN)", f'=SUM({C.r("TN_ENTREGADAS_VALIDAS")})-SUM({C.r("TN_LIQUIDADAS_VALIDADAS")})', "#,##0.0"),
            ("Contratos con saldo arrastrado al mes de corte", f'=COUNTIFS({REP.r("MES")},P_MES_CORTE,{REP.r("TN_ARRASTRE_RECIBIDO")},">0")', "#,##0"),
            ("TN arrastradas al mes de corte", f'=SUMIFS({REP.r("TN_ARRASTRE_RECIBIDO")},{REP.r("MES")},P_MES_CORTE)', "#,##0.0"),
            ("MAESTROS", None, None),
            ("Alias de contrapartes pendientes de aprobar", f'=COUNTIF({AL.r("ESTADO")},"PROPUESTO")', "#,##0"),
            ("Equivalencias pendientes (tabla + sugeridas sin decidir)", f'=COUNTIF({EQ.r("ESTADO")},"PROPUESTA")+COUNTIF({SUG.r("ESTADO_SUGERENCIA")},"PROPUESTA")', "#,##0"),
            ("Equivalencias sugeridas en conflicto", f'=COUNTIF({SUG.r("ESTADO_SUGERENCIA")},"CONFLICTO*")', "#,##0"),
            ("Granos sin codigo o pendientes", f'=COUNTIF({GR.r("ESTADO")},"PROPUESTO")', "#,##0"),
            ("Eventos pendientes de aprobacion", f'=COUNTIF({EV.r("ESTADO")},"PENDIENTE_APROBACION")', "#,##0"),
            ("Ventas spot pendientes de autorizacion", f'=COUNTIF({OP.r("ESTADO")},"PENDIENTE_AUTORIZACION")', "#,##0"),
        ]
        r = 3
        for lab, fx, fmt in kpis:
            if fx is None:
                c = ws.cell(r, 1, lab)
                c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
                ws.cell(r, 2).fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
            else:
                ws.cell(r, 1, lab).font = Font(name=FONT, size=10)
                c = ws.cell(r, 2, fx)
                c.font = Font(name=FONT, size=10, bold=True)
                if fmt:
                    c.number_format = fmt
            r += 1
        ws.column_dimensions["A"].width = 58
        ws.column_dimensions["B"].width = 18
        # Lista de contratos con alertas
        ws["D2"] = "CONTRATOS CON ALERTAS"
        ws["D2"].font = Font(name=FONT, size=11, bold=True, color=AZUL_ENCABEZADO)
        heads = ["ID", "NRO", "CONTRAPARTE", "GRANO", "CAMPAÑA", "ESTADO", "ALERTAS"]
        for i, h in enumerate(heads):
            c = ws.cell(3, 4 + i, h)
            c.font = Font(name=FONT, size=9, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="44546A")
        ws["D4"] = (f'=IFERROR(FILTER(HSTACK({C.r("ID_CONTRATO_INTERNO")},{C.r("NRO_CONTRATO_COMERCIAL")},{C.r("CONTRAPARTE_ORIGEN")},'
                    f'{C.r("GRANO_ORIGEN")},{C.r("CAMPAÑA")},{C.r("ESTADO_CONTRACTUAL")},{C.r("ALERTAS")}),{C.r("ALERTAS")}<>""),"Sin alertas")')
        ws["D4"].font = Font(name=FONT, size=9)
        for col, w in zip("DEFGHIJ", [11, 20, 24, 12, 9, 18, 70]):
            ws.column_dimensions[col].width = w
        self.reservar_filas(ws, 805)

    def h_cola_lpg(self):
        ws = self.wb.create_sheet("COLA_LPG")
        ws["A1"] = "LPG pendientes de decision (niveles B y C), mas recientes primero"
        ws["A1"].font = Font(name=FONT, size=12, bold=True, color=AZUL_ENCABEZADO)
        heads = ["COE", "FECHA", "COMPRADOR ARCA", "CUIT", "COD GRANO", "CAMPAÑA", "TN", "NRO ARCA", "REF LIQ.2024",
                 "NIVEL", "METODO", "CONTRATO EVALUADO", "CANDIDATOS", "MOTIVO", "SIGUIENTE ACCION"]
        for i, h in enumerate(heads, start=1):
            c = ws.cell(2, i, h)
            c.font = Font(name=FONT, size=9, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
        L = LPG
        cols = ["COE", "FECHA_EMISION", "DENOMINACION_ARCA", "CUIT_COMPRADOR", "COD_GRANO", "CAMPAÑA", "TN", "NRO_CONTRATO_ARCA",
                "REF_LIQ2024", "NIVEL", "METODO", "ID_EVALUADO", "CANDIDATOS", "MOTIVO", "SIGUIENTE_ACCION"]
        ws["A3"] = (f'=IFERROR(SORT(FILTER(HSTACK({",".join(L.r(c) for c in cols)}),'
                    f'({L.r("NIVEL")}="B")+({L.r("NIVEL")}="C")),2,FALSE),"Sin pendientes")')
        ws["A3"].font = Font(name=FONT, size=9)
        for i, w in enumerate([15, 11, 26, 13, 8, 8, 9, 17, 18, 6, 22, 12, 24, 45, 40], start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "B3"
        self.formato_cols_rango(ws, "B", 3, 1500, "yyyy-mm-dd")
        self.reservar_filas(ws, 1500)

    def h_cola_entregas(self):
        ws = self.wb.create_sheet("COLA_ENTREGAS")
        ws["A1"] = "Movimientos de venta con problemas de peso o de asignacion"
        ws["A1"].font = Font(name=FONT, size=12, bold=True, color=AZUL_ENCABEZADO)
        E = ENT
        cols = ["ID_ENTREGA", "FECHA", "CAMPAÑA", "GRANO", "DESTINATARIO", "CTG", "REF_CONTRATO", "KG_PLANILLA", "KG_CPE",
                "ESTADO_PESO", "ESTADO_ASIGNACION", "OBSERVACIONES"]
        for i, h in enumerate(cols, start=1):
            c = ws.cell(2, i, h)
            c.font = Font(name=FONT, size=9, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
        cond = (f'({E.r("ESTADO_PESO")}="PESO_NO_VERIFICADO")+({E.r("ESTADO_PESO")}="DIFERENCIA_PESO_CPE")+'
                f'({E.r("ESTADO_ASIGNACION")}="CONTRATO_NO_ENCONTRADO")+({E.r("ESTADO_ASIGNACION")}="CONTRATO_AMBIGUO")+'
                f'({E.r("ESTADO_ASIGNACION")}="GRANO_DISTINTO_AL_CONTRATO")')
        ws["A3"] = f'=IFERROR(SORT(FILTER(HSTACK({",".join(E.r(c) for c in cols)}),{cond}),2,FALSE),"Sin pendientes")'
        ws["A3"].font = Font(name=FONT, size=9)
        for i, w in enumerate([24, 11, 8, 12, 24, 14, 22, 11, 11, 22, 26, 45], start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "B3"
        self.formato_cols_rango(ws, "B", 3, 2500, "yyyy-mm-dd")
        self.reservar_filas(ws, 2500)

    def formato_cols_rango(self, ws, col, desde, hasta, fmt):
        ws.column_dimensions[col].number_format = fmt

    # PRUEBAS ---------------------------------------------------------------
    def h_pruebas(self):
        ws = self.wb.create_sheet("PRUEBAS")
        ws["A1"] = "Casos de prueba y regresion (seccion 8)"
        ws["A1"].font = Font(name=FONT, size=12, bold=True, color=AZUL_ENCABEZADO)
        heads = ["ID", "CASO", "CRITERIO DE EXITO", "RESULTADO OBTENIDO", "ESTADO", "DATO DE REFERENCIA"]
        for i, h in enumerate(heads, start=1):
            c = ws.cell(2, i, h)
            c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
        L, I, C, E, R = LPG, IMP, CM, ENT, REP
        idk = lambda k: f'XLOOKUP("{k}",{C.r("CLAVE_NRO")},{C.r("ID_CONTRATO_INTERNO")},"")'
        lpg = lambda coe, col: f'XLOOKUP("{coe}",{L.r("COE")},{L.r(col)},"")'
        casos = [
            ("T01", "Contraparte con otra denominacion (Monsanto / Agro Bayer, contrato 876140738)",
             "Las 9 LPG del contrato quedan vinculadas una sola vez (~411,316 tn)",
             f'=COUNTIF({I.r("ID_DESTINO")},F3)&" LPG / "&TEXT(SUMIFS({I.r("TN_IMPUTADAS")},{I.r("ID_DESTINO")},F3),"0.000")&" tn / validadas: "&COUNTIFS({I.r("ID_DESTINO")},F3,{I.r("ESTADO")},"VALIDADA*")',
             f'=IF(AND(COUNTIF({I.r("ID_DESTINO")},F3)=9,ABS(SUMIFS({I.r("TN_IMPUTADAS")},{I.r("ID_DESTINO")},F3)-411.316)<0.01),"PASA","FALLA")',
             f"={idk('876140738')}"),
            ("T02", "Numero ARCA distinto del numero Macondo (COE 330131961439)",
             "Se asocia al contrato 1000516784 sin contradicciones",
             f'={lpg("330131961439","ID_EVALUADO")}&" / nivel "&{lpg("330131961439","NIVEL")}&" / "&{lpg("330131961439","METODO")}',
             f'=IF(AND({lpg("330131961439","ID_EVALUADO")}=F4,{lpg("330131961439","CONTROLES")}=""),"PASA","FALLA")',
             f"={idk('1000516784')}"),
            ("T03", "Inconsistencia de grano (COE 330131351678)",
             "Queda en nivel C por GRANO DISTINTO",
             f'={lpg("330131351678","NIVEL")}&" / "&{lpg("330131351678","MOTIVO")}',
             f'=IF(AND({lpg("330131351678","NIVEL")}="C",ISNUMBER(SEARCH("GRANO DISTINTO",{lpg("330131351678","CONTROLES")}))),"PASA","FALLA")',
             "330131351678"),
            ("T04", "Varios contratos de misma contraparte y grano",
             "Ninguna LPG se imputa solo por CUIT + grano cuando hay varios candidatos",
             f'=COUNTIF({L.r("METODO")},"MULTIPLES_CANDIDATOS")&" LPG con varios candidatos; fuera de nivel C: "&COUNTIFS({L.r("METODO")},"MULTIPLES_CANDIDATOS",{L.r("NIVEL")},"<>C")',
             f'=IF(COUNTIFS({L.r("METODO")},"MULTIPLES_CANDIDATOS",{L.r("NIVEL")},"<>C")=0,"PASA","FALLA")', ""),
            ("T05", "Contratos con precio a fijar",
             "Ningun contrato 'a fijar' sin fijacion aprobada queda ACTIVO; siguen visibles en cartera",
             f'=COUNTIF({C.r("CONDICION_ORIGEN")},"a fijar")&" contratos a fijar; activos: "&COUNTIFS({C.r("CONDICION_ORIGEN")},"a fijar",{C.r("ESTADO_CONTRACTUAL")},"ACTIVO")',
             f'=IF(AND(COUNTIFS({C.r("CONDICION_ORIGEN")},"a fijar",{C.r("ESTADO_CONTRACTUAL")},"ACTIVO")=COUNTIFS({C.r("CONDICION_ORIGEN")},"a fijar",{C.r("TN_FIJADAS")},">0"),'
             f'COUNTIFS({C.r("ESTADO_CONTRACTUAL")},"PENDIENTE_FIJACION",{C.r("TN_OBLIGACION_ACTIVA")},">0")=0,COUNTIF({C.r("ESTADO_CONTRACTUAL")},"PENDIENTE_FIJACION")>0),"PASA","FALLA")', ""),
            ("T06", "Canje con valorizacion (Agro Bayer 876140738)",
             "No suma ingreso comercial; el valor se informa aparte",
             f'="Ingreso comercial: "&TEXT(SUMIFS({R.r("INGRESO_COMERCIAL_PROYECTADO_USD")},{R.r("ID_CONTRATO")},F3),"#,##0")&" USD / tipo "&XLOOKUP(F3,{C.r("ID_CONTRATO_INTERNO")},{C.r("TIPO")},"")',
             f'=IF(AND(SUMIFS({R.r("INGRESO_COMERCIAL_PROYECTADO_USD")},{R.r("ID_CONTRATO")},F3)=0,XLOOKUP(F3,{C.r("ID_CONTRATO_INTERNO")},{C.r("TIPO")},"")="CANJE"),"PASA","FALLA")', ""),
            ("T07", "Arrastre julio-agosto (simulacion abajo, misma regla que REPROGRAMACION_MENSUAL)",
             "Agosto recibe 500 tn de arrastre; septiembre 0; no cambia el mes original",
             '="Ago arrastre "&C22&" / Ago proyectado "&F22&" / Sep proyectado "&F23',
             '=IF(AND(C22=500,F22=500,F23=0,F21=1000),"PASA","FALLA")', ""),
            ("T08", "Venta spot sin contrato",
             "Se registra en OPERACIONES_PUNTUALES y se vincula por COE desde DECISIONES_LPG",
             f'=COUNTA({OP.r("ID_OPERACION")})&" operaciones spot; LPG imputadas a spot: "&COUNTIF({I.r("TIPO_DESTINO")},"SPOT")',
             f'=IF(COUNTA({OP.r("ID_OPERACION")})=0,"PENDIENTE DE DATOS",IF(COUNTIFS({OP.r("ALERTAS")},"*doble computo*")=0,"PASA","FALLA"))', ""),
            ("T09", "Ajustes LPG con COE ajustado",
             "Los ajustes no suman toneladas ni duplican el comprobante original",
             f'=COUNTIF({L.r("TIPO_LIQUIDACION")},"LPG_AJUSTE")&" ajustes; con kilos a revisar: "&COUNTIF({L.r("ESTADO_IMPUTACION")},"AJUSTE_CON_PESO_REVISAR")',
             f'=IF(SUMPRODUCT(COUNTIF({I.r("COE")},FILTER({L.r("COE")},{L.r("TIPO_LIQUIDACION")}="LPG_AJUSTE")))=0,"PASA","FALLA")', ""),
            ("T10", "Reimportacion / sincronizacion repetida",
             "Cada COE aparece una sola vez en LPG y en la parte automatica del libro de imputaciones",
             f'=COUNTA({L.r("COE")})&" COE / "&COUNTUNIQUE({L.r("COE")})&" unicos"',
             f'=IF(AND(COUNTA({L.r("COE")})=COUNTUNIQUE({L.r("COE")}),COUNTIF({I.r("ORIGEN")},"MOTOR")=COUNTUNIQUE(FILTER({I.r("COE")},{I.r("ORIGEN")}="MOTOR"))),"PASA","FALLA")', ""),
            ("T11", "Entrega sin peso real (30.000 kg de respaldo)",
             "Ningun movimiento PESO_NO_VERIFICADO suma toneladas",
             f'=COUNTIF({E.r("ESTADO_PESO")},"PESO_NO_VERIFICADO")&" movimientos sin peso verificado; con TN: "&COUNTIFS({E.r("ESTADO_PESO")},"PESO_NO_VERIFICADO",{E.r("TN_VALIDAS")},">0")',
             f'=IF(COUNTIFS({E.r("ESTADO_PESO")},"PESO_NO_VERIFICADO",{E.r("TN_VALIDAS")},">0")=0,"PASA","FALLA")', ""),
            ("T12", "Entregas mayores a lo pactado",
             "Todo excedente queda alertado en el contrato, sin ajustar cifras",
             f'=COUNTIF({C.r("TN_EXCEDENTE")},">0")&" contratos con excedente"',
             f'=IF(COUNTIF({C.r("TN_EXCEDENTE")},">0")=COUNTIFS({C.r("TN_EXCEDENTE")},">0",{C.r("ALERTAS")},"*EXCEDENTE*"),"PASA","FALLA")', ""),
        ]
        for k, fila in enumerate(casos):
            r = 3 + k
            for i, v in enumerate(fila, start=1):
                c = ws.cell(r, i, v)
                c.font = Font(name=FONT, size=10)
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.conditional_formatting.add("E3:E14", CellIsRule(operator="equal", formula=['"PASA"'], fill=PatternFill("solid", fgColor="D9EAD3")))
        ws.conditional_formatting.add("E3:E14", CellIsRule(operator="equal", formula=['"FALLA"'], fill=PatternFill("solid", fgColor="F4CCCC")))
        # Simulacion T07
        ws["A17"] = "Simulacion T07: contrato activo de 1.000 tn de soja, mes original julio; corte en agosto (entradas en azul)"
        ws["A17"].font = Font(name=FONT, size=10, bold=True)
        ws["A18"], ws["B18"] = "Obligacion activa (tn)", 1000
        ws["C18"], ws["D18"] = "Mes de corte", date(2026, 8, 1)
        ws["D18"].number_format = "yyyy-mm"
        for c in ("B18", "D18"):
            ws[c].font = Font(name=FONT, size=10, color=COLOR_INPUT)
        heads = ["MES", "ENTREGADAS MES", "ARRASTRE RECIBIDO", "PEND. INICIO", "PEND. FIN", "PROYECTADA"]
        for i, h in enumerate(heads, start=1):
            c = ws.cell(20, i, h)
            c.font = Font(name=FONT, size=9, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="44546A")
        entregas = [500, 500, 0, 0]
        for k in range(4):
            r = 21 + k
            ws.cell(r, 1, date(2026, 7 + k, 1)).number_format = "yyyy-mm"
            ws.cell(r, 2, entregas[k]).font = Font(name=FONT, size=10, color=COLOR_INPUT)
            # mismas formulas que REPROGRAMACION_MENSUAL (mes base = A21)
            ws.cell(r, 4, f"=IF(A{r}<$A$21,0,MAX(0,$B$18-SUM($B$21:B{r})+B{r}))")
            ws.cell(r, 3, f"=IF(A{r}>$A$21,D{r},0)")
            ws.cell(r, 5, f"=IF(A{r}<$A$21,0,MAX(0,$B$18-SUM($B$21:B{r})))")
            ws.cell(r, 6, f"=IF(A{r}<$D$18,D{r},IF(A{r}=MAX($A$21,$D$18),D{r},0))")
        for w, col in zip([10, 40, 50, 44, 18, 16], "ABCDEF"):
            ws.column_dimensions[col].width = w

    # HISTORIAL / AUDITORIA ---------------------------------------------------
    def h_historial(self):
        ws = self.wb.create_sheet("HIST_PROYECCION")
        heads = ["VERSION", "FECHA_CORTE", "FECHA_GUARDADO", "USUARIO"] + REP.columnas
        for i, h in enumerate(heads, start=1):
            c = ws.cell(1, i, h)
            c.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
        ws.freeze_panes = "A2"
        self.nota(ws, "Cortes congelados de REPROGRAMACION_MENSUAL (valores). Los graba el Apps Script 'Guardar corte de proyeccion'. "
                            "Permite comparar plan original, proyeccion de cada corte y ejecucion real.")

    def h_auditoria(self):
        ws = self.wb.create_sheet("AUDITORIA")
        heads = ["FECHA_HORA", "USUARIO", "HOJA", "CELDA", "ID_REGISTRO", "ACCION", "VALOR_ANTERIOR", "VALOR_NUEVO", "MOTIVO", "ORIGEN"]
        for i, h in enumerate(heads, start=1):
            c = ws.cell(1, i, h)
            c.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
        c = ws.cell(2, 1, date(2026, 11, 4))
        c.number_format = "yyyy-mm-dd"
        for i, v in enumerate(["CARGA_INICIAL", "(todas)", "", "", "CREACION", "", "",
                               "Libro creado desde copias de las fuentes del 2026-11-03", "afip_arca_sync.integracion_contratos"], start=2):
            if v:
                ws.cell(2, i, v).font = Font(name=FONT, size=10, color=COLOR_INPUT)
        ws.freeze_panes = "A2"
        self.nota(ws, "Bitacora de ediciones en tablas mantenidas por personas. La completa el Apps Script (activador al editar).")

    def h_stg(self):
        ws = self.wb.create_sheet(CP.nombre)
        self.encabezado(ws, CP)
        c = ws.cell(2, 1, f'=LET(v_a,IMPORTRANGE(P_ID_CPE,"CP!A2:A"),v_q,IMPORTRANGE(P_ID_CPE,"CP!Q2:Q"),'
                           f'IFERROR(HSTACK(MAP(v_a,LAMBDA(x_v,{TXT("x_v")})),v_q),""))')
        c.font = Font(name=FONT, size=10, color=COLOR_ENLACE_EXTERNO)
        self.nota(ws, "Fuente: cpe_lpg_lsg_macondo_auto!CP (CTG y PESO_NETO_DESCARGA) via IMPORTRANGE. Staging de solo lectura.")
        self.reservar_filas(ws, CP.filas)
        ws.column_dimensions["A"].width = 16
        ws.column_dimensions["B"].width = 18
        self.fuente(f"{CP.nombre}!A1:B", "cpe_lpg_lsg_macondo_auto", "Hoja CP (A y Q)", "IMPORTRANGE en vivo",
                    'IMPORTRANGE(P_ID_CPE,"CP!A2:A") y "CP!Q2:Q"', "", "Cada recalculo", "", "CTG como texto", "")
        ws = self.wb.create_sheet(LQ.nombre)
        self.encabezado(ws, LQ)
        c = ws.cell(2, 1, f'=LET(v_q,IMPORTRANGE(P_ID_CEREALES,"LIQ.2024!B2:G"),v_f,FILTER(v_q,INDEX(v_q,,4)<>""),'
                           f'HSTACK(MAP(INDEX(v_f,,4),LAMBDA(x_v,{TXT("x_v")})),INDEX(v_f,,6),INDEX(v_f,,2),INDEX(v_f,,3),INDEX(v_f,,1)))')
        c.font = Font(name=FONT, size=10, color=COLOR_ENLACE_EXTERNO)
        self.nota(ws, "Fuente: CEREALES MACONDO!LIQ.2024 (imputacion historica de ADMI-INF: COE -> N° DE CONTRATO) via IMPORTRANGE.")
        self.reservar_filas(ws, LQ.filas)
        for col, w in zip("ABCDE", [16, 22, 24, 12, 12]):
            ws.column_dimensions[col].width = w
        self.formato_cols(ws, LQ, ["FECHA"], "yyyy-mm-dd", 1200)
        self.fuente(f"{LQ.nombre}!A1:E", "CEREALES MACONDO", "Hoja LIQ.2024 (B:G)", "IMPORTRANGE en vivo",
                    'IMPORTRANGE(P_ID_CEREALES,"LIQ.2024!B2:G")', "", "Cada recalculo", "", "COE como texto", "")

    def h_fuentes(self):
        ws = self.wb.create_sheet("FUENTES_DE_DATOS")
        heads = ["ESCRITO EN", "FUENTE", "OBJETO", "OBTENIDO POR", "CONSULTA O PEDIDO", "PARAMETROS", "FECHA",
                 "FILAS", "CAMBIOS POSTERIORES", "NOTAS"]
        for i, h in enumerate(heads, start=1):
            c = ws.cell(1, i, h)
            c.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
            c.fill = PatternFill("solid", fgColor=AZUL_ENCABEZADO)
        extra = [
            [f"{AL.nombre}!A1:H{len(self.s.alias)+1}", "Planillas internas + padron_cuit (ARCA)", "Nombres de contraparte",
             "Analisis de la carga inicial (Python, afip_arca_sync.integracion_contratos.semillas)",
             "Alias propuestos; aprobados por regla solo los iguales a la razon social del padron", "", "2026-11-03",
             len(self.s.alias), "", ""],
            [f"{MC.nombre}!A1:E{len(self.s.contrapartes)+1}", "cpe_lpg_lsg_macondo_auto", "padron_cuit", "Exportacion .xlsx (lectura)",
             "Razon social y CUIT de contrapartes usadas", "", "2026-11-03", len(self.s.contrapartes), "", ""],
            [f"{GR.nombre}!A1:D{len(self.s.granos)+1}", "cpe_lpg_lsg_macondo_auto + planillas internas", "dic_granos y nombres de grano",
             "Exportacion .xlsx (lectura)", "Nombre interno -> codigo ARCA", "", "2026-11-03", len(self.s.granos), "", ""],
        ]
        for r, fila in enumerate(self.fuentes + extra, start=2):
            for i, v in enumerate(fila, start=1):
                ws.cell(r, i, v).font = Font(name=FONT, size=10)
        for col, w in zip("ABCDEFGHIJ", [30, 30, 34, 26, 44, 26, 12, 8, 44, 20]):
            ws.column_dimensions[col].width = w
        ws.freeze_panes = "A2"


def construir_xlsx(s: Semillas) -> bytes:
    """Devuelve el .xlsx comprimido (sin tema, para que la subida a Drive sea liviana)."""

    wb = Libro(s).construir()
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    zin = zipfile.ZipFile(bio)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for nombre in zin.namelist():
            if nombre in ("xl/theme/theme1.xml", "docProps/app.xml", "docProps/core.xml"):
                continue
            datos = zin.read(nombre)
            if nombre == "xl/_rels/workbook.xml.rels":
                datos = re.sub(rb'<Relationship[^>]*theme1\.xml"/>', b"", datos)
            if nombre == "[Content_Types].xml":
                datos = re.sub(rb'<Override[^>]*(theme1|app|core)\.xml"[^>]*/>', b"", datos)
            if nombre == "_rels/.rels":
                datos = re.sub(rb"<Relationship[^>]*docProps/[^>]*/>", b"", datos)
            zout.writestr(nombre, datos)
    return out.getvalue()
