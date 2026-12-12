"""Déclaration du module Alertes (spec/core.md §9 bis, spec/modules/alertes.md).
Toujours là, absent de Fonctionnalités (Seb, 10 décembre 2026 : une partie
d'Admin, pas un onglet du bas)."""

from registry import Module, guide_file

from .delivery import deliver, school_mail
from .receiver import AlertsReceiver


def mount(app, core) -> None:
    core.alerts_receiver = AlertsReceiver(core=core, app=app)
    # Pour les modules (spec/modules/alertes.md §3) : core.alert(db, org_id,
    # thème, titre, détail, link=écran de « Voir ») prévient les administrateurs
    # qui l'ont allumé.
    push = core.notifications_client.envoyer_a_compte

    def alert(db, org_id, topic, title, body, link=None):
        # Le niveau (Alerte / Info) est celui que le module a déclaré pour ce thème.
        urgent = any(t.urgent for m in core.modules for t in m.alert_topics if t.key == topic)
        return deliver(db, org_id, topic, title, body, school_mail, push, link=link, urgent=urgent)

    core.alert = alert


MODULE = Module(key="alerts", label="Alertes", mount=mount, guide=guide_file(__file__), technical=True)
