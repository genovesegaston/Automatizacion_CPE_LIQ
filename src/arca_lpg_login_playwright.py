"""
Automatizacion ARCA LPG con login por CUIT y clave fiscal usando Playwright.

Objetivo:
1. Abrir navegador real.
2. Ingresar CUIT y clave fiscal.
3. Navegar automaticamente al servicio LPG usando el buscador principal de ARCA.
4. Permitir intervencion manual si ARCA solicita validaciones adicionales.
5. Esperar que se llegue a la pantalla "Consulta Liquidaciones Recibidas".
6. Ejecutar consulta por rango de fechas.
7. Guardar HTML para parser/sync.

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
    Devuelve el primer locator existente segun una lista de selectores.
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
        raise ArcaLoginLpgError(f"No se encontro el campo: {field_name}")

    locator.fill(value)


def click_first_available(page: Page, selectors: list[str], button_name: str) -> None:
    locator = first_existing_locator(page, selectors)

    if locator is None:
        raise ArcaLoginLpgError(f"No se encontro el boton: {button_name}")

    locator.click()


def login_arca(page: Page, cuit: str, clave: str) -> None:
    """
    Login basico ARCA.

    El flujo puede cambiar segun validaciones de ARCA.
    Si aparece CAPTCHA, 2FA, selector de representado o menu intermedio,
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
    print(
        "Si ARCA solicita validacion adicional, selector de representado "
        "o navegacion al servicio LPG, completarlo manualmente."
    )


def is_lpg_recibidas_form(page: Page) -> bool:
    """
    Verifica si la pagina actual contiene el formulario real de consulta LPG recibidas.
    """

    try:
        has_fecha_desde = page.locator('input[name="fechaStr"]').count() > 0
        has_fecha_hasta = page.locator('input[name="fechaHastaStr"]').count() > 0
        has_button = page.locator('input[value="Consultar Por Criterio"]').count() > 0

        return has_fecha_desde and has_fecha_hasta and has_button

    except Exception:
        return False


def get_lpg_form_page_if_open(context) -> Optional[Page]:
    """
    Devuelve la pagina/pestana que ya tenga abierto el formulario LPG recibidas.
    """

    for page in context.pages:
        try:
            if is_lpg_recibidas_form(page):
                page.bring_to_front()
                print("Formulario LPG recibidas detectado.")
                print(f"URL detectada: {page.url}")
                return page
        except Exception:
            continue

    return None


