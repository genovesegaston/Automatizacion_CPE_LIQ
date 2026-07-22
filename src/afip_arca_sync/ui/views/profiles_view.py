"""Pestaña/panel lateral: listado de perfiles (una empresa/CUIT por perfil)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from afip_arca_sync.config.legacy_env import load_legacy_profile
from afip_arca_sync.config.profile import Profile, ProfileStore


class ProfilesView(QWidget):
    profile_selected = Signal(str)  # slug

    def __init__(self, parent=None):
        super().__init__(parent)

        self.store = ProfileStore()

        self.list_widget = QListWidget()
        self.list_widget.currentItemChanged.connect(self._on_selection_changed)

        new_button = QPushButton("Nuevo")
        new_button.clicked.connect(self._new_profile)

        duplicate_button = QPushButton("Duplicar")
        duplicate_button.clicked.connect(self._duplicate_profile)

        delete_button = QPushButton("Eliminar")
        delete_button.clicked.connect(self._delete_profile)

        import_button = QPushButton("Importar desde .env")
        import_button.clicked.connect(self._import_legacy_env)

        buttons_row = QHBoxLayout()
        for button in (new_button, duplicate_button, delete_button):
            buttons_row.addWidget(button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.list_widget, stretch=1)
        layout.addLayout(buttons_row)
        layout.addWidget(import_button)

        self.refresh()

    def refresh(self, select_slug: Optional[str] = None) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()

        for profile in self.store.list_profiles():
            item = QListWidgetItem(f"{profile.name} ({profile.slug})")
            item.setData(1, profile.slug)
            self.list_widget.addItem(item)

            if select_slug and profile.slug == select_slug:
                self.list_widget.setCurrentItem(item)

        self.list_widget.blockSignals(False)

        if select_slug:
            self.profile_selected.emit(select_slug)
        elif self.list_widget.count() and self.list_widget.currentItem() is None:
            self.list_widget.setCurrentRow(0)

    def _on_selection_changed(self, current: QListWidgetItem, _previous: QListWidgetItem) -> None:
        if current is not None:
            self.profile_selected.emit(current.data(1))

    def current_slug(self) -> Optional[str]:
        item = self.list_widget.currentItem()
        return item.data(1) if item else None

    def _new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Nuevo perfil", "Nombre de la empresa:")
        if not ok or not name.strip():
            return

        profile = Profile(name=name.strip())
        self.store.save(profile)
        self.refresh(select_slug=profile.slug)

    def _duplicate_profile(self) -> None:
        slug = self.current_slug()
        if not slug:
            return

        base = self.store.load(slug)
        name, ok = QInputDialog.getText(self, "Duplicar perfil", "Nombre del nuevo perfil:", text=f"{base.name} (copia)")
        if not ok or not name.strip():
            return

        data = base.to_dict()
        data["name"] = name.strip()
        data["slug"] = ""
        new_profile = Profile.from_dict(data)
        self.store.save(new_profile)
        self.refresh(select_slug=new_profile.slug)

    def _delete_profile(self) -> None:
        slug = self.current_slug()
        if not slug:
            return

        confirm = QMessageBox.question(
            self, "Eliminar perfil",
            f"¿Eliminar el perfil '{slug}'? Esto no borra las credenciales en disco, solo la configuracion guardada.",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        self.store.delete(slug)
        self.refresh()

    def _import_legacy_env(self) -> None:
        env_path, _ = QFileDialog.getOpenFileName(self, "Seleccionar archivo .env", "", "Archivos .env (*.env);;Todos (*)")
        if not env_path:
            return

        name, ok = QInputDialog.getText(self, "Importar perfil", "Nombre para este perfil:")
        if not ok or not name.strip():
            return

        try:
            profile = load_legacy_profile(env_path, profile_name=name.strip())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Error importando .env", str(exc))
            return

        self.store.save(profile)
        self.refresh(select_slug=profile.slug)
