"""Interfaz de linea de comandos unificada.

Reemplaza el `main()`/argparse disperso en varios modulos viejos
(`src/sync_engine.py`, `src/afip_wsn.py`, `src/wsaa.py`, `src/sheets.py`) por
un unico punto de entrada `afip-arca-sync <comando> --profile <slug> ...`,
usado tanto por ejecucion manual, por la UI (que lo invoca como subproceso)
como por el programador de tareas del sistema operativo.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from typing import Optional

from afip_arca_sync.config.profile import Profile, ProfileStore
from afip_arca_sync.orchestration.logging_setup import setup_logging

logger = logging.getLogger(__name__)


# Permite elegir la hoja destino desde el programador de tareas sin tocar el
# perfil (ej. AFIP_ARCA_SYNC_SHEET_TARGET=test). `--sheet-target` tiene prioridad.
SHEET_TARGET_ENV = "AFIP_ARCA_SYNC_SHEET_TARGET"


def _load_profile(slug: str, sheet_target: Optional[str] = None) -> Profile:
    store = ProfileStore()
    try:
        profile = store.load(slug)
    except FileNotFoundError:
        available = ", ".join(store.list_slugs()) or "(ninguno)"
        print(f"No existe el perfil '{slug}'. Perfiles disponibles: {available}", file=sys.stderr)
        raise SystemExit(2)

    target = sheet_target or os.getenv(SHEET_TARGET_ENV, "").strip().lower()
    if target:
        profile.sheet_target = target

    setup_logging(profile.logs_dir, log_level="INFO")

    if profile.sheet_target != "prod":
        logger.info("Hoja de Google destino: %s", profile.sheet_target.upper())

    return profile


def _print_result(result) -> None:
    if result is None:
        print("Sin resultado (sin datos nuevos para sincronizar).")
        return
    print(
        f"Insertados={result.inserted} Actualizados={result.updated} "
        f"Sin cambios={result.unchanged} Errores={result.errors}"
    )


def cmd_profile_list(args: argparse.Namespace) -> None:
    store = ProfileStore()
    profiles = store.list_profiles()

    if not profiles:
        print("No hay perfiles configurados todavia. Cree uno desde la UI (afip-arca-sync ui).")
        return

    for profile in profiles:
        estado = "OK" if profile.is_valid() else "INCOMPLETO"
        print(f"- {profile.slug} ({profile.name}) [{estado}] CUIT={profile.afip_cuit}")


def cmd_check_credentials(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    errors = profile.validation_errors()

    if errors:
        print("Perfil incompleto:")
        for error in errors:
            print(f"  - {error}")
        raise SystemExit(1)

    from afip_arca_sync.afip.wsn_client import build_wsaa_client

    wsaa = build_wsaa_client(profile)
    wsaa.offline_sign_test(service="wscpe")

    print("Credenciales AFIP y Google Sheets encontradas y firma OpenSSL verificada correctamente.")


def cmd_setup_sheet(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.sheets.client import build_sheets_client

    sheets = build_sheets_client(profile)
    sheets.setup_operational_workbook(profile.sheet_names)
    print("Estructura del Google Sheet inicializada/verificada correctamente.")


def cmd_sync_cpe_auto(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cpe_steps

    sync_params = profile.sync_params
    result = cpe_steps.run_sync_cpe_auto(
        profile,
        tipo_cpe=args.tipo_cpe if args.tipo_cpe is not None else sync_params.get("tipo_cpe"),
        sucursal=args.sucursal if args.sucursal is not None else sync_params.get("sucursal"),
        margen_reproceso=args.margen_reproceso,
        active_states=args.estados.split(",") if args.estados else None,
        max_rango_auto=args.max_rango_auto,
    )
    _print_result(result)


def cmd_sync_cpe_automotor(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cpe_steps

    result = cpe_steps.run_sync_cpe_automotor(
        profile, tipo_cpe=args.tipo_cpe, sucursal=args.sucursal, nro_orden=args.nro_orden, nro_ctg=args.nro_ctg,
    )
    _print_result(result)


def cmd_sync_cpe_rango(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cpe_steps

    result = cpe_steps.run_sync_cpe_rango(
        profile, tipo_cpe=args.tipo_cpe, sucursal=args.sucursal,
        desde_nro_orden=args.desde, hasta_nro_orden=args.hasta,
    )
    _print_result(result)


def cmd_update_cpe_lector(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cpe_steps

    cpe_steps.run_update_cpe_lector(profile)
    print("cpe_lector actualizado.")


def cmd_sync_dic_granos(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cpe_steps

    cpe_steps.run_sync_dic_granos(profile)
    print("dic_granos actualizado.")


def cmd_sync_dic_localidades(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cpe_steps

    cpe_steps.run_sync_dic_localidades(profile, cod_provincia=args.cod_provincia)
    print("dic_localidades actualizado.")


def cmd_sync_padron_from_cp(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import padron_steps

    _print_result(padron_steps.run_sync_padron_cuit_from_cp(profile))


def cmd_sync_padron_from_lpg(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import padron_steps

    _print_result(padron_steps.run_sync_padron_cuit_from_lpg(profile))


def cmd_consultar_padron(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import padron_steps

    result = padron_steps.run_consultar_padron_cuit(profile, cuit=args.cuit)
    print(result)


def cmd_sync_lpg_coe(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import lpg_steps

    _print_result(lpg_steps.run_sync_lpg_coe(profile, coe=args.coe))


def cmd_sync_lsg_coe(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import lpg_steps

    _print_result(lpg_steps.run_sync_lsg_coe(profile, coe=args.coe))


def cmd_sync_lpg_html(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import lpg_steps

    _print_result(lpg_steps.run_sync_lpg_html(profile, html_path=args.html_path))


def cmd_sync_lpg_web(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import lpg_steps

    result = lpg_steps.run_sync_lpg_web(
        profile, fecha_desde=args.fecha_desde, fecha_hasta=args.fecha_hasta,
        coe=args.coe or "", cuit_emisor=args.cuit_emisor or "", headless=args.headless,
    )
    _print_result(result)


def cmd_sync_lpg_web_auto(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import lpg_steps

    result = lpg_steps.run_sync_lpg_web_auto(profile, dias_atras=args.dias_atras, headless=args.headless)
    _print_result(result)


def cmd_update_lpg_lector(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import lpg_steps

    lpg_steps.run_update_lpg_lector(profile)
    print("LPG_LECTOR actualizado.")


def cmd_sync_cert_auto(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cert_steps

    granos = [g.strip() for g in args.granos.split(",") if g.strip()] if args.granos else None
    result = cert_steps.run_sync_cert_auto(
        profile, fecha_desde=args.fecha_desde, granos=granos, max_consultas=args.max_consultas,
    )
    _print_result(result)


def cmd_sync_cert_coe(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cert_steps

    _print_result(cert_steps.run_sync_cert_coe(profile, coes=args.coe))


def cmd_sync_dic_codigos(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cert_steps

    cert_steps.run_sync_dic_codigos(profile)
    print("dic_codigos actualizado.")


def cmd_sync_padron_from_cert(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import padron_steps

    _print_result(padron_steps.run_sync_padron_cuit_from_cert(profile))


def cmd_update_cert_lector(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cert_steps

    cert_steps.run_update_cert_lector(profile)
    print("CERT_LECTOR actualizado.")


def cmd_update_trazabilidad(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cert_steps

    cert_steps.run_update_trazabilidad(profile)
    print("TRAZABILIDAD actualizada.")


def cmd_inspect_cert_raw(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration import cert_steps

    path = cert_steps.run_inspect_cert_raw(profile, limit=args.limit)
    print(f"Diagnostico de certificados generado: {path}")


def cmd_copy_sheets(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.sheets.migration import MigrationError, copy_roles

    roles = [r.strip() for r in args.roles.split(",") if r.strip()] if args.roles else None

    try:
        results = copy_roles(profile, source=args.source, dest=args.dest, roles=roles, confirm=args.confirm)
    except MigrationError as exc:
        print(f"No se copio nada: {exc}", file=sys.stderr)
        raise SystemExit(1)

    for result in results:
        print(f"- {result.dest_sheet}: {result.rows} filas ({args.source} -> {args.dest})")


def cmd_run_all(args: argparse.Namespace) -> None:
    profile = _load_profile(args.profile, args.sheet_target)
    from afip_arca_sync.orchestration.runner import run_all

    summary = run_all(profile, headless_lpg=args.headless)

    if summary.skipped_outside_hours:
        print("Corrida omitida: fuera de la ventana operativa configurada en el perfil.")
        return

    for step in summary.steps:
        estado = "OK" if step.ok else "ERROR"
        print(f"[{estado}] {step.name} (intentos={step.attempts})" + (f" -> {step.error}" if step.error else ""))

    raise SystemExit(0 if summary.ok else 1)


def cmd_ui(args: argparse.Namespace) -> None:
    from afip_arca_sync.ui.app import main as ui_main

    ui_main()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="afip-arca-sync", description="Sincronizacion AFIP/ARCA -> Google Sheets")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler, help_text: str, needs_profile: bool = True):
        sub = subparsers.add_parser(name, help=help_text)
        if needs_profile:
            sub.add_argument("--profile", required=True, help="Slug del perfil a usar (ver 'profile-list').")
            sub.add_argument(
                "--sheet-target", choices=["prod", "test"], default=None,
                help="Hoja de Google destino: prod (default del perfil) o test (hoja de prueba).",
            )
        sub.set_defaults(handler=handler)
        return sub

    add("ui", cmd_ui, "Abre la interfaz grafica de configuracion.", needs_profile=False)
    add("profile-list", cmd_profile_list, "Lista los perfiles configurados.", needs_profile=False)
    add("check-credentials", cmd_check_credentials, "Valida las credenciales de un perfil.")
    add("setup-sheet", cmd_setup_sheet, "Crea/verifica la estructura del Google Sheet del perfil.")

    sub = add("sync-cpe-auto", cmd_sync_cpe_auto, "Sincroniza CPE automaticamente por rango correlativo.")
    sub.add_argument("--tipo-cpe", type=int)
    sub.add_argument("--sucursal", type=int)
    sub.add_argument("--margen-reproceso", type=int, default=None)
    sub.add_argument("--max-rango-auto", type=int, default=None)
    sub.add_argument("--estados", help="Lista separada por comas, ej. AC,CF,CO")

    sub = add("sync-cpe-automotor", cmd_sync_cpe_automotor, "Sincroniza una CPE puntual.")
    sub.add_argument("--tipo-cpe", type=int, required=True)
    sub.add_argument("--sucursal", type=int, required=True)
    sub.add_argument("--nro-orden", type=int, required=True)
    sub.add_argument("--nro-ctg", type=int, default=None)

    sub = add("sync-cpe-rango", cmd_sync_cpe_rango, "Sincroniza CPE por rango de nroOrden.")
    sub.add_argument("--tipo-cpe", type=int, required=True)
    sub.add_argument("--sucursal", type=int, required=True)
    sub.add_argument("--desde", type=int, required=True)
    sub.add_argument("--hasta", type=int, required=True)

    add("update-cpe-lector", cmd_update_cpe_lector, "Reconstruye la hoja cpe_lector desde CP.")
    add("sync-dic-granos", cmd_sync_dic_granos, "Sincroniza el diccionario de granos desde AFIP.")

    sub = add("sync-dic-localidades", cmd_sync_dic_localidades, "Sincroniza el diccionario de localidades desde AFIP.")
    sub.add_argument("--cod-provincia", type=int, default=None)

    add("sync-padron-from-cp", cmd_sync_padron_from_cp, "Sincroniza padron_cuit con CUIT detectados en CP.")
    add("sync-padron-from-lpg", cmd_sync_padron_from_lpg, "Sincroniza padron_cuit con CUIT detectados en LPG.")

    sub = add("consultar-padron", cmd_consultar_padron, "Consulta una CUIT puntual en el padron de AFIP.")
    sub.add_argument("--cuit", required=True)

    sub = add("sync-lpg-coe", cmd_sync_lpg_coe, "Sincroniza una LPG puntual por COE.")
    sub.add_argument("--coe", type=int, required=True)

    sub = add("sync-lsg-coe", cmd_sync_lsg_coe, "Sincroniza una LSG puntual por COE.")
    sub.add_argument("--coe", type=int, required=True)

    sub = add("sync-lpg-html", cmd_sync_lpg_html, "Sincroniza LPG desde un HTML ya descargado de ARCA.")
    sub.add_argument("--html-path", required=True)

    sub = add("sync-lpg-web", cmd_sync_lpg_web, "Login/consulta en ARCA (Playwright) y sincroniza el resultado.")
    sub.add_argument("--fecha-desde", required=True, help="Formato dd/mm/yyyy")
    sub.add_argument("--fecha-hasta", required=True, help="Formato dd/mm/yyyy")
    sub.add_argument("--coe", default="")
    sub.add_argument("--cuit-emisor", default="")
    sub.add_argument("--headless", action="store_true")

    sub = add("sync-lpg-web-auto", cmd_sync_lpg_web_auto, "Igual a sync-lpg-web, con rango de fechas automatico.")
    sub.add_argument("--dias-atras", type=int, default=None)
    sub.add_argument("--headless", action="store_true")

    add("update-lpg-lector", cmd_update_lpg_lector, "Reconstruye la hoja LPG_LECTOR desde LPG.")

    sub = add("sync-cert-auto", cmd_sync_cert_auto, "Descubre y sincroniza todos los certificados de granos (WSLPG).")
    sub.add_argument("--fecha-desde", default=None, help="dd/mm/yyyy. Default: parametro del perfil o ultimas campanias + CERT + CP.")
    sub.add_argument("--granos", default=None, help="Codigos de grano separados por coma. Default: todos.")
    sub.add_argument("--max-consultas", type=int, default=None)

    sub = add("sync-cert-coe", cmd_sync_cert_coe, "Sincroniza uno o mas certificados puntuales por COE.")
    sub.add_argument("--coe", type=int, required=True, action="append", help="Repetible: --coe 1 --coe 2")

    add("sync-dic-codigos", cmd_sync_dic_codigos, "Sincroniza dic_codigos (tablas fijas + WSLPG).")
    add("sync-padron-from-cert", cmd_sync_padron_from_cert, "Sincroniza padron_cuit con CUIT detectados en CERT.")
    add("update-cert-lector", cmd_update_cert_lector, "Reconstruye la hoja CERT_LECTOR desde CERT.")
    add("update-trazabilidad", cmd_update_trazabilidad, "Reconstruye la hoja TRAZABILIDAD (CP + CERT + LPG).")

    sub = add("inspect-cert-raw", cmd_inspect_cert_raw, "Diagnostico de certificados contra AFIP real (Fase 0).")
    sub.add_argument("--limit", type=int, default=3)

    sub = add("copy-sheets", cmd_copy_sheets, "Copia tabs entre la hoja de produccion y la de test.")
    sub.add_argument("--from", dest="source", choices=["prod", "test"], required=True)
    sub.add_argument("--to", dest="dest", choices=["prod", "test"], required=True)
    sub.add_argument("--roles", default=None, help="Roles separados por coma (ej. cert,cert_lector). Default segun direccion.")
    sub.add_argument("--confirm", action="store_true", help="Obligatorio para escribir en la hoja de produccion.")

    sub = add("run-all", cmd_run_all, "Corre la secuencia completa (CPE, padron, LPG, certificados, TRAZABILIDAD).")
    sub.add_argument("--headless", action="store_true", default=True)
    sub.add_argument("--no-headless", dest="headless", action="store_false")

    return parser


def main(argv: Optional[list] = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
