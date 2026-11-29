from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from .config import Settings

log = logging.getLogger("supplypulse.alerts")


class Notifier:
    """Always logs; also emails when SMTP settings are configured."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.sent: list[tuple[str, str]] = []

    def send(self, subject: str, body: str) -> None:
        self.sent.append((subject, body))
        log.warning("ALERT: %s - %s", subject, body)
        s = self.settings
        if not (s.smtp_host and s.alert_email_to):
            return
        msg = EmailMessage()
        msg["Subject"] = f"[SupplyPulse] {subject}"
        msg["From"] = s.alert_email_from
        msg["To"] = s.alert_email_to
        msg.set_content(body)
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
                smtp.starttls()
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password or "")
                smtp.send_message(msg)
        except Exception:
            log.exception("failed to send alert email")
