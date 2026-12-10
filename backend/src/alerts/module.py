"""Déclaration du module Alertes (spec/core.md §9 bis, spec/modules/alertes.md).
Toujours là, absent de Fonctionnalités (Seb, 10 décembre 2026 : une partie
d'Admin, pas un onglet du bas)."""

from registry import Module, guide_file

from .receiver import AlertsReceiver


def mount(app, core) -> None:
    core.alerts_receiver = AlertsReceiver(core=core, app=app)


MODULE = Module(key="alerts", label="Alertes", mount=mount, guide=guide_file(__file__), technical=True)
