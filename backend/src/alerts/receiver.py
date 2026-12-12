"""Routes du module Alertes (spec/modules/alertes.md §2).

Tout administrateur de l'école lit le tableau. Chacun règle sa colonne ;
l'administrateur principal et le Super User règlent toutes les colonnes."""

from datetime import datetime

from comptes import Compte, rbac, roles
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from registry import alert_topics
from registry.activation import disabled
from sqlalchemy.orm import Session

from db import get_db

from . import alerts, delivery, described


class ChoiceIn(BaseModel):
    topic: str = Field(max_length=100)
    account_id: int
    channels: list[str]


class ReminderIn(BaseModel):
    title: str = Field(max_length=200)
    due_at: datetime  # heure de Paris, sans fuseau
    channels: list[str] = []
    urgent: bool = False  # « Alerte » (rouge) ; sinon « Info » (jaune)


class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(max_length=2000)


class UnderstandIn(BaseModel):
    conversation: list[Turn] = Field(max_length=30)


class RuleIn(BaseModel):
    title: str = Field(max_length=200)
    description: str = Field(max_length=4000)
    understood: str = Field(max_length=1000)
    code: str = Field(max_length=20000)
    urgent: bool = False
    channels: list[str] = []


def _manages_all(caller: Compte | None) -> bool:
    # `caller` est None quand les tests neutralisent le RBAC.
    return caller is None or roles.is_owner(caller) or roles.is_superuser(caller)


class AlertsReceiver:
    def __init__(self, core, app: FastAPI) -> None:
        self.core = core
        app.get("/ecoles/{ecole_id}/alerts")(self.table)
        app.put("/ecoles/{ecole_id}/alerts/choices")(self.choose)
        app.post("/ecoles/{ecole_id}/alerts/reminders", status_code=201)(self.add)
        app.delete("/ecoles/{ecole_id}/alerts/reminders/{reminder_id}", status_code=204)(self.remove)
        # Alertes décrites avec ses mots (§2.2) : comprendre (payant), puis valider.
        app.post("/ecoles/{ecole_id}/alerts/understand")(self.understand)
        app.post("/ecoles/{ecole_id}/alerts/rules", status_code=201)(self.add_rule)
        app.delete("/ecoles/{ecole_id}/alerts/rules/{rule_id}", status_code=204)(self.remove_rule)
        # Canal « Appli » (§4) : les bandeaux de l'appelant, jusqu'à ce qu'il les ferme.
        app.get("/ecoles/{ecole_id}/alerts/notices")(self.my_notices)
        app.post("/ecoles/{ecole_id}/alerts/notices/{notice_id}/seen", status_code=204)(self.seen)

    def _admins(self, db: Session, org_id: int) -> list[Compte]:
        return self.core.comptes_client.list_par_role(db, org_id, roles.ADMIN)

    def table(self, ecole_id: int, db: Session = Depends(get_db), caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        push = self.core.notifications_client
        admins = [
            {"id": a.id, "first_name": a.prenom, "last_name": a.nom,
             "push": bool(push.abonnements_du_compte(db, a.id))}
            for a in self._admins(db, ecole_id)
        ]
        declared = alert_topics(self.core.modules, disabled(db, ecole_id))
        return {
            "admins": admins,
            "topics": alerts.topics(db, ecole_id, declared),
            "choices": alerts.choices(db, ecole_id),
            "me": caller.id if caller is not None else None,
            "manages_all": _manages_all(caller),
        }

    def choose(self, ecole_id: int, data: ChoiceIn, db: Session = Depends(get_db),
               caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        if not any(a.id == data.account_id for a in self._admins(db, ecole_id)):
            raise HTTPException(status_code=404, detail="Administrateur introuvable")
        if caller is not None and caller.id != data.account_id and not _manages_all(caller):
            raise HTTPException(status_code=403, detail="Chacun règle sa colonne ; l’administrateur principal règle toutes les colonnes.")
        try:
            return {"channels": alerts.set_channels(db, ecole_id, data.account_id, data.topic, data.channels)}
        except alerts.AlertError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err

    def add(self, ecole_id: int, data: ReminderIn, db: Session = Depends(get_db),
            caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        try:
            r = alerts.add_reminder(db, ecole_id, data.title, data.due_at.replace(tzinfo=None),
                                    caller.id if caller is not None else None, data.channels, data.urgent)
        except alerts.AlertError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err
        return {"key": f"{alerts.REMINDER}{r.id}", "id": r.id}

    def remove(self, ecole_id: int, reminder_id: int, db: Session = Depends(get_db),
               caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        reminder = alerts.get_reminder(db, reminder_id)
        if reminder is None or reminder.org_id != ecole_id:
            raise HTTPException(status_code=404, detail="Alerte introuvable")
        alerts.delete_reminder(db, reminder)

    def my_notices(self, ecole_id: int, db: Session = Depends(get_db),
                   caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        if caller is None:
            return []
        return [{"id": n.id, "text": n.text, "link": n.link, "urgent": n.urgent} for n in delivery.notices(db, ecole_id, caller.id)]

    def seen(self, ecole_id: int, notice_id: int, db: Session = Depends(get_db),
             caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        if caller is None or not delivery.mark_seen(db, ecole_id, caller.id, notice_id):
            raise HTTPException(status_code=404, detail="Alerte introuvable")

    def _postal_code(self, db: Session, ecole_id: int) -> str | None:
        from ecoles.models import Ecole

        ecole = db.get(Ecole, ecole_id)
        return ecole.code_postal if ecole is not None else None

    def understand(self, ecole_id: int, data: UnderstandIn, db: Session = Depends(get_db),
                   caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        try:
            return self.core.alert_understander.understand(
                db, ecole_id, self._postal_code(db, ecole_id), [t.model_dump() for t in data.conversation]
            )
        except alerts.AlertError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err

    def add_rule(self, ecole_id: int, data: RuleIn, db: Session = Depends(get_db),
                 caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        try:
            r = described.add_rule(
                db, ecole_id, self._postal_code(db, ecole_id), title=data.title, description=data.description,
                understood=data.understood, code=data.code, urgent=data.urgent,
                author_id=caller.id if caller is not None else None, channels=data.channels,
            )
        except alerts.AlertError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err
        return {"key": f"{described.RULE}{r.id}", "id": r.id}

    def remove_rule(self, ecole_id: int, rule_id: int, db: Session = Depends(get_db),
                    caller: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(caller, ecole_id)
        rule = described.get_rule(db, rule_id)
        if rule is None or rule.org_id != ecole_id:
            raise HTTPException(status_code=404, detail="Alerte introuvable")
        described.delete_rule(db, rule)
