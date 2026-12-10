"""Déclaration du module Alertes (spec/core.md §9 bis, spec/modules/alertes.md).
Éteint par défaut : une école le coche dans Fonctionnalités."""

from registry import Module, guide_file

from .receiver import AlertsReceiver


def mount(app, core) -> None:
    core.alerts_receiver = AlertsReceiver(core=core, app=app)


MODULE = Module(key="alerts", label="Alertes", mount=mount, guide=guide_file(__file__), enabled_by_default=False)
