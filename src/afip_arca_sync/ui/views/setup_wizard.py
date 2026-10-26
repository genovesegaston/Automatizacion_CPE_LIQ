"""Asistente para crear el primer perfil, pensado para alguien sin experiencia
con AFIP/ARCA Sync: certificado, clave y Google Sheets, con los mismos botones
de validacion que ya existen en las pestañas normales de configuracion."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QWizard,
    QWizardPage,
)

from afip_arca_sync.config.profile import Profile, extract_sheet_id_from_url


def _path_row(browse_slot):
    edit = QLineEdit()
    button = QPushButton("Examinar...")
    button.clicked.connect(browse_slot)

    row = QWidget()
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(0, 0, 0, 0)
    row_layout.addWidget(edit)
    row_layout.addWidget(button)
    return edit, row


class _WelcomePage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Bienvenido a AFIP/ARCA Sync")

        text = QLabel(
            "Este asistente te ayuda a configurar tu primera empresa (perfil).\n\n"
            "Vas a necesitar tres cosas a mano:\n"
            "  1. El certificado digital y la clave privada que AFIP te dio para "
            "operar los Web Services (archivos .crt y .key).\n"
            "  2. El archivo de Service Account de Google Cloud (.json) con acceso "
            "a tu hoja de calculo.\n"
            "  3. El link de la hoja de Google Sheets donde se va a volcar la "
            "informacion.\n\n"
            "Si no tenes alguno de estos datos ahora, podes cancelar y completar "
            "el perfil mas tarde desde la pantalla principal."
        )
        text.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(text)


class _BasicInfoPage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Datos de la empresa")

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Ej. Mi Empresa S.R.L.")

        self.cuit_edit = QLineEdit()
        self.cuit_edit.setPlaceholderText("CUIT sin puntos ni guiones")

        self.environment_combo = QComboBox()
        self.environment_combo.addItems(["prod", "homo"])

        form = QFormLayout(self)
        form.addRow("Nombre de la empresa:", self.name_edit)
        form.addRow("CUIT representado:", self.cuit_edit)
        form.addRow("Ambiente AFIP:", self.environment_combo)

        self.registerField("name*", self.name_edit)
        self.registerField("cuit*", self.cuit_edit)


class _AfipCredentialsPage(QWizardPage):
    def __init__(self, wizard: "ProfileSetupWizard", parent=None):
        super().__init__(parent)
        self.setTitle("Certificado y clave AFIP")
        self._wizard = wizard

        self.cert_path_edit, cert_row = _path_row(self._browse_cert)
        self.key_path_edit, key_row = _path_row(self._browse_key)
        self.passphrase_edit = QLineEdit()
        self.passphrase_edit.setEchoMode(QLineEdit.EchoMode.Password)

        self.test_button = QPushButton("Probar firma")
        self.test_button.clicked.connect(self._test_signature)

        form = QFormLayout()
        form.addRow("Certificado AFIP (.crt):", cert_row)
        form.addRow("Clave privada AFIP (.key):", key_row)
        form.addRow("Passphrase de la clave (opcional):", self.passphrase_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.test_button)

        self.registerField("cert_path*", self.cert_path_edit)
        self.registerField("key_path*", self.key_path_edit)

    def _browse_cert(self):
        path, _ = QFileDialog.getOpenFileName(self, "Certificado AFIP", "", "Certificados (*.crt *.pem);;Todos (*)")
        if path:
            self.cert_path_edit.setText(path)

    def _browse_key(self):
        path, _ = QFileDialog.getOpenFileName(self, "Clave privada AFIP", "", "Claves (*.key *.pem);;Todos (*)")
        if path:
            self.key_path_edit.setText(path)

    def _test_signature(self):
        profile = self._wizard.build_profile_snapshot(up_to="afip")

        try:
            from afip_arca_sync.afip.wsn_client import build_wsaa_client

            wsaa = build_wsaa_client(profile)
            wsaa.offline_sign_test(service="wscpe")
        except Exception as exc:  # noqa: BLE001 - se muestra el error al usuario
            QMessageBox.critical(self, "Error validando credenciales", str(exc))
            return

        QMessageBox.information(self, "Credenciales OK", "Certificado, clave y firma verificados correctamente.")


class _GoogleSheetsPage(QWizardPage):
    def __init__(self, wizard: "ProfileSetupWizard", parent=None):
        super().__init__(parent)
        self.setTitle("Google Sheets")
        self._wizard = wizard

        self.service_account_edit, sa_row = _path_row(self._browse_service_account)
        self.sheet_id_edit = QLineEdit()
        self.sheet_id_edit.setPlaceholderText("ID de la hoja o pega el link completo de Google Sheets")

        self.verify_button = QPushButton("Verificar conexion")
        self.verify_button.clicked.connect(self._verify_connection)

        form = QFormLayout()
        form.addRow("Service Account de Google (.json):", sa_row)
        form.addRow("Hoja de Google (ID o link):", self.sheet_id_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.verify_button)

        self.registerField("service_account_path*", self.service_account_edit)
        self.registerField("sheet_id*", self.sheet_id_edit)

    def _browse_service_account(self):
        path, _ = QFileDialog.getOpenFileName(self, "Service Account de Google", "", "JSON (*.json)")
        if path:
            self.service_account_edit.setText(path)

    def _verify_connection(self):
        profile = self._wizard.build_profile_snapshot(up_to="sheets")

        try:
            from afip_arca_sync.sheets.client import build_sheets_client

            sheets = build_sheets_client(profile)
            existing = sheets.get_existing_sheet_names()
        except Exception as exc:  # noqa: BLE001 - se muestra el error al usuario
            QMessageBox.critical(self, "Error de conexion", str(exc))
            return

        QMessageBox.information(self, "Conexion OK", f"Se detectaron {len(existing)} hojas: {', '.join(existing)}")


class _SummaryPage(QWizardPage):
    def __init__(self, wizard: "ProfileSetupWizard", parent=None):
        super().__init__(parent)
        self.setTitle("Listo para guardar")
        self._wizard = wizard

        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(self.summary_label)
        layout.addWidget(QLabel("Al hacer clic en \"Finalizar\" se crea el perfil y podes empezar a usarlo."))

    def initializePage(self) -> None:
        profile = self._wizard.build_profile_snapshot(up_to="sheets")
        self.summary_label.setText(
            f"Empresa: {profile.name}\n"
            f"CUIT: {profile.afip_cuit}\n"
            f"Ambiente AFIP: {profile.afip_environment}\n"
            f"Certificado: {profile.afip_cert_path}\n"
            f"Service Account: {profile.google_service_account_path}\n"
            f"Hoja de Google: {profile.google_sheet_id}"
        )


class ProfileSetupWizard(QWizard):
    """Asistente de alta de perfil. `exec()` devuelve QDialog.Accepted si se
    guardo un perfil nuevo; en ese caso, `created_profile` queda seteado."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nuevo perfil - AFIP/ARCA Sync")
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.resize(640, 480)

        self.created_profile: Optional[Profile] = None

        self._basic_page = _BasicInfoPage()
        self._afip_page = _AfipCredentialsPage(self)
        self._sheets_page = _GoogleSheetsPage(self)
        self._summary_page = _SummaryPage(self)

        self.addPage(_WelcomePage())
        self.addPage(self._basic_page)
        self.addPage(self._afip_page)
        self.addPage(self._sheets_page)
        self.addPage(self._summary_page)

        self.accepted.connect(self._on_accepted)

    def build_profile_snapshot(self, up_to: str) -> Profile:
        """Arma un Profile "en progreso" con lo cargado hasta la pagina `up_to`,
        para poder usar los mismos botones de validacion que las pestañas
        normales antes de terminar el asistente."""

        profile = Profile(name=self._basic_page.name_edit.text().strip() or "temp")
        profile.afip_cuit = self._basic_page.cuit_edit.text().strip()
        profile.afip_environment = self._basic_page.environment_combo.currentText()

        if up_to in ("afip", "sheets"):
            profile.afip_cert_path = self._afip_page.cert_path_edit.text().strip()
            profile.afip_key_path = self._afip_page.key_path_edit.text().strip()
            profile.afip_key_passphrase = self._afip_page.passphrase_edit.text()

        if up_to == "sheets":
            profile.google_service_account_path = self._sheets_page.service_account_edit.text().strip()
            profile.google_sheet_id = extract_sheet_id_from_url(self._sheets_page.sheet_id_edit.text().strip())

        return profile

    def _on_accepted(self) -> None:
        self.created_profile = self.build_profile_snapshot(up_to="sheets")
