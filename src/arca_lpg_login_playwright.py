"""
Automatizacion ARCA LPG con login por CUIT y clave fiscal usando Playwright.

Objetivo:
1. Abrir navegador real.
2. Ingresar CUIT y clave fiscal.
3. Permitir intervencion manual si ARCA solicita validaciones adicionales.
4. Esperar que el usuario llegue a la pantalla "Consulta Liquidaciones Recibidas".
5. Ejecutar consulta por rango de fechas.
6. Guardar HTML para parser/sync.

No guardar usuario ni clave en codigo.
No subir secrets/ ni perfiles de navegador a GitHub.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional
import getpass
import os
import time

from playwright.sync_api import (
    sync_playwright,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)


LOGIN_URL = "https://auth.afip.gob.ar/contribuyente_/login.xhtml"
LPG_RECIBIDAS_URL_FRAGMENT = "/lpg/jsp/buscarLiquidacionesPendientes.do"


class ArcaLoginLpgError(Exception):
    pass


def ensure_dir(path: str | Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_html(html: str, output_path: str | Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8", errors="replace")
    return output_path


def get_env_or_prompt(name: str, prompt_text: str, secret: bool = False) -> str:
    value = os.getenv(name, "").strip()

    if value:
        return value

    if secret:
        return getpass.getpass(prompt_text)

    return input(prompt_text).strip()


def first_existing_locator(page: Page, selectors: list[str]):
    """
    Devuelve el primer locator existente según una lista de selectores.
    """

    for selector in selectors:
        locator = page.locator(selector)
        try:
            if locator.count() > 0:
                return locator.first
        except Exception:
            continue

    return None


def fill_first_available(page: Page, selectors: list[str], value: str, field_name: str) -> None:
    locator = first_existing_locator(page, selectors)

    if locator is None:
        raise ArcaLoginLpgError(f"No se encontró el campo: {field_name}")

    locator.fill(value)


def click_first_available(page: Page, selectors: list[str], button_name: str) -> None:
    locator = first_existing_locator(page, selectors)

    if locator is None:
        raise ArcaLoginLpgError(f"No se encontró el botón: {button_name}")

    locator.click()


def login_arca(page: Page, cuit: str, clave: str) -> None:
    """
    Login básico ARCA.

    El flujo puede cambiar según validaciones de ARCA.
    Si aparece CAPTCHA, 2FA, selector de representado o menú intermedio,
    el usuario debe resolverlo manualmente en el navegador abierto.
    """

    print("Abriendo login ARCA...")
    page.goto(LOGIN_URL, wait_until="load", timeout=60000)

    print("Ingresando CUIT...")
    fill_first_available(
        page,
        selectors=[
            'input[name="F1:username"]',
            'input[name="username"]',
            'input[id="F1:username"]',
            'input[id="username"]',
            'input[type="text"]',
        ],
        value=cuit,
        field_name="CUIT",
    )

    click_first_available(
        page,
        selectors=[
            'input[name="F1:btnSiguiente"]',
            'input[value="Siguiente"]',
            'button:has-text("Siguiente")',
            'input[type="submit"]',
            'button[type="submit"]',
        ],
        button_name="Siguiente",
    )

    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PlaywrightTimeoutError:
        page.wait_for_timeout(3000)

    print("Ingresando clave fiscal...")
    fill_first_available(
        page,
        selectors=[
            'input[name="F1:password"]',
            'input[name="password"]',
            'input[id="F1:password"]',
            'input[id="password"]',
            'input[type="password"]',
        ],
        value=clave,
        field_name="Clave fiscal",
    )

    click_first_available(
        page,
        selectors=[
            'input[name="F1:btnIngresar"]',
            'input[value="Ingresar"]',
            'button:has-text("Ingresar")',
            'input[type="submit"]',
            'button[type="submit"]',
        ],
        button_name="Ingresar",
    )

    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except PlaywrightTimeoutError:
        page.wait_for_timeout(5000)

    print("Login enviado correctamente.")
    print("Si ARCA solicita validación adicional, selector de representado o navegación al servicio LPG, completarlo manualmente.")


def wait_until_lpg_recibidas(context, timeout_seconds: int = 300) -> Page:
    """
    Espera hasta que alguna pagina/pestaña del navegador llegue realmente a:
    LPG -> Liquidacion Primaria de Granos -> Consulta Liquidaciones Recibidas.

    Validacion estricta:
    - Debe existir el input name="fechaStr".
    - Debe existir el input name="fechaHastaStr".
    - Debe existir el boton "Consultar Por Criterio".

    Devuelve la pagina correcta para continuar la consulta.
    """

    print("")
    print("Navegue manualmente hasta:")
    print("LPG -> Liquidación Primaria de Granos -> Consulta Liquidaciones Recibidas")
    print("Si ARCA abre una nueva ventana o pestaña, no hay problema.")
    print("El script continuará cuando detecte el formulario con Fecha Desde / Fecha Hasta.")
    print("Tiempo máximo de espera:", timeout_seconds, "segundos")

    start = time.time()

    while time.time() - start < timeout_seconds:
        for page in context.pages:
            try:
                current_url = page.url.lower()
                html_lower = page.content().lower()

                has_fecha_desde = page.locator('input[name="fechaStr"]').count() > 0
                has_fecha_hasta = page.locator('input[name="fechaHastaStr"]').count() > 0
                has_button = page.locator('input[value="Consultar Por Criterio"]').count() > 0

                if has_fecha_desde and has_fecha_hasta and has_button:
                    page.bring_to_front()
                    print("Formulario LPG recibidas detectado.")
                    print(f"URL detectada: {page.url}")
                    return page

                # Mensaje informativo si esta en el menu LPG pero aun no en el formulario.
                if "liquidacionprimaria.do" in current_url and "consulta liquidaciones recibidas" in html_lower:
                    print("Menú LPG detectado, pero todavía no está abierto el formulario de consulta...")

            except Exception:
                continue

        time.sleep(2)

    raise ArcaLoginLpgError(
        "No se detectó el formulario de Consulta Liquidaciones Recibidas dentro del tiempo esperado."
    )

def fill_lpg_query(
    page: Page,
    fecha_desde: str,
    fecha_hasta: str,
    coe: Optional[str] = None,
    cuit_emisor: Optional[str] = None,
) -> None:
    """
    Completa los campos de consulta LPG recibidas.
    """

    fill_first_available(
        page,
        selectors=['input[name="fechaStr"]'],
        value=fecha_desde,
        field_name="Fecha Desde",
    )

    fill_first_available(
        page,
        selectors=['input[name="fechaHastaStr"]'],
        value=fecha_hasta,
        field_name="Fecha Hasta",
    )

    fill_first_available(
        page,
        selectors=['input[name="codOperacionStr"]'],
        value=coe or "",
        field_name="COE",
    )

    fill_first_available(
        page,
        selectors=['input[name="cuitStr"]'],
        value=cuit_emisor or "",
        field_name="CUIT emisor",
    )


def submit_lpg_query(page: Page) -> None:
    """
    Ejecuta la consulta LPG recibidas.
    """

    button = page.locator('input[value="Consultar Por Criterio"]')

    if button.count() == 0:
        raise ArcaLoginLpgError("No se encontró el botón 'Consultar Por Criterio'.")

    try:
        with page.expect_navigation(wait_until="networkidle", timeout=60000):
            button.first.click()
    except PlaywrightTimeoutError:
        page.wait_for_timeout(5000)


def run_lpg_query(
    page: Page,
    fecha_desde: str,
    fecha_hasta: str,
    output_path: str | Path,
    coe: Optional[str] = None,
    cuit_emisor: Optional[str] = None,
) -> Path:
    """
    Ejecuta consulta y guarda HTML.
    """

    fill_lpg_query(
        page=page,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        coe=coe,
        cuit_emisor=cuit_emisor,
    )

    print("Ejecutando consulta LPG recibidas...")
    submit_lpg_query(page)

    html = page.content()
    html_lower = html.lower()

    debug_path = save_html(html, "data/debug_lpg_playwright_response.html")

    if "consulta liquidaciones recibidas" not in html_lower:
        raise ArcaLoginLpgError(
            f"La respuesta no parece ser LPG recibidas. HTML debug guardado en: {debug_path}"
        )

    output_path = save_html(html, output_path)

    print("Consulta LPG ejecutada correctamente.")
    print(f"HTML guardado en: {output_path}")

    return output_path


def click_text_if_exists(page: Page, texts: list[str], timeout_ms: int = 5000) -> bool:
    """
    Intenta hacer clic en el primer texto disponible.
    """

    for text in texts:
        try:
            locator = page.get_by_text(text, exact=False)

            if locator.count() > 0:
                locator.first.click(timeout=timeout_ms)

                try:
                    page.wait_for_load_state("networkidle", timeout=15000)
                except PlaywrightTimeoutError:
                    page.wait_for_timeout(3000)

                print(f"Click realizado en texto: {text}")
                return True

        except Exception:
            continue

    return False


def find_page_with_text(context, texts: list[str]) -> Optional[Page]:
    """
    Busca una pagina/pestaña que contenga alguno de los textos indicados.
    """

    for page in context.pages:
        try:
            html = page.content().lower()

            for text in texts:
                if text.lower() in html:
                    page.bring_to_front()
                    return page

        except Exception:
            continue

    return None


def auto_navigate_to_lpg_recibidas(context, timeout_seconds: int = 180) -> Optional[Page]:
    """
    Intenta navegar automaticamente desde el portal de ARCA hasta:
    LPG -> Liquidacion Primaria de Granos -> Consulta Liquidaciones Recibidas.

    Si no logra completar la navegacion, devuelve None para permitir fallback manual.
    """

    print("Intentando navegación automática hasta LPG recibidas...")

    start = time.time()

    while time.time() - start < timeout_seconds:
        # Si el formulario ya está abierto, lo devolvemos.
        for page in context.pages:
            try:
                has_fecha_desde = page.locator('input[name="fechaStr"]').count() > 0
                has_fecha_hasta = page.locator('input[name="fechaHastaStr"]').count() > 0
                has_button = page.locator('input[value="Consultar Por Criterio"]').count() > 0

                if has_fecha_desde and has_fecha_hasta and has_button:
                    page.bring_to_front()
                    print("Formulario LPG recibidas detectado automáticamente.")
                    return page

            except Exception:
                continue

        # Buscar página activa con servicios/menú.
        page = context.pages[-1] if context.pages else None

        if page is None:
            time.sleep(2)
            continue

        # Posibles textos según pantalla.
        click_text_if_exists(
            page,
            [
                "MACONDO S.R.L.",
                "MACONDO SRL",
                "MACONDO",
            ],
        )

        click_text_if_exists(
            page,
            [
                "Certificación y Liquidación Electrónica de Granos",
                "CERTIFICACIÓN Y LIQUIDACIÓN ELECTRÓNICA DE GRANOS",
                "Liquidación Primaria de Granos",
                "LPG",
            ],
        )

        # Si se abrió nueva pestaña, tomamos la última.
        page = context.pages[-1] if context.pages else page

        click_text_if_exists(
            page,
            [
                "Liquidación Primaria de Granos",
                "Liquidacion Primaria de Granos",
                "Menú principal LPG",
            ],
        )

        page = context.pages[-1] if context.pages else page

        click_text_if_exists(
            page,
            [
                "Consulta Liquidaciones Recibidas",
                "Liquidaciones Recibidas",
                "Consultar Liquidaciones Recibidas",
            ],
        )

        time.sleep(2)

    print("No se pudo completar la navegación automática dentro del tiempo esperado.")
    return None

def run_login_and_query(
    fecha_desde: str,
    fecha_hasta: str,
    output_path: str | Path,
    coe: Optional[str] = None,
    cuit_emisor: Optional[str] = None,
    profile_dir: str | Path = "secrets/playwright_arca_profile",
    headless: bool = False,
) -> Path:
    """
    Flujo completo:
    1. Login ARCA con CUIT y clave fiscal.
    2. Intento de navegación automática hasta LPG recibidas.
    3. Fallback a navegación manual si la navegación automática no logra llegar.
    4. Ejecución de consulta por rango de fechas.
    5. Guardado del HTML resultante.
    """

    cuit = get_env_or_prompt("ARCA_CUIT", "CUIT ARCA: ")
    clave = get_env_or_prompt("ARCA_CLAVE", "Clave fiscal ARCA: ", secret=True)

    profile_dir = ensure_dir(profile_dir)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
            viewport={"width": 1400, "height": 900},
        )

        page = context.pages[0] if context.pages else context.new_page()

        login_arca(
            page=page,
            cuit=cuit,
            clave=clave,
        )

        lpg_page = auto_navigate_to_lpg_recibidas(context)

        if lpg_page is None:
            print("No se pudo completar la navegación automática.")
            print("Fallback a navegación manual.")
            lpg_page = wait_until_lpg_recibidas(context)

        output = run_lpg_query(
            page=lpg_page,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            output_path=output_path,
            coe=coe,
            cuit_emisor=cuit_emisor,
        )

        context.close()

        return output

def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Login ARCA y consulta LPG recibidas con Playwright"
    )

    parser.add_argument("--fecha-desde", required=True, help="Fecha desde dd/mm/yyyy")
    parser.add_argument("--fecha-hasta", required=True, help="Fecha hasta dd/mm/yyyy")
    parser.add_argument("--coe", default="", help="COE específico opcional")
    parser.add_argument("--cuit-emisor", default="", help="CUIT emisor opcional")
    parser.add_argument("--output", default="data/html_lpg_auto.html", help="Archivo HTML de salida")
    parser.add_argument(
        "--profile-dir",
        default="secrets/playwright_arca_profile",
        help="Perfil persistente local de navegador",
    )
    parser.add_argument(
    "--headless",
    action="store_true",
    help="Ejecuta Chromium sin ventana visible.",
)

    args = parser.parse_args()

    run_login_and_query(
        fecha_desde=args.fecha_desde,
        fecha_hasta=args.fecha_hasta,
        output_path=args.output,
        coe=args.coe,
        cuit_emisor=args.cuit_emisor,
        profile_dir=args.profile_dir,
        headless=args.headless,
    )


if __name__ == "__main__":
    main()