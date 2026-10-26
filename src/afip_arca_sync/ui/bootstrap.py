"""Primer arranque: descarga el navegador de Playwright si todavia falta.

Dentro de un ejecutable generado con PyInstaller no hay un interprete de
Python real detras de `sys.executable` (apunta al propio .exe empaquetado),
por lo que no se puede invocar `python -m playwright install` como en un
entorno de desarrollo normal. En cambio, se invoca directamente el driver
de Playwright (node.exe + su cli.js) que la libreria resuelve via
`compute_driver_executable()` y que queda incluido en el build gracias a
`collect_data_files("playwright")` en el .spec de PyInstaller.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QProcess, QProcessEnvironment
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from afip_arca_sync.config import paths

MARKER_FILENAME = ".setup_complete"


def _marker_path() -> Path:
    return paths.get_home_dir() / MARKER_FILENAME


def is_first_run() -> bool:
    return not _marker_path().exists()


def mark_setup_complete() -> None:
    _marker_path().write_text("ok", encoding="utf-8")


def _driver_env_to_qprocess_env(env: dict) -> QProcessEnvironment:
    qenv = QProcessEnvironment.systemEnvironment()
    for key, value in env.items():
        qenv.insert(key, value)
    return qenv


class FirstRunSetupDialog(QDialog):
    """Descarga el navegador Chromium que usa Playwright para consultar ARCA."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Preparando AFIP/ARCA Sync")
        self.setModal(True)
        self.resize(560, 360)

        self._succeeded = False
        self._process: Optional[QProcess] = None

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)

        self.progress_bar = QProgressBar()

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)

        self.retry_button = QPushButton("Reintentar")
        self.retry_button.clicked.connect(self._start)
        self.retry_button.setVisible(False)

        self.close_button = QPushButton("Cerrar")
        self.close_button.setVisible(False)

        buttons = QDialogButtonBox()
        buttons.addButton(self.retry_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.close_button, QDialogButtonBox.ButtonRole.RejectRole)

        layout = QVBoxLayout(self)
        layout.addWidget(self.status_label)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.log_view)
        layout.addWidget(buttons)

        self._start()

    def succeeded(self) -> bool:
        return self._succeeded

    def reject(self) -> None:
        if self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
        super().reject()

    def _start(self) -> None:
        self.setWindowTitle("Preparando AFIP/ARCA Sync")
        self.retry_button.setVisible(False)
        self.close_button.setVisible(False)
        self.close_button.setText("Cerrar")
        try:
            self.close_button.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self.close_button.clicked.connect(self.reject)

        self.progress_bar.setRange(0, 0)
        self.log_view.clear()
        self.status_label.setText(
            "Descargando el navegador necesario para consultar ARCA.\n"
            "Esto puede tardar unos minutos y requiere conexion a internet "
            "(solo se hace una vez)."
        )

        try:
            from playwright._impl._driver import compute_driver_executable, get_driver_env
        except ImportError as exc:
            self._on_failed(f"No se encontro el modulo de Playwright: {exc}")
            return

        node_path, cli_path = compute_driver_executable()
        if not Path(node_path).exists() or not Path(cli_path).exists():
            self._on_failed(
                "No se encontro el driver de Playwright dentro de la instalacion. "
                "Reinstale la aplicacion desde el instalador oficial."
            )
            return

        self._process = QProcess(self)
        self._process.setProcessEnvironment(_driver_env_to_qprocess_env(get_driver_env()))
        self._process.readyReadStandardOutput.connect(self._on_output)
        self._process.readyReadStandardError.connect(self._on_output)
        self._process.finished.connect(self._on_finished)
        self._process.start(node_path, [cli_path, "install", "chromium"])

    def _on_output(self) -> None:
        if self._process is None:
            return
        chunk = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        chunk += bytes(self._process.readAllStandardError()).decode("utf-8", errors="replace")
        if chunk.strip():
            self.log_view.appendPlainText(chunk.rstrip())

    def _on_finished(self, exit_code: int, _exit_status) -> None:
        if exit_code == 0:
            self._succeeded = True
            mark_setup_complete()
            self.setWindowTitle("AFIP/ARCA Sync - Preparacion completa")
            self.status_label.setText("Listo. La aplicacion esta preparada para usarse.")
            self.progress_bar.setRange(0, 1)
            self.progress_bar.setValue(1)
            self.close_button.setText("Continuar")
            try:
                self.close_button.clicked.disconnect()
            except (TypeError, RuntimeError):
                pass
            self.close_button.clicked.connect(self.accept)
            self.close_button.setVisible(True)
        else:
            self._on_failed(f"La descarga termino con un error (codigo {exit_code}).")

    def _on_failed(self, message: str) -> None:
        self.setWindowTitle("AFIP/ARCA Sync - No se pudo completar la preparacion")
        self.status_label.setText(f"{message}\nVerifique su conexion a internet y reintente.")
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.retry_button.setVisible(True)
        self.close_button.setVisible(True)


def run_first_time_setup_if_needed(parent: Optional[QWidget] = None) -> None:
    """Muestra el dialogo de primer arranque si todavia no se completo la preparacion."""

    if not is_first_run():
        return

    FirstRunSetupDialog(parent).exec()


def run_setup_dialog(parent: Optional[QWidget] = None) -> None:
    """Corre el dialogo de preparacion sin importar si ya se habia completado antes.

    Util para el menu "Verificar instalacion / reinstalar componentes".
    """

    FirstRunSetupDialog(parent).exec()
