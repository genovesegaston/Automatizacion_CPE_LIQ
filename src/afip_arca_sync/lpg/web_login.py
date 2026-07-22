"""Automatizacion del login en ARCA y de la consulta de Liquidaciones
Primarias de Granos recibidas, via Playwright.

Flujo:
1. Abrir navegador real con un perfil persistente (mantiene la sesion entre
   corridas para minimizar reautenticaciones/CAPTCHA).
2. Ingresar CUIT y clave fiscal.
3. Navegar automaticamente al servicio LPG usando el buscador principal de
   ARCA; si el portal pide una validacion adicional (CAPTCHA, 2FA, selector
   de representado no reconocido), permite intervencion manual en el
   navegador abierto.
4. Ejecutar la consulta por rango de fechas y guardar el HTML resultante
   para que `lpg.html_parser` lo procese.

Nota de portabilidad: la version original tenia la razon social
"MACONDO S.R.L." hardcodeada en 3 lugares para el selector de representado
de ARCA. Aqui se recibe como parametro (`razon_social_candidates`, viene del
perfil activo) para que cualquier empresa pueda usar este mismo codigo.

Nota de alcance: se preserva la estrategia de espera/reintento tal como
esta probada en produccion contra un portal gubernamental frágil (polling
con `time.sleep`, timeouts generosos). No se reescribe esa logica para
minimizar el riesgo de regresion en algo dificil de testear en vivo.
"""

from __future__ import annotations

import getpass
import os
import time
from pathlib import Path
from typing import List, Optional

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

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
    return getpass.getpass(prompt_text) if secret else input(prompt_text).strip()


def first_existing_locator(page: Page, selectors: List[str]):
    for selector in selectors:
        locator = page.locator(selector)
        try:
            if locator.count() > 0:
                return locator.first
        except Exception:
            continue
    return None


def fill_first_available(page: Page, selectors: List[str], value: str, field_name: str) -> None:
    locator = first_existing_locator(page, selectors)
    if locator is None:
        raise ArcaLoginLpgError(f"No se encontro el campo: {field_name}")
    locator.fill(value)


def click_first_available(page: Page, selectors: List[str], button_name: str) -> None:
    locator = first_existing_locator(page, selectors)
    if locator is None:
        raise ArcaLoginLpgError(f"No se encontro el boton: {button_name}")
    locator.click()


def login_arca(page: Page, cuit: str, clave: str) -> None:
    """Login basico ARCA. Si aparece CAPTCHA/2FA/selector de representado
    no reconocido, el usuario debe resolverlo manualmente en el navegador."""

    print("Abriendo login ARCA...")
    page.goto(LOGIN_URL, wait_until="load", timeout=60000)

    print("Ingresando CUIT...")
    fill_first_available(
        page,
        ['input[name="F1:username"]', 'input[name="username"]', 'input[id="F1:username"]',
         'input[id="username"]', 'input[type="text"]'],
        cuit, "CUIT",
    )

    click_first_available(
        page,
        ['input[name="F1:btnSiguiente"]', 'input[value="Siguiente"]', 'button:has-text("Siguiente")',
         'input[type="submit"]', 'button[type="submit"]'],
        "Siguiente",
    )

    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PlaywrightTimeoutError:
        page.wait_for_timeout(3000)

    print("Ingresando clave fiscal...")
    fill_first_available(
        page,
        ['input[name="F1:password"]', 'input[name="password"]', 'input[id="F1:password"]',
         'input[id="password"]', 'input[type="password"]'],
        clave, "Clave fiscal",
    )

    click_first_available(
        page,
        ['input[name="F1:btnIngresar"]', 'input[value="Ingresar"]', 'button:has-text("Ingresar")',
         'input[type="submit"]', 'button[type="submit"]'],
        "Ingresar",
    )

    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except PlaywrightTimeoutError:
        page.wait_for_timeout(5000)

    print("Login enviado correctamente.")
    print("Si ARCA solicita validacion adicional, selector de representado o "
          "navegacion al servicio LPG, completarlo manualmente.")


def is_lpg_recibidas_form(page: Page) -> bool:
    try:
        has_fecha_desde = page.locator('input[name="fechaStr"]').count() > 0
        has_fecha_hasta = page.locator('input[name="fechaHastaStr"]').count() > 0
        has_button = page.locator('input[value="Consultar Por Criterio"]').count() > 0
        return has_fecha_desde and has_fecha_hasta and has_button
    except Exception:
        return False


def get_lpg_form_page_if_open(context) -> Optional[Page]:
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
    """Espera (con navegacion manual del usuario) hasta detectar el formulario
    de Consulta Liquidaciones Recibidas."""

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
        time.sleep(2)

    raise ArcaLoginLpgError(
        "No se detecto el formulario de Consulta Liquidaciones Recibidas dentro del tiempo esperado."
    )


