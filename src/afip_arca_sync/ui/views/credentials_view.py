"""Pestaña: datos generales de AFIP y credenciales (certificado, clave, service account)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from afip_arca_sync.config.profile import Profile


class CredentialsView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Ej. Mi Empresa S.R.L.")

        self.cuit_edit = QLineEdit()
        self.cuit_edit.setPlaceholderText("CUIT sin puntos ni guiones")

        self.environment_combo = QComboBox()
        self.environment_combo.addItems(["prod", "homo"])

        self.cert_path_edit, cert_row = self._path_row(self._browse_cert)
        self.key_path_edit, key_row = self._path_row(self._browse_key)
        self.passphrase_edit = QLineEdit()
        self.passphrase_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.service_account_edit, sa_row = self._path_row(self._browse_service_account)

        self.validate_button = QPushButton("Validar credenciales")
        self.validate_button.clicked.connect(self._validate)

        form = QFormLayout()
        form.addRow("Nombre de la empresa:", self.name_edit)
        form.addRow("CUIT representado:", self.cuit_edit)
        form.addRow("Ambiente AFIP:", self.environment_combo)
        form.addRow("Certificado AFIP (.crt):", cert_row)
        form.addRow("Clave privada AFIP (.key):", key_row)
        form.addRow("Passphrase de la clave (opcional):", self.passphrase_edit)
        form.addRow("Service Account de Google (.json):", sa_row)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.validate_button)
        layout.addStretch(1)

    def _path_row(self, browse_slot):
        edit = QLineEdit()
        button = QPushButton("Examinar...")
        button.clicked.connect(browse_slot)

        row = QWidget()
        from PySide6.QtWidgets import QHBoxLayout

        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addWidget(edit)
        row_layout.addWidget(button)
        return edit, row

    def _browse_cert(self):
        path, _ = QFileDialog.getOpenFileName(self, "Certificado AFIP", "", "Certificados (*.crt *.pem);;Todos (*)")
        if path:
            self.cert_path_edit.setText(path)

    def _browse_key(self):
        path, _ = QFileDialog.getOpenFileName(self, "Clave privada AFIP", "", "Claves (*.key *.pem);;Todos (*)")
        if path:
            self.key_path_edit.setText(path)

    def _browse_service_account(self):
        path, _ = QFileDialog.getOpenFileName(self, "Service Account de Google", "", "JSON (*.json)")
        if path:
            self.service_account_edit.setText(path)

    def load_profile(self, profile: Profile) -> None:
        self.name_edit.setText(profile.name)
        self.cuit_edit.setText(profile.afip_cuit)
        self.environment_combo.setCurrentText(profile.afip_environment)
        self.cert_path_edit.setText(profile.afip_cert_path)
        self.key_path_edit.setText(profile.afip_key_path)
        self.passphrase_edit.setText(profile.afip_key_passphrase)
        self.service_account_edit.setText(profile.google_service_account_path)

    def apply_to_profile(self, profile: Profile) -> None:
        profile.name = self.name_edit.text().strip()
        profile.afip_cuit = self.cuit_edit.text().strip()
        profile.afip_environment = self.environment_combo.currentText()
        profile.afip_cert_path = self.cert_path_edit.text().strip()
        profile.afip_key_path = self.key_path_edit.text().strip()
        profile.afip_key_passphrase = self.passphrase_edit.text()
        profile.google_service_account_path = self.service_account_edit.text().strip()

    def _validate(self) -> None:
        profile = Profile(name=self.name_edit.text() or "temp")
        self.apply_to_profile(profile)

        errors = profile.validation_errors()
        if errors:
            QMessageBox.warning(self, "Credenciales incompletas", "\n".join(f"- {e}" for e in errors))
            return

        try:
            from afip_arca_sync.afip.wsn_client import build_wsaa_client

            wsaa = build_wsaa_client(profile)
            wsaa.offline_sign_test(service="wscpe")
        except Exception as exc:  # noqa: BLE001 - se muestra el error al usuario, no hace falta tipar
            QMessageBox.critical(self, "Error validando credenciales", str(exc))
            return

        QMessageBox.information(self, "Credenciales OK", "Certificado, clave y firma OpenSSL verificados correctamente.")
