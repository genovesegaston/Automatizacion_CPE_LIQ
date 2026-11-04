"""Integracion de contratos, entregas, liquidaciones LPG y proyeccion comercial.

El modulo genera (y documenta) el libro de Google Sheets
"INTEGRACION CONTRATOS LPG MACONDO". La logica de negocio vive en el libro
como formulas; aca se replica en Python (``motor``) para poder probarla con
datos reales y casos de regresion antes de cada cambio de reglas.

Las fuentes (CEREALES MACONDO, CONTRATOS 2026 MACONDO y
cpe_lpg_lsg_macondo_auto) se leen siempre en modo solo lectura.
"""

VERSION_REGLAS = "R1.0-2026-11"