def fill_lpg_query(
    page: Page, fecha_desde: str, fecha_hasta: str, coe: Optional[str] = None, cuit_emisor: Optional[str] = None
) -> None:
    fill_first_available(page, ['input[name="fechaStr"]'], fecha_desde, "Fecha Desde")
    fill_first_available(page, ['input[name="fechaHastaStr"]'], fecha_hasta, "Fecha Hasta")
    fill_first_available(page, ['input[name="codOperacionStr"]'], coe or "", "COE")
    fill_first_available(page, ['input[name="cuitStr"]'], cuit_emisor or "", "CUIT emisor")


def submit_lpg_query(page: Page) -> None:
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
    debug_dir: str | Path,
    coe: Optional[str] = None,
    cuit_emisor: Optional[str] = None,
) -> Path:
    """Ejecuta la consulta y guarda el HTML resultante."""

    fill_lpg_query(page=page, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, coe=coe, cuit_emisor=cuit_emisor)

    print("Ejecutando consulta LPG recibidas...")
    submit_lpg_query(page)

    html = page.content()
    html_lower = html.lower()

    debug_path = save_html(html, Path(debug_dir) / "debug_lpg_playwright_response.html")

    if "consulta liquidaciones recibidas" not in html_lower:
        raise ArcaLoginLpgError(f"La respuesta no parece ser LPG recibidas. HTML debug guardado en: {debug_path}")

    output_path = save_html(html, output_path)
    print("Consulta LPG ejecutada correctamente.")
    print(f"HTML guardado en: {output_path}")
    return output_path


def click_text_if_exists(page: Page, texts: List[str], timeout_ms: int = 5000) -> bool:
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


def wait_for_new_page_or_current(context, current_page: Page, timeout_ms: int = 10000) -> Page:
    """ARCA puede abrir la misma pestana, una nueva pestana o una nueva ventana
    tras un click; se espera brevemente y se devuelve la ultima pagina disponible."""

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
    """Detecta el buscador principal del portal ARCA."""

    selectors = [
        'input[placeholder*="Buscá trámites"]', 'input[placeholder*="Buscá tramites"]',
        'input[placeholder*="Busca trámites"]', 'input[placeholder*="Busca tramites"]',
        'input[placeholder*="trámites y servicios"]', 'input[placeholder*="tramites y servicios"]',
        'input[placeholder*="servicios"]', 'input[type="search"]', 'input',
    ]

    for selector in selectors:
        try:
            locator = page.locator(selector).first
            locator.wait_for(state="visible", timeout=4000)
            return locator
        except Exception:
            continue
    return None


LPG_SEARCH_RESULT_TEXTS = [
    "Liquidación Primaria de Granos",
    "Liquidacion Primaria de Granos",
    "Liquidaciones Primarias",
    "Certificación y Liquidación Electrónica de Granos",
    "Certificacion y Liquidacion Electronica de Granos",
    "LPG",
]


def click_lpg_result_from_search(page: Page, context) -> bool:
    """Selecciona el resultado de LPG luego de escribir en el buscador principal."""

    for text in LPG_SEARCH_RESULT_TEXTS:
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
    """Estrategia principal de navegacion: las tarjetas de "Servicios mas
    utilizados" son dinamicas y pueden no incluir LPG, por eso se prioriza
    el buscador principal de ARCA."""

    print("Buscando servicio LPG desde buscador principal ARCA...")

    search_input = find_arca_search_input(page)
    if search_input is None:
        print("No se detecto el buscador principal de ARCA.")
        return False

    print("Buscador principal de ARCA detectado.")

    for term in LPG_SEARCH_RESULT_TEXTS:
        try:
            print(f"Intentando busqueda ARCA: {term}")
            search_input.click(timeout=5000)
            search_input.fill("")
            search_input.fill(term)
            page.wait_for_timeout(2500)

            if click_lpg_result_from_search(page, context):
                return True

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


def seleccionar_representado(
    page: Page, context, razon_social_candidates: List[str], timeout_seconds: int = 60
) -> bool:
    """Selecciona el representado dentro del servicio LPG si aparece una
    pantalla intermedia de seleccion de empresa/representado.

    `razon_social_candidates` son las variantes de razon social a buscar en
    pantalla (ej. ["MI EMPRESA S.R.L.", "MI EMPRESA SRL", "MI EMPRESA"]),
    configuradas en el perfil activo.

    Devuelve True si hizo click en alguno de los candidatos, False si no
    detecto pantalla de seleccion.
    """

    if not razon_social_candidates:
        return False

    print("Verificando si existe pantalla de seleccion de representado...")

    start = time.time()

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
            texto in html_lower for texto in ("seleccione", "representado", "empresa", "cuit", "razon social", "razón social")
        )
        candidato_visible = any(texto.lower() in html_lower for texto in razon_social_candidates)

        if pantalla_representado or candidato_visible:
            for texto in razon_social_candidates:
                try:
                    locator = page.get_by_text(texto, exact=False)
                    if locator.count() == 0:
                        continue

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

                    print("Representado seleccionado correctamente.")
                    return True

                except Exception:
                    continue

        time.sleep(2)

    print("No se detecto pantalla de seleccion de representado o ninguno de los candidatos estaba visible.")
    return False


