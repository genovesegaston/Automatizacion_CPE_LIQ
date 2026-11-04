"""Genera el instalador Apps Script del libro de integracion.

El libro se describe una sola vez (``libro.Libro``, con openpyxl). Este modulo
lo traduce a una especificacion JSON y la incrusta en ``Instalador.gs``, un
script generico que, ejecutado desde el Google Sheet destino, crea las hojas,
escribe datos y formulas, define los rangos con nombre, formatos,
validaciones y formatos condicionales. Asi la instalacion es reproducible y
no depende de subir archivos.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List

from openpyxl.formatting.rule import Rule
from openpyxl.utils import get_column_letter, range_boundaries

from . import VERSION_REGLAS
from .libro import Libro
from .semillas import Semillas

PLANTILLA = Path(__file__).with_name("instalador_plantilla.gs")


def _color(c) -> str:
    if c is None:
        return ""
    rgb = getattr(c, "rgb", None)
    if not isinstance(rgb, str) or len(rgb) < 6 or rgb in ("00000000",):
        return ""
    return "#" + rgb[-6:]


def _valor(v: Any) -> Any:
    if isinstance(v, datetime):
        return {"d": v.strftime("%Y-%m-%d")}
    if isinstance(v, date):
        return {"d": v.isoformat()}
    return v


def especificacion(s: Semillas) -> Dict[str, Any]:
    wb = Libro(s).construir()
    estilos: List[str] = []
    indice: Dict[str, int] = {}

    def estilo(clave: Dict[str, Any]) -> int:
        k = json.dumps(clave, sort_keys=True)
        if k not in indice:
            indice[k] = len(estilos)
            estilos.append(clave)
        return indice[k]

    hojas = []
    for ws in wb.worksheets:
        celdas = []
        filas_max = ws.max_row
        cols_max = ws.max_column
        for row in ws.iter_rows():
            for c in row:
                if c.value is None and not c.has_style:
                    continue
                st: Dict[str, Any] = {}
                f = c.font
                if f is not None:
                    if f.bold:
                        st["b"] = 1
                    if f.italic:
                        st["i"] = 1
                    col = _color(f.color)
                    if col and col.upper() != "#000000":
                        st["fc"] = col
                    if f.sz and float(f.sz) not in (10, 11):
                        st["sz"] = float(f.sz)
                if c.fill is not None and c.fill.fill_type == "solid":
                    bg = _color(c.fill.fgColor)
                    if bg:
                        st["bg"] = bg
                if c.alignment is not None:
                    if c.alignment.wrap_text:
                        st["w"] = 1
                    if c.alignment.horizontal == "center":
                        st["ha"] = "center"
                    if c.alignment.vertical in ("center", "top"):
                        st["va"] = "middle" if c.alignment.vertical == "center" else "top"
                if c.number_format and c.number_format != "General":
                    st["nf"] = c.number_format
                if c.value is None and (not st or c.row > 60):
                    continue
                item = [c.row, c.column]
                item.append(_valor(c.value) if c.value is not None else None)
                if st:
                    item.append(estilo(st))
                celdas.append(item)
        anchos = {}
        formatos_col = {}
        for letra, dim in ws.column_dimensions.items():
            if dim.width:
                anchos[letra] = round(float(dim.width) * 7 + 5)
            nf = getattr(dim, "number_format", None)
            if nf and nf != "General":
                formatos_col[letra] = nf
        validaciones = []
        for dv in ws.data_validations.dataValidation:
            opciones = (dv.formula1 or "").strip('"').split(",")
            for rango in str(dv.sqref).split():
                validaciones.append({"r": rango, "v": opciones})
        condicionales = []
        for rango, reglas in ws.conditional_formatting._cf_rules.items():
            for regla in reglas:
                if isinstance(regla, Rule) and regla.operator == "equal" and regla.formula:
                    bg = ""
                    if regla.dxf and regla.dxf.fill is not None:
                        bg = _color(regla.dxf.fill.fgColor) or _color(regla.dxf.fill.bgColor)
                    condicionales.append({"r": str(rango.sqref), "eq": regla.formula[0].strip('"'), "bg": bg})
        congelar = None
        if ws.freeze_panes:
            mc, mr, _, _ = range_boundaries(ws.freeze_panes + ":" + ws.freeze_panes)
            congelar = [mr - 1, mc - 1]
        alturas = {str(k): v.height for k, v in ws.row_dimensions.items() if v.height}
        hojas.append(
            dict(
                nombre=ws.title,
                filas=max(filas_max, 50),
                columnas=max(cols_max, 10),
                celdas=celdas,
                anchos=anchos,
                formatosCol=formatos_col,
                validaciones=validaciones,
                condicionales=condicionales,
                congelar=congelar,
                alturas=alturas,
            )
        )
    nombres = {n: d.attr_text for n, d in wb.defined_names.items()}
    return dict(version=VERSION_REGLAS, estilos=estilos, hojas=hojas, nombres=nombres)


def generar_instalador(s: Semillas) -> str:
    spec = especificacion(s)
    datos = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
    plantilla = PLANTILLA.read_text(encoding="utf-8")
    return plantilla.replace("/*__SPEC__*/null", datos).replace("__VERSION__", VERSION_REGLAS)


__all__ = ["especificacion", "generar_instalador", "get_column_letter"]
