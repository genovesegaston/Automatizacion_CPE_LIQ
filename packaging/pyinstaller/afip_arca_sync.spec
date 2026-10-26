# -*- mode: python ; coding: utf-8 -*-
"""Spec de PyInstaller para el ejecutable de la UI de AFIP/ARCA Sync.

Genera un build "onedir" (una carpeta con el .exe y sus dependencias, no un
unico binario) porque arranca mas rapido y es mas facil de diagnosticar que
un --onefile con esta combinacion de librerias (PySide6 + zeep/lxml +
cryptography + el driver de Playwright).

No se bundlean los navegadores de Playwright (los descarga la propia app en
el primer arranque, ver ui/bootstrap.py), pero si el "driver" de Playwright
(node.exe + el paquete JS que orquesta la descarga/el control del browser),
que es necesario para poder invocar `playwright install` desde el propio
ejecutable congelado.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]
SRC = ROOT / "src"

hiddenimports = (
    collect_submodules("zeep")
    + collect_submodules("googleapiclient")
    + collect_submodules("google_auth_httplib2")
)

datas = collect_data_files("playwright", include_py_files=False)

# Icono opcional: si no existe todavia packaging/assets/app.ico (no hay uno
# definitivo cargado en el repo), se usa el icono generico de PyInstaller.
_icon_path = ROOT / "packaging" / "assets" / "app.ico"
icon_path = str(_icon_path) if _icon_path.exists() else None

a = Analysis(
    [str(Path(SPECPATH) / "launcher.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="afip-arca-sync",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=icon_path,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="afip-arca-sync",
)