def navigate_inside_lpg_menu(page: Page, context, timeout_seconds: int = 90) -> Optional[Page]:
    """Una vez abierto el servicio LPG, intenta llegar al formulario Consulta
    Liquidaciones Recibidas."""

    print("Intentando navegar dentro del menu LPG hasta Consulta Liquidaciones Recibidas...")

    start = time.time()
    while time.time() - start < timeout_seconds:
        form_page = get_lpg_form_page_if_open(context)
        if form_page is not None:
            return form_page

        page = context.pages[-1] if context.pages else page

        click_text_if_exists(
            page, ["Liquidación Primaria de Granos", "Liquidacion Primaria de Granos", "Menú principal LPG", "Menu principal LPG"],
            timeout_ms=4000,
        )
        page = context.pages[-1] if context.pages else page

        click_text_if_exists(
            page,
            ["Consulta Liquidaciones Recibidas", "Consultar Liquidaciones Recibidas", "Liquidaciones Recibidas",
             "Consulta de Liquidaciones Recibidas", "Consulta Liquidaciones"],
            timeout_ms=4000,
        )
        page = context.pages[-1] if context.pages else page

        form_page = get_lpg_form_page_if_open(context)
        if form_page is not None:
            return form_page

        time.sleep(2)

    print("No se pudo llegar automaticamente al formulario dentro del menu LPG.")
    return None


def auto_navigate_to_lpg_recibidas(
    context, razon_social_candidates: List[str], timeout_seconds: int = 180
) -> Optional[Page]:
    """Intenta navegar automaticamente hasta LPG -> Consulta Liquidaciones
    Recibidas: formulario ya abierto -> selector de representado -> buscador
    principal ARCA -> menu LPG -> fallback por textos visibles."""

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

        click_text_if_exists(page, razon_social_candidates, timeout_ms=4000)
        page = context.pages[-1] if context.pages else page

        if not searched_from_main_search:
            searched_from_main_search = True
            try:
                if buscar_servicio_lpg_desde_buscador(page, context):
                    page = context.pages[-1] if context.pages else page
                    seleccionar_representado(page, context, razon_social_candidates, timeout_seconds=60)
                    page = context.pages[-1] if context.pages else page

                    lpg_page = navigate_inside_lpg_menu(page, context, timeout_seconds=90)
                    if lpg_page is not None:
                        return lpg_page
            except Exception as exc:
                print(f"No se pudo navegar por buscador principal ARCA: {exc}")

        page = context.pages[-1] if context.pages else page
        click_text_if_exists(
            page,
            ["Certificación y Liquidación Electrónica de Granos", "Certificacion y Liquidacion Electronica de Granos",
             "Liquidación Primaria de Granos", "Liquidacion Primaria de Granos", "LPG"],
            timeout_ms=4000,
        )
        page = context.pages[-1] if context.pages else page

        seleccionar_representado(page, context, razon_social_candidates, timeout_seconds=20)
        page = context.pages[-1] if context.pages else page

        lpg_page = navigate_inside_lpg_menu(page, context, timeout_seconds=20)
        if lpg_page is not None:
            return lpg_page

        time.sleep(2)

    print("No se pudo completar la navegacion automatica dentro del tiempo esperado.")
    return None


def run_login_and_query(
    fecha_desde: str,
    fecha_hasta: str,
    output_path: str | Path,
    debug_dir: str | Path,
    profile_dir: str | Path,
    razon_social_candidates: Optional[List[str]] = None,
    coe: Optional[str] = None,
    cuit_emisor: Optional[str] = None,
    headless: bool = False,
) -> Path:
    """Flujo completo: login ARCA, navegacion (automatica con fallback
    manual) hasta LPG recibidas, consulta por rango de fechas y guardado del
    HTML resultante."""

    cuit = get_env_or_prompt("ARCA_CUIT", "CUIT ARCA: ")
    clave = get_env_or_prompt("ARCA_CLAVE", "Clave fiscal ARCA: ", secret=True)
    razon_social_candidates = razon_social_candidates or []

    profile_dir = ensure_dir(profile_dir)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir), headless=headless, viewport={"width": 1400, "height": 900},
        )

        page = context.pages[0] if context.pages else context.new_page()

        login_arca(page=page, cuit=cuit, clave=clave)

        lpg_page = auto_navigate_to_lpg_recibidas(context, razon_social_candidates)

        if lpg_page is None:
            print("No se pudo completar la navegacion automatica.")
            print("Fallback a navegacion manual.")
            lpg_page = wait_until_lpg_recibidas(context)

        output = run_lpg_query(
            page=lpg_page,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            output_path=output_path,
            debug_dir=debug_dir,
            coe=coe,
            cuit_emisor=cuit_emisor,
        )

        context.close()
        return output
