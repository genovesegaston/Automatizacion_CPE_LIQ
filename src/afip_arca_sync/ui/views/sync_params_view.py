"""Pestaña: parametros de sincronizacion (CPE/LPG) y ventana operativa."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLineEdit, QPlainTextEdit, QSpinBox, QVBoxLayout, QWidget

from afip_arca_sync.config.defaults import DEFAULT_SYNC_PARAMS
from afip_arca_sync.config.profile import Profile


class SyncParamsView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.tipo_cpe_spin = self._spin(0, 999)
        self.sucursal_spin = self._spin(0, 9999)
        self.margen_reproceso_spin = self._spin(0, 100000)
        self.max_rango_auto_spin = self._spin(1, 1000000)
        self.dias_atras_lpg_spin = self._spin(0, 365)

        self.estados_activos_edit = QLineEdit()
        self.estados_activos_edit.setPlaceholderText("Separados por coma. Ej: AC,CF,CO,RE,PA,PO")

        self.cert_fecha_desde_edit = QLineEdit()
        self.cert_fecha_desde_edit.setPlaceholderText("dd/mm/yyyy. Vacio = ultimas campanias + las de CERT y CP")
        self.cert_campanias_atras_spin = self._spin(0, 50)
        self.cert_granos_edit = QLineEdit()
        self.cert_granos_edit.setPlaceholderText("Codigos separados por coma. Vacio = todos los granos")
        self.cert_max_consultas_spin = self._spin(1, 1000000)

        self.start_hour_spin = self._spin(0, 23)
        self.end_hour_spin = self._spin(0, 23)

        self.razon_social_edit = QPlainTextEdit()
        self.razon_social_edit.setPlaceholderText(
            "Una variante de la razon social por linea, tal como aparece en el selector "
            "de representado de ARCA. Ej:\nMI EMPRESA S.R.L.\nMI EMPRESA SRL\nMI EMPRESA"
        )
        self.razon_social_edit.setMaximumHeight(90)

        form = QFormLayout()
        form.addRow("Tipo de CPE:", self.tipo_cpe_spin)
        form.addRow("Sucursal:", self.sucursal_spin)
        form.addRow("Margen de reproceso (nroOrden):", self.margen_reproceso_spin)
        form.addRow("Maximo de consultas por corrida automatica:", self.max_rango_auto_spin)
        form.addRow("Dias hacia atras a consultar en LPG:", self.dias_atras_lpg_spin)
        form.addRow("Estados CPE considerados activos:", self.estados_activos_edit)
        form.addRow("Certificados - fecha desde:", self.cert_fecha_desde_edit)
        form.addRow("Certificados - campanias hacia atras (sin fecha desde):", self.cert_campanias_atras_spin)
        form.addRow("Certificados - granos a buscar:", self.cert_granos_edit)
        form.addRow("Certificados - maximo de consultas por corrida:", self.cert_max_consultas_spin)
        form.addRow("Ventana operativa - desde (hora):", self.start_hour_spin)
        form.addRow("Ventana operativa - hasta (hora):", self.end_hour_spin)
        form.addRow("Razon social en el selector de ARCA:", self.razon_social_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addStretch(1)

    @staticmethod
    def _spin(minimum: int, maximum: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        return spin

    def load_profile(self, profile: Profile) -> None:
        params = {**DEFAULT_SYNC_PARAMS, **profile.sync_params}

        self.tipo_cpe_spin.setValue(int(params.get("tipo_cpe", 0)))
        self.sucursal_spin.setValue(int(params.get("sucursal", 0)))
        self.margen_reproceso_spin.setValue(int(params.get("margen_reproceso", 20)))
        self.max_rango_auto_spin.setValue(int(params.get("max_rango_auto", 1000)))
        self.dias_atras_lpg_spin.setValue(int(params.get("dias_atras_lpg", 10)))
        self.estados_activos_edit.setText(",".join(params.get("estados_activos", [])))
        self.cert_fecha_desde_edit.setText(str(params.get("cert_fecha_desde", "") or ""))
        self.cert_campanias_atras_spin.setValue(int(params.get("cert_campanias_atras", 6)))
        self.cert_granos_edit.setText(",".join(str(g) for g in params.get("cert_granos", []) or []))
        self.cert_max_consultas_spin.setValue(int(params.get("cert_max_consultas", 2000)))

        self.start_hour_spin.setValue(int(profile.operating_hours.get("start_hour", 8)))
        self.end_hour_spin.setValue(int(profile.operating_hours.get("end_hour", 18)))

        self.razon_social_edit.setPlainText("\n".join(profile.arca_razon_social_candidates))

    def apply_to_profile(self, profile: Profile) -> None:
        profile.sync_params = {
            **profile.sync_params,
            "tipo_cpe": self.tipo_cpe_spin.value(),
            "sucursal": self.sucursal_spin.value(),
            "margen_reproceso": self.margen_reproceso_spin.value(),
            "max_rango_auto": self.max_rango_auto_spin.value(),
            "dias_atras_lpg": self.dias_atras_lpg_spin.value(),
            "estados_activos": [
                s.strip().upper() for s in self.estados_activos_edit.text().split(",") if s.strip()
            ],
            "cert_fecha_desde": self.cert_fecha_desde_edit.text().strip(),
            "cert_campanias_atras": self.cert_campanias_atras_spin.value(),
            "cert_granos": [g.strip() for g in self.cert_granos_edit.text().split(",") if g.strip()],
            "cert_max_consultas": self.cert_max_consultas_spin.value(),
        }
        profile.operating_hours = {
            "start_hour": self.start_hour_spin.value(),
            "end_hour": self.end_hour_spin.value(),
        }
        profile.arca_razon_social_candidates = [
            line.strip() for line in self.razon_social_edit.toPlainText().splitlines() if line.strip()
        ]
