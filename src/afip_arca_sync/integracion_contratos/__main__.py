"""Regenera el instalador Apps Script y el diagnostico a partir de exportaciones .xlsx de las fuentes.

Uso:
    python -m afip_arca_sync.integracion_contratos \\
        --cereales CEREALES.xlsx --contratos26 CONTRATOS2026.xlsx --cpe cpe_lpg.xlsx \\
        --salida docs/integracion_contratos

Las exportaciones se obtienen desde Google Sheets (Archivo > Descargar > .xlsx). Las fuentes no se modifican.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import diagnostico
from .instalador import generar_instalador
from .semillas import construir_semillas


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cereales", required=True)
    p.add_argument("--contratos26", required=True)
    p.add_argument("--cpe", required=True)
    p.add_argument("--salida", default="docs/integracion_contratos")
    a = p.parse_args(argv)

    salida = Path(a.salida)
    (salida / "apps_script").mkdir(parents=True, exist_ok=True)
    s = construir_semillas(a.cereales, a.contratos26, a.cpe)
    (salida / "apps_script" / "Instalador.gs").write_text(generar_instalador(s), encoding="utf-8")

    res = diagnostico.correr(a.cereales, a.cpe, s)
    publico = {k: v for k, v in res.items() if not k.startswith("_") and not k.startswith("tn_por_contrato")}
    (salida / "diagnostico.json").write_text(json.dumps(publico, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(publico, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
