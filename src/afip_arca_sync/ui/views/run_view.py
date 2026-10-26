"""Pestaña: ejecucion manual de los pasos de sincronizacion.

Lanza el mismo CLI (`afip_arca_sync.cli`) que usa el programador de tareas
del sistema operativo, como subproceso, para no duplicar logica entre la UI
y la automatizacion programada.
"""

from __future__ import annotations

import sys
from typing import List, Optional

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from afip_arca_sync.config.profile import Profile


class RunView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self._profile: Optional[Profile] = None
        self._process: Optional[QProcess] = None

        self.status_label = QLabel("Ningun perfil seleccionado.")

        self.headless_checkbox = QCheckBox("Ejecutar Playwright (LPG Web) en modo headless")
        self.headless_checkbox.setChecked(True)

        self.test_sheet_checkbox = QCheckBox("Escribir en la hoja de TEST (no toca la hoja de produccion)")

        buttons = [
            ("Ejecutar todo (CPE + padron + LPG + certificados + TRAZABILIDAD)", self._run_all),
            ("Sincronizar CPE (automatico)", self._run_sync_cpe_auto),
            ("Actualizar padron_cuit desde CP", self._run_sync_padron_from_cp),
            ("Sincronizar LPG Web (automatico)", self._run_sync_lpg_web_auto),
            ("Actualizar padron_cuit desde LPG", self._run_sync_padron_from_lpg),
            ("Actualizar cpe_lector", self._run_update_cpe_lector),
            ("Actualizar LPG_LECTOR", self._run_update_lpg_lector),
            ("Sincronizar certificados (automatico)", self._run_sync_cert_auto),
            ("Actualizar padron_cuit desde CERT", self._run_sync_padron_from_cert),
            ("Actualizar CERT_LECTOR", self._run_update_cert_lector),
            ("Actualizar TRAZABILIDAD", self._run_update_trazabilidad),
            ("Sincronizar diccionario de codigos", self._run_sync_dic_codigos),
            ("Diagnostico de certificados (Fase 0)", self._run_inspect_cert_raw),
            ("Copiar datos base PROD -> TEST", self._run_copy_prod_to_test),
            ("Migrar certificados TEST -> PROD", self._run_copy_test_to_prod),
            ("Verificar credenciales", self._run_check_credentials),
        ]

        grid = QGridLayout()
        for index, (label, slot) in enumerate(buttons):
            button = QPushButton(label)
            button.clicked.connect(slot)
            grid.addWidget(button, index // 2, index % 2)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)

        layout = QVBoxLayout(self)
        layout.addWidget(self.status_label)
        layout.addWidget(self.headless_checkbox)
        layout.addWidget(self.test_sheet_checkbox)
        layout.addLayout(grid)
        layout.addWidget(QLabel("Salida:"))
        layout.addWidget(self.log_view, stretch=1)

    def set_profile(self, profile: Optional[Profile]) -> None:
        self._profile = profile
        self.status_label.setText(f"Perfil activo: {profile.name}" if profile else "Ningun perfil seleccionado.")
        self.test_sheet_checkbox.setChecked(bool(profile and profile.sheet_target == "test"))

    def _run_all(self):
        self._run(["run-all"] + ([] if self.headless_checkbox.isChecked() else ["--no-headless"]))

    def _run_sync_cpe_auto(self):
        self._run(["sync-cpe-auto"])

    def _run_sync_padron_from_cp(self):
        self._run(["sync-padron-from-cp"])

    def _run_sync_lpg_web_auto(self):
        args = ["sync-lpg-web-auto"]
        if self.headless_checkbox.isChecked():
            args.append("--headless")
        self._run(args)

    def _run_sync_padron_from_lpg(self):
        self._run(["sync-padron-from-lpg"])

    def _run_update_cpe_lector(self):
        self._run(["update-cpe-lector"])

    def _run_update_lpg_lector(self):
        self._run(["update-lpg-lector"])

    def _run_check_credentials(self):
        self._run(["check-credentials"])

    def _run_sync_cert_auto(self):
        self._run(["sync-cert-auto"])

    def _run_sync_padron_from_cert(self):
        self._run(["sync-padron-from-cert"])

    def _run_update_cert_lector(self):
        self._run(["update-cert-lector"])

    def _run_update_trazabilidad(self):
        self._run(["update-trazabilidad"])

    def _run_sync_dic_codigos(self):
        self._run(["sync-dic-codigos"])

    def _run_inspect_cert_raw(self):
        self._run(["inspect-cert-raw"])

    def _run_copy_prod_to_test(self):
        if self._confirm("Se reemplazaran los tabs base (CP, LPG, padron, diccionarios) de la hoja de TEST con los de produccion."):
            self._run(["copy-sheets", "--from", "prod", "--to", "test"], use_target=False)

    def _run_copy_test_to_prod(self):
        if self._confirm(
            "Se reemplazaran en la hoja de PRODUCCION los tabs de certificados "
            "(CERT, CERT_CTG, CERT_LECTOR, TRAZABILIDAD, dic_codigos, dic_plantas, padron_cuit) "
            "con los de la hoja de TEST."
        ):
            self._run(["copy-sheets", "--from", "test", "--to", "prod", "--confirm"], use_target=False)

    def _confirm(self, message: str) -> bool:
        answer = QMessageBox.question(self, "Confirmar copia de hojas", message + "\n\n¿Continuar?")
        return answer == QMessageBox.StandardButton.Yes

    def _run(self, extra_args: List[str], use_target: bool = True) -> None:
        if self._profile is None:
            self.log_view.appendPlainText("Seleccione un perfil antes de ejecutar un paso.")
            return

        if self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning:
            self.log_view.appendPlainText("Ya hay una ejecucion en curso. Espere a que termine.")
            return

        args = ["-m", "afip_arca_sync.cli", *extra_args, "--profile", self._profile.slug]
        if use_target:
            args += ["--sheet-target", "test" if self.test_sheet_checkbox.isChecked() else "prod"]

        self.log_view.appendPlainText(f"$ {sys.executable} {' '.join(args)}")

        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(lambda: self._on_output(process))
        process.finished.connect(lambda code, status: self.log_view.appendPlainText(f"[proceso finalizado, codigo={code}]"))
        process.start(sys.executable, args)

        self._process = process

    def _on_output(self, process: QProcess) -> None:
        data = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if data:
            self.log_view.appendPlainText(data.rstrip("\n"))
