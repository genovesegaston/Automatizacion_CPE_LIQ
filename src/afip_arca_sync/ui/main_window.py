"""Ventana principal: perfiles a la izquierda, pestañas de configuracion a la derecha."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from afip_arca_sync.config.profile import Profile, ProfileStore
from afip_arca_sync.ui.views.credentials_view import CredentialsView
from afip_arca_sync.ui.views.notifications_view import NotificationsView
from afip_arca_sync.ui.views.profiles_view import ProfilesView
from afip_arca_sync.ui.views.run_view import RunView
from afip_arca_sync.ui.views.setup_wizard import ProfileSetupWizard
from afip_arca_sync.ui.views.sheets_view import SheetsView
from afip_arca_sync.ui.views.sync_params_view import SyncParamsView


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("AFIP/ARCA Sync - Configurador")
        self.resize(1000, 700)

        self.store = ProfileStore()
        self.current_profile: Optional[Profile] = None

        self.profiles_view = ProfilesView()
        self.profiles_view.profile_selected.connect(self._load_profile)

        self.credentials_view = CredentialsView()
        self.sheets_view = SheetsView()
        self.sync_params_view = SyncParamsView()
        self.notifications_view = NotificationsView()
        self.run_view = RunView()

        self.tabs = QTabWidget()
        self.tabs.addTab(self.credentials_view, "Credenciales")
        self.tabs.addTab(self.sheets_view, "Google Sheets")
        self.tabs.addTab(self.sync_params_view, "Parametros de sincronizacion")
        self.tabs.addTab(self.notifications_view, "Notificaciones")
        self.tabs.addTab(self.run_view, "Ejecutar")

        self.save_button = QPushButton("Guardar cambios del perfil")
        self.save_button.clicked.connect(self._save_current_profile)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.addWidget(self.tabs)
        right_layout.addWidget(self.save_button)

        splitter = QSplitter()
        splitter.addWidget(self.profiles_view)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 740])

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(splitter)
        self.setCentralWidget(central)

        self._build_menu()

        if self.profiles_view.current_slug():
            self._load_profile(self.profiles_view.current_slug())
        elif not self.store.list_profiles():
            self._run_setup_wizard()

    def _build_menu(self) -> None:
        tools_menu = self.menuBar().addMenu("Herramientas")

        new_profile_action = tools_menu.addAction("Nuevo perfil (asistente)")
        new_profile_action.triggered.connect(self._run_setup_wizard)

        verify_setup_action = tools_menu.addAction("Verificar instalacion / reinstalar componentes")
        verify_setup_action.triggered.connect(self._run_setup_dialog)

    def _run_setup_wizard(self) -> None:
        wizard = ProfileSetupWizard(self)
        if wizard.exec() == ProfileSetupWizard.DialogCode.Accepted and wizard.created_profile is not None:
            profile = wizard.created_profile
            self.store.save(profile)
            self.profiles_view.refresh(select_slug=profile.slug)
            self._load_profile(profile.slug)

    def _run_setup_dialog(self) -> None:
        from afip_arca_sync.ui.bootstrap import run_setup_dialog

        run_setup_dialog(self)

    def _load_profile(self, slug: str) -> None:
        try:
            profile = self.store.load(slug)
        except FileNotFoundError:
            return

        self.current_profile = profile

        self.credentials_view.load_profile(profile)
        self.sheets_view.load_profile(profile)
        self.sync_params_view.load_profile(profile)
        self.notifications_view.load_profile(profile)
        self.run_view.set_profile(profile)

    def _save_current_profile(self) -> None:
        if self.current_profile is None:
            QMessageBox.information(self, "Sin perfil", "Cree o seleccione un perfil primero.")
            return

        profile = self.current_profile

        self.credentials_view.apply_to_profile(profile)
        self.sheets_view.apply_to_profile(profile)
        self.sync_params_view.apply_to_profile(profile)
        self.notifications_view.apply_to_profile(profile)

        self.store.save(profile)
        self.profiles_view.refresh(select_slug=profile.slug)
        self.run_view.set_profile(profile)

        QMessageBox.information(self, "Guardado", f"Perfil '{profile.name}' guardado correctamente.")
