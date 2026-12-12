"""Envoi des alertes (spec/modules/alertes.md §4) : à chaque administrateur
de l'école, par les canaux qu'il a allumés pour ce thème.

Lancé par le worker de relance (app/relance_worker.py) pour les alertes
ajoutées à leur jour et leur heure ; les modules l'appelleront pour leurs
thèmes (étape 3). Un canal en échec n'empêche pas les autres."""

import html
import logging
from collections.abc import Callable
from datetime import datetime, timezone

from comptes import Comptes, roles
from sqlalchemy import select
from sqlalchemy.orm import Session

from .alerts import REMINDER, choices, to_paris
from .models import AlertNotice, AlertReminder

logger = logging.getLogger(__name__)

MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]

# send_mail(db, org_id, adresse, sujet, texte, html) ; push(db, compte_id, titre, corps).
SendMail = Callable[[Session, int, str, str, str, str], None]
Push = Callable[[Session, int, str, str], None]


def when_label(utc: datetime) -> str:
    """« 15 déc. 9 h » / « 15 déc. 9 h 30 », heure de Paris."""
    d = to_paris(utc)
    return f"{d.day} {MOIS[d.month - 1]} {d.hour} h" + (f" {d.minute:02d}" if d.minute else "")


def school_mail(db: Session, org_id: int, address: str, subject: str, text: str, html_: str) -> None:
    """Une alerte à un administrateur, au nom de l'école, sans copie."""
    from ecoles import mail_ecole

    mail_ecole.envoyer_a_chacun(db, org_id, [address], lambda _a: (subject, text, html_))


def deliver(db: Session, org_id: int, topic: str, title: str, body: str, send_mail: SendMail, push: Push,
            link: str | None = None, urgent: bool = False) -> int:
    """Prévient les administrateurs actuels qui ont allumé ce thème ; rend
    le nombre d'envois faits."""
    admins = {a.id: a for a in Comptes().list_par_role(db, org_id, roles.ADMIN)}
    sent = 0
    for account_id, channels in choices(db, org_id).get(topic, {}).items():
        admin = admins.get(account_id)
        if admin is None:
            continue
        for channel in channels:
            try:
                if channel == "app":
                    db.add(AlertNotice(org_id=org_id, account_id=account_id, text=f"{title} · {body}"[:300], link=link,
                                       urgent=urgent))
                    db.commit()
                elif channel == "push":
                    push(db, account_id, title, body)
                elif channel == "mail":
                    if not admin.email:
                        continue
                    send_mail(db, org_id, admin.email, title, f"{title}\n{body}\n",
                              f"<p><strong>{html.escape(title)}</strong><br>{html.escape(body)}</p>")
                sent += 1
            except Exception:  # noqa: BLE001 (les autres canaux partent quand même)
                db.rollback()
                logger.exception("Alerte « %s » : envoi %s au compte %s en échec", topic, channel, account_id)
    return sent


def send_due(db: Session, send_mail: SendMail, push: Push, now: datetime | None = None) -> int:
    """Les alertes ajoutées dont l'heure est passée, une seule fois chacune."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    due = db.scalars(select(AlertReminder).where(AlertReminder.sent_at.is_(None), AlertReminder.due_at <= now))
    count = 0
    for reminder in list(due):
        # Marquée d'abord : une erreur d'envoi ne la renverra pas toutes les minutes.
        reminder.sent_at = now
        db.commit()
        deliver(db, reminder.org_id, f"{REMINDER}{reminder.id}", reminder.title, when_label(reminder.due_at),
                send_mail, push, urgent=reminder.urgent)
        count += 1
    return count


def notices(db: Session, org_id: int, account_id: int) -> list[AlertNotice]:
    return list(db.scalars(
        select(AlertNotice).where(AlertNotice.org_id == org_id, AlertNotice.account_id == account_id,
                                  AlertNotice.seen_at.is_(None)).order_by(AlertNotice.id)
    ))


def mark_seen(db: Session, org_id: int, account_id: int, notice_id: int) -> bool:
    notice = db.get(AlertNotice, notice_id)
    if notice is None or notice.org_id != org_id or notice.account_id != account_id:
        return False
    notice.seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return True
