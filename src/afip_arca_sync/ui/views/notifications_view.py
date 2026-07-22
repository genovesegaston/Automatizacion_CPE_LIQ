"""Pestaña: alertas de fallos de sincronizacion."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLineEdit, QVBoxLayout, QWidget

from afip_arca_sync.config.profile import Profile


class NotificationsView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.webhook_edit = QLineEdit()
        self.webhook_edit.setPlaceholderText("https://chat.googleapis.com/v1/spaces/.../messages?key=...")

        self.emails_edit = QLineEdit()
        self.emails_edit.setPlaceholderText("separados por coma (informativo; el envio por email no esta implementado)")

        form = QFormLayout()
        form.addRow("Webhook de Google Chat:", self.webhook_edit)
        form.addRow("Emails de alerta:", self.emails_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addStretch(1)

    def load_profile(self, profile: Profile) -> None:
        self.webhook_edit.setText(profile.google_chat_webhook_url)
        self.emails_edit.setText(", ".join(profile.alert_emails))

    def apply_to_profile(self, profile: Profile) -> None:
        profile.google_chat_webhook_url = self.webhook_edit.text().strip()
        profile.alert_emails = [e.strip() for e in self.emails_edit.text().split(",") if e.strip()]
