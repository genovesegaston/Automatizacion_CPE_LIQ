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


def test_main_window_saves_test_sheet_and_cert_params(qapp, isolated_home):
    from afip_arca_sync.config.profile import Profile, ProfileStore
    from afip_arca_sync.ui.main_window import MainWindow

    store = ProfileStore()
    profile = Profile(name="Empresa Test Sheet", afip_cuit="30708762233")
    store.save(profile)

    window = MainWindow()
    window.profiles_view.list_widget.setCurrentRow(0)

    sheets_view = window.sheets_view
    sheets_view.sheet_id_edit.setText("PROD_ID")
    sheets_view.sheet_id_test_edit.setText("https://docs.google.com/spreadsheets/d/TEST_ID/edit#gid=0")
    sheets_view.sheet_target_combo.setCurrentIndex(sheets_view.sheet_target_combo.findData("test"))

    window.sync_params_view.cert_fecha_desde_edit.setText("01/03/2025")
    window.sync_params_view.cert_granos_edit.setText("23, 15")
    window.sync_params_view.cert_campanias_atras_spin.setValue(8)
    window.sync_params_view.cert_max_consultas_spin.setValue(500)

    sheets_view.apply_to_profile(window.current_profile)
    window.sync_params_view.apply_to_profile(window.current_profile)
    store.save(window.current_profile)

    reloaded = store.load(profile.slug)
    assert reloaded.google_sheet_id_test == "TEST_ID"
    assert reloaded.sheet_target == "test"
    assert reloaded.sync_params["cert_fecha_desde"] == "01/03/2025"
    assert reloaded.sync_params["cert_granos"] == ["23", "15"]
    assert reloaded.sync_params["cert_campanias_atras"] == 8
    assert reloaded.sync_params["cert_max_consultas"] == 500

    window.run_view.set_profile(reloaded)
    assert window.run_view.test_sheet_checkbox.isChecked()