def wait_until_lpg_recibidas(context, timeout_seconds: int = 300) -> Page:
    """
    Espera hasta que alguna pagina/pestana del navegador llegue realmente a:
    LPG -> Liquidacion Primaria de Granos -> Consulta Liquidaciones Recibidas.

    Validacion estricta:
    - Debe existir el input name="fechaStr".
    - Debe existir el input name="fechaHastaStr".
    - Debe existir el boton "Consultar Por Criterio".

    Devuelve la pagina correcta para continuar la consulta.
    """

    print("")
    print("Navegue manualmente hasta:")
    print("LPG -> Liquidacion Primaria de Granos -> Consulta Liquidaciones Recibidas")
    print("Si ARCA abre una nueva ventana o pestana, no hay problema.")
    print("El script continuara cuando detecte el formulario con Fecha Desde / Fecha Hasta.")
    print("Tiempo maximo de espera:", timeout_seconds, "segundos")

    start = time.time()

    while time.time() - start < timeout_seconds:
        page = get_lpg_form_page_if_open(context)

        if page is not None:
            return page

        for page in context.pages:
            try:
                current_url = page.url.lower()
                html_lower = page.content().lower()

                if "liquidacionprimaria.do" in current_url and "consulta liquidaciones recibidas" in html_lower:
                    print("Menu LPG detectado, pero todavia no esta abierto el formulario de consulta...")

            except Exception:
                continue

        time.sleep(2)

    raise ArcaLoginLpgError(
        "No se detecto el formulario de Consulta Liquidaciones Recibidas dentro del tiempo esperado."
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
        raise ArcaLoginLpgError("No se encontro el boton 'Consultar Por Criterio'.")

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
    Busca una pagina/pestana que contenga alguno de los textos indicados.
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


def wait_for_new_page_or_current(context, current_page: Page, timeout_ms: int = 10000) -> Page:
    """
    Luego de hacer click en un servicio, ARCA puede abrir:
    - la misma pestana;
    - una nueva pestana;
    - una nueva ventana dentro del mismo contexto.

    Esta funcion espera brevemente y devuelve la ultima pagina disponible.
    """

    try:
        current_page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        current_page.wait_for_timeout(2000)

    if context.pages:
        page = context.pages[-1]
        try:
            page.bring_to_front()
        except Exception:
            pass
        return page

    return current_page


def find_arca_search_input(page: Page):
    """
    Detecta el buscador principal del portal ARCA:
    '¿Que necesitas? | Busca tramites y servicios'
    """

    selectors = [
        'input[placeholder*="Buscá trámites"]',
        'input[placeholder*="Buscá tramites"]',
        'input[placeholder*="Busca trámites"]',
        'input[placeholder*="Busca tramites"]',
        'input[placeholder*="trámites y servicios"]',
        'input[placeholder*="tramites y servicios"]',
        'input[placeholder*="servicios"]',
        'input[type="search"]',
        'input',
    ]

    for selector in selectors:
        try:
            locator = page.locator(selector).first
            locator.wait_for(state="visible", timeout=4000)
            return locator
        except Exception:
            continue

    return None


def click_lpg_result_from_search(page: Page, context) -> bool:
    """
    Intenta seleccionar el resultado de Liquidacion Primaria de Granos
    luego de escribir en el buscador principal.
    """

    result_texts = [
        "Liquidación Primaria de Granos",
        "Liquidacion Primaria de Granos",
        "Liquidaciones Primarias",
        "Certificación y Liquidación Electrónica de Granos",
        "Certificacion y Liquidacion Electronica de Granos",
        "LPG",
    ]

    for text in result_texts:
        try:
            locator = page.get_by_text(text, exact=False)

            if locator.count() > 0:
                locator.first.wait_for(state="visible", timeout=5000)

                try:
                    with context.expect_page(timeout=5000) as new_page_info:
                        locator.first.click(timeout=5000)

                    new_page = new_page_info.value
                    new_page.wait_for_load_state("load", timeout=30000)
                    new_page.bring_to_front()
                    print(f"Servicio LPG seleccionado desde buscador ARCA: {text}")
                    return True

                except PlaywrightTimeoutError:
                    locator.first.click(timeout=5000)
                    wait_for_new_page_or_current(context, page, timeout_ms=10000)
                    print(f"Servicio LPG seleccionado desde buscador ARCA: {text}")
                    return True

        except Exception:
            continue

    return False


def buscar_servicio_lpg_desde_buscador(page: Page, context) -> bool:
    """
    Busca el servicio LPG desde el buscador principal de ARCA.

    Esta es la estrategia principal porque las tarjetas de 'Servicios mas utilizados'
    son dinamicas y pueden no incluir LPG.
    """

    print("Buscando servicio LPG desde buscador principal ARCA...")

    search_input = find_arca_search_input(page)

    if search_input is None:
        print("No se detecto el buscador principal de ARCA.")
        return False

    print("Buscador principal de ARCA detectado.")

    search_terms = [
        "Liquidación Primaria de Granos",
        "Liquidacion Primaria de Granos",
        "Liquidaciones Primarias",
        "Certificación y Liquidación Electrónica de Granos",
        "LPG",
    ]

    for term in search_terms:
        try:
            print(f"Intentando busqueda ARCA: {term}")

            search_input.click(timeout=5000)
            search_input.fill("")
            search_input.fill(term)

            page.wait_for_timeout(2500)

            if click_lpg_result_from_search(page, context):
                return True

            # En algunos portales el Enter ejecuta o abre resultados.
            try:
                search_input.press("Enter")
                page.wait_for_timeout(3000)

                if click_lpg_result_from_search(page, context):
                    return True

            except Exception:
                pass

        except Exception as exc:
            print(f"No se pudo buscar LPG con termino '{term}': {exc}")
            continue

    print("No se encontro LPG desde el buscador principal de ARCA.")
    return False

def seleccionar_representado_macondo(page: Page, context, timeout_seconds: int = 60) -> bool:
    """
    Selecciona el representado MACONDO dentro del servicio LPG si aparece
    una pantalla intermedia de seleccion de empresa/representado.

    Devuelve True si hizo click en MACONDO.
    Devuelve False si no detecto pantalla de seleccion.
    """

    print("Verificando si existe pantalla de seleccion de representado...")

    start = time.time()

    textos_macondo = [
        "MACONDO S.R.L.",
        "MACONDO SRL",
        "MACONDO",
    ]

    while time.time() - start < timeout_seconds:
        page = context.pages[-1] if context.pages else page

        try:
            if is_lpg_recibidas_form(page):
                print("Formulario LPG ya abierto. No es necesario seleccionar representado.")
                return False
        except Exception:
            pass

        html_lower = ""

        try:
            html_lower = page.content().lower()
        except Exception:
            pass

        pantalla_representado = any(
            texto in html_lower
            for texto in [
                "seleccione",
                "representado",
                "empresa",
                "cuit",
                "razon social",
                "razón social",
            ]
        )

        macondo_visible = any(
            texto.lower() in html_lower
            for texto in textos_macondo
        )

        if pantalla_representado or macondo_visible:
            for texto in textos_macondo:
                try:
                    locator = page.get_by_text(texto, exact=False)

                    if locator.count() > 0:
                        locator.first.wait_for(state="visible", timeout=5000)

                        print(f"Seleccionando representado: {texto}")

                        try:
                            with context.expect_page(timeout=5000) as new_page_info:
                                locator.first.click(timeout=5000)

                            new_page = new_page_info.value
                            new_page.wait_for_load_state("load", timeout=30000)
                            new_page.bring_to_front()

                        except PlaywrightTimeoutError:
                            locator.first.click(timeout=5000)

                            try:
                                page.wait_for_load_state("networkidle", timeout=20000)
                            except PlaywrightTimeoutError:
                                page.wait_for_timeout(3000)

                        print("Representado MACONDO seleccionado correctamente.")
                        return True

                except Exception:
                    continue

        time.sleep(2)

    print("No se detecto pantalla de seleccion de representado o MACONDO no estaba visible.")
    return False

def navigate_inside_lpg_menu(page: Page, context, timeout_seconds: int = 90) -> Optional[Page]:
    """
    Una vez abierto el servicio LPG, intenta llegar al formulario:
    Consulta Liquidaciones Recibidas.
    """

    print("Intentando navegar dentro del menu LPG hasta Consulta Liquidaciones Recibidas...")

    start = time.time()

    while time.time() - start < timeout_seconds:
        form_page = get_lpg_form_page_if_open(context)

        if form_page is not None:
            return form_page

        page = context.pages[-1] if context.pages else page

        # Dentro del servicio pueden existir pantallas/menu con distintos textos.
        click_text_if_exists(
            page,
            [
                "Liquidación Primaria de Granos",
                "Liquidacion Primaria de Granos",
                "Menú principal LPG",
                "Menu principal LPG",
            ],
            timeout_ms=4000,
        )

        page = context.pages[-1] if context.pages else page

        click_text_if_exists(
            page,
            [
                "Consulta Liquidaciones Recibidas",
                "Consultar Liquidaciones Recibidas",
                "Liquidaciones Recibidas",
                "Consulta de Liquidaciones Recibidas",
                "Consulta Liquidaciones",
            ],
            timeout_ms=4000,
        )

        page = context.pages[-1] if context.pages else page

        form_page = get_lpg_form_page_if_open(context)

        if form_page is not None:
            return form_page

        time.sleep(2)

    print("No se pudo llegar automaticamente al formulario dentro del menu LPG.")
    return None


def auto_navigate_to_lpg_recibidas(context, timeout_seconds: int = 180) -> Optional[Page]:
    """
    Intenta navegar automaticamente desde el portal de ARCA hasta:
    LPG -> Liquidacion Primaria de Granos -> Consulta Liquidaciones Recibidas.

    Estrategia:
    1. Verificar si el formulario ya esta abierto.
    2. Seleccionar representado si aparece.
    3. Buscar LPG desde el buscador principal de ARCA.
    4. Navegar dentro del menu LPG hasta Consulta Liquidaciones Recibidas.
    5. Como fallback, intentar clicks por textos visibles.
    """

    print("Intentando navegacion automatica hasta LPG recibidas...")

    start = time.time()
    searched_from_main_search = False

    while time.time() - start < timeout_seconds:
        form_page = get_lpg_form_page_if_open(context)

        if form_page is not None:
            print("Formulario LPG recibidas detectado automaticamente.")
            return form_page

        page = context.pages[-1] if context.pages else None

        if page is None:
            time.sleep(2)
            continue

        # Selector de representado, si aparece.
        click_text_if_exists(
            page,
            [
                "MACONDO S.R.L.",
                "MACONDO SRL",
                "MACONDO",
            ],
            timeout_ms=4000,
        )

        page = context.pages[-1] if context.pages else page

        # Estrategia principal: buscador ARCA.
        if not searched_from_main_search:
            searched_from_main_search = True

            try:
                if buscar_servicio_lpg_desde_buscador(page, context):
                    page = context.pages[-1] if context.pages else page

                    seleccionar_representado_macondo(
                        page=page,
                        context=context,
                        timeout_seconds=60,
                    )

                    page = context.pages[-1] if context.pages else page

                    lpg_page = navigate_inside_lpg_menu(
                        page=page,
                        context=context,
                        timeout_seconds=90,
                    )

                    if lpg_page is not None:
                        return lpg_page

            except Exception as exc:
                print(f"No se pudo navegar por buscador principal ARCA: {exc}")

        # Fallback: textos/tarjetas visibles.
        page = context.pages[-1] if context.pages else page

        click_text_if_exists(
            page,
            [
                "Certificación y Liquidación Electrónica de Granos",
                "Certificacion y Liquidacion Electronica de Granos",
                "Liquidación Primaria de Granos",
                "Liquidacion Primaria de Granos",
                "LPG",
            ],
            timeout_ms=4000,
        )

        page = context.pages[-1] if context.pages else page

        page = context.pages[-1] if context.pages else page

        seleccionar_representado_macondo(
            page=page,
            context=context,
            timeout_seconds=20,
        )

        page = context.pages[-1] if context.pages else page

        lpg_page = navigate_inside_lpg_menu(
            page=page,
            context=context,
            timeout_seconds=20,
        )

        if lpg_page is not None:
            return lpg_page

        time.sleep(2)

    print("No se pudo completar la navegacion automatica dentro del tiempo esperado.")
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
    2. Intento de navegacion automatica hasta LPG recibidas.
    3. Fallback a navegacion manual si la navegacion automatica no logra llegar.
    4. Ejecucion de consulta por rango de fechas.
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
            print("No se pudo completar la navegacion automatica.")
            print("Fallback a navegacion manual.")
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
    parser.add_argument("--coe", default="", help="COE especifico opcional")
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
