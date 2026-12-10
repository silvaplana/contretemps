"""Module Alertes (spec/modules/alertes.md) : prévenir les administrateurs
par mail, dans l'appli ou par notification externe, thème par thème."""

from .models import AlertChoice, AlertReminder

__all__ = ["AlertChoice", "AlertReminder"]
