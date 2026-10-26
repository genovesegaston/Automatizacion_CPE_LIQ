"""Smoke test de la UI: construye la ventana principal y ejercita el flujo
crear perfil -> cargar -> editar -> guardar, sin mostrar ninguna ventana real
(usa la plataforma Qt "offscreen").

Se salta automaticamente si PySide6 no esta instalado (es una dependencia
opcional, grupo `ui`).
"""

import os

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def test_main_window_loads_and_saves_profile(qapp, isolated_home):
    from afip_arca_sync.config.profile import Profile, ProfileStore
    from afip_arca_sync.ui.main_window import MainWindow

    store = ProfileStore()
    profile = Profile(name="Empresa Smoke Test", afip_cuit="30708762233")
    store.save(profile)

    window = MainWindow()

    assert window.profiles_view.list_widget.count() == 1
    window.profiles_view.list_widget.setCurrentRow(0)
    assert window.current_profile is not None
    assert window.current_profile.name == "Empresa Smoke Test"

    window.sync_params_view.tipo_cpe_spin.setValue(74)
    window.sync_params_view.estados_activos_edit.setText("AC,CF")

    window.credentials_view.apply_to_profile(window.current_profile)
    window.sheets_view.apply_to_profile(window.current_profile)
    window.sync_params_view.apply_to_profile(window.current_profile)
    window.notifications_view.apply_to_profile(window.current_profile)
    store.save(window.current_profile)

    reloaded = store.load(profile.slug)
    assert reloaded.sync_params["tipo_cpe"] == 74
    assert reloaded.sync_params["estados_activos"] == ["AC", "CF"]


def test_main_window_launches_wizard_when_no_profiles_exist(qapp, isolated_home, monkeypatch):
    from afip_arca_sync.ui.main_window import MainWindow

    called = {"count": 0}
    monkeypatch.setattr(MainWindow, "_run_setup_wizard", lambda self: called.__setitem__("count", called["count"] + 1))

    window = MainWindow()

    assert window.profiles_view.list_widget.count() == 0
    assert called["count"] == 1
