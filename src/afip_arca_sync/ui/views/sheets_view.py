"""Pestaña: hoja de Google Sheets vinculada y mapeo de nombres de tabs."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from afip_arca_sync.config.defaults import DEFAULT_SHEET_NAMES
from afip_arca_sync.config.profile import Profile, extract_sheet_id_from_url

ROLE_LABELS = {
    "cp": "Cartas de Porte (CP)",
    "lpg": "Liquidaciones Primarias (LPG)",
    "lsg": "Liquidaciones Secundarias (LSG)",
    "log": "Log de sincronizacion",
    "control": "Parametros de control",
    "config": "Configuracion",
    "cpe_lector": "Vista operativa CPE (cpe_lector)",
    "lpg_lector": "Vista operativa LPG (LPG_LECTOR)",
    "padron_cuit": "Cache de razones sociales (padron_cuit)",
    "dic_granos": "Diccionario de granos",
    "dic_localidades": "Diccionario de localidades",
    "cert": "Certificados de granos (CERT)",
    "cert_ctg": "Cartas de porte de cada certificado (CERT_CTG)",
    "cert_lector": "Vista operativa certificados (CERT_LECTOR)",
    "trazabilidad": "Trazabilidad CP -> certificado -> liquidacion",
    "dic_codigos": "Diccionario de codigos (tipos, estados, grados)",
    "dic_plantas": "Diccionario de plantas de acopio",
}

TARGET_LABELS = [("prod", "Produccion"), ("test", "Test (hoja de prueba)")]


class SheetsView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.sheet_id_edit = QLineEdit()
        self.sheet_id_edit.setPlaceholderText("ID de la hoja o pega el link completo de Google Sheets")

        self.sheet_id_test_edit = QLineEdit()
        self.sheet_id_test_edit.setPlaceholderText("Opcional: copia de la hoja para probar antes de migrar a produccion")

        self.sheet_target_combo = QComboBox()
        for value, label in TARGET_LABELS:
            self.sheet_target_combo.addItem(label, value)

        form = QFormLayout()
        form.addRow("Hoja de Google (ID o link):", self.sheet_id_edit)
        form.addRow("Hoja de Google de TEST (ID o link):", self.sheet_id_test_edit)
        form.addRow("Hoja destino activa:", self.sheet_target_combo)

        self.table = QTableWidget(len(DEFAULT_SHEET_NAMES), 2)
        self.table.setHorizontalHeaderLabels(["Contenido", "Nombre real del tab en tu hoja"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)

        self._roles = list(DEFAULT_SHEET_NAMES.keys())
        for row, role in enumerate(self._roles):
            label_item = QTableWidgetItem(ROLE_LABELS.get(role, role))
            label_item.setFlags(label_item.flags() & ~label_item.flags())  # read-only
            self.table.setItem(row, 0, label_item)
            self.table.setItem(row, 1, QTableWidgetItem(DEFAULT_SHEET_NAMES[role]))

        self.verify_button = QPushButton("Verificar conexion")
        self.verify_button.clicked.connect(self._verify_connection)

        self.setup_button = QPushButton("Inicializar/verificar estructura de hojas")
        self.setup_button.clicked.connect(self._setup_workbook)

        buttons_row = QHBoxLayout()
        buttons_row.addWidget(self.verify_button)
        buttons_row.addWidget(self.setup_button)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table)
        layout.addLayout(buttons_row)

    def load_profile(self, profile: Profile) -> None:
        self.sheet_id_edit.setText(profile.google_sheet_id)
        self.sheet_id_test_edit.setText(profile.google_sheet_id_test)
        index = self.sheet_target_combo.findData(profile.sheet_target)
        self.sheet_target_combo.setCurrentIndex(index if index >= 0 else 0)
        for row, role in enumerate(self._roles):
            name = profile.sheet_names.get(role, DEFAULT_SHEET_NAMES[role])
            self.table.item(row, 1).setText(name)

    def apply_to_profile(self, profile: Profile) -> None:
        profile.google_sheet_id = extract_sheet_id_from_url(self.sheet_id_edit.text().strip())
        profile.google_sheet_id_test = extract_sheet_id_from_url(self.sheet_id_test_edit.text().strip())
        profile.sheet_target = self.sheet_target_combo.currentData() or "prod"
        for row, role in enumerate(self._roles):
            profile.sheet_names[role] = self.table.item(row, 1).text().strip() or DEFAULT_SHEET_NAMES[role]

    def _current_profile(self) -> Profile:
        profile = Profile(name="temp")
        self.apply_to_profile(profile)
        return profile

    def _verify_connection(self) -> None:
        profile = self._current_profile()

        if not profile.google_service_account_path or not profile.google_sheet_id:
            QMessageBox.warning(self, "Faltan datos", "Completa el Service Account (pestaña Credenciales) y el ID de la hoja.")
            return

        try:
            from afip_arca_sync.sheets.client import build_sheets_client

            sheets = build_sheets_client(profile)
            existing = sheets.get_existing_sheet_names()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Error de conexion", str(exc))
            return

        QMessageBox.information(self, "Conexion OK", f"Se detectaron {len(existing)} hojas: {', '.join(existing)}")

    def _setup_workbook(self) -> None:
        profile = self._current_profile()

        try:
            from afip_arca_sync.sheets.client import build_sheets_client

            sheets = build_sheets_client(profile)
            sheets.setup_operational_workbook(profile.sheet_names)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Error inicializando estructura", str(exc))
            return

        QMessageBox.information(self, "Listo", "Estructura de hojas verificada/creada correctamente.")
