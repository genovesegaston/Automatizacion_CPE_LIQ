"""Punto de entrada de la interfaz grafica de configuracion (PySide6)."""

from __future__ import annotations

import sys


def main() -> None:
    from PySide6.QtWidgets import QApplication

    from afip_arca_sync.ui.bootstrap import run_first_time_setup_if_needed
    from afip_arca_sync.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("AFIP/ARCA Sync - Configurador")

    run_first_time_setup_if_needed()

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
