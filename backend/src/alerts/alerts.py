"""Le tableau des alertes (spec/modules/alertes.md §2) : thèmes × administrateurs
× canaux, et les alertes ajoutées à la main."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from registry import AlertTopic
from sqlalchemy.orm import Session

from .models import AlertChoice, AlertReminder, AlertRule

CHANNELS = ("mail", "app", "push")
PARIS = ZoneInfo("Europe/Paris")
REMINDER = "reminder:"


class AlertError(ValueError):
    pass


def clean_channels(channels: list[str]) -> list[str]:
    unknown = set(channels) - set(CHANNELS)
    if unknown:
        raise AlertError(f"Canal inconnu : {', '.join(sorted(unknown))}")
    return [c for c in CHANNELS if c in channels]


def to_utc(local: datetime) -> datetime:
    """Une heure de Paris saisie à l'écran → UTC sans fuseau (pour la base)."""
    return local.replace(tzinfo=PARIS).astimezone(timezone.utc).replace(tzinfo=None)


def to_paris(utc: datetime) -> datetime:
    return utc.replace(tzinfo=timezone.utc).astimezone(PARIS).replace(tzinfo=None)


def reminders(db: Session, org_id: int) -> list[AlertReminder]:
    return list(
        db.scalars(select(AlertReminder).where(AlertReminder.org_id == org_id).order_by(AlertReminder.due_at, AlertReminder.id))
    )


def topics(db: Session, org_id: int, declared: list[AlertTopic]) -> list[dict]:
    """Les lignes du tableau : thèmes des modules allumés, puis alertes ajoutées
    par date, puis alertes décrites (§2.2)."""
    rows = [{"key": t.key, "label": t.label, "when": t.when, "urgent": t.urgent} for t in declared]
    for r in reminders(db, org_id):
        rows.append({
            "key": f"{REMINDER}{r.id}", "label": r.title, "when": "", "urgent": r.urgent,
            "reminder": {"id": r.id, "due_at": to_paris(r.due_at).isoformat(timespec="minutes"), "created_by": r.created_by},
        })
    for r in db.scalars(select(AlertRule).where(AlertRule.org_id == org_id).order_by(AlertRule.id)):
        rows.append({
            "key": f"rule:{r.id}", "label": r.title, "when": r.understood, "urgent": r.urgent,
            "rule": {"id": r.id, "description": r.description, "created_by": r.created_by},
        })
    return rows


def choices(db: Session, org_id: int) -> dict[str, dict[int, list[str]]]:
    """{thème: {compte: canaux}}, sans les cases vides."""
    out: dict[str, dict[int, list[str]]] = {}
    for c in db.scalars(select(AlertChoice).where(AlertChoice.org_id == org_id)):
        if c.channels:
            out.setdefault(c.topic, {})[c.account_id] = list(c.channels)
    return out


def set_channels(db: Session, org_id: int, account_id: int, topic: str, channels: list[str]) -> list[str]:
    channels = clean_channels(channels)
    row = db.scalar(
        select(AlertChoice).where(
            AlertChoice.org_id == org_id, AlertChoice.account_id == account_id, AlertChoice.topic == topic
        )
    )
    if row is None:
        row = AlertChoice(org_id=org_id, account_id=account_id, topic=topic, channels=channels)
        db.add(row)
    else:
        row.channels = channels
    db.commit()
    return channels


def add_reminder(
    db: Session, org_id: int, title: str, due_local: datetime, author_id: int | None, channels: list[str],
    urgent: bool = False,
) -> AlertReminder:
    title = title.strip()
    if not title:
        raise AlertError("Écrivez de quoi prévenir.")
    reminder = AlertReminder(org_id=org_id, title=title[:200], due_at=to_utc(due_local), created_by=author_id,
                             urgent=urgent)
    db.add(reminder)
    db.flush()
    if author_id is not None:
        db.add(AlertChoice(org_id=org_id, account_id=author_id, topic=f"{REMINDER}{reminder.id}",
                           channels=clean_channels(channels)))
    db.commit()
    return reminder


def get_reminder(db: Session, reminder_id: int) -> AlertReminder | None:
    return db.get(AlertReminder, reminder_id)


def delete_reminder(db: Session, reminder: AlertReminder) -> None:
    """Efface l'alerte et ses cases (l'écran attend 10 s avant d'appeler : Annuler)."""
    db.execute(delete(AlertChoice).where(AlertChoice.org_id == reminder.org_id,
                                         AlertChoice.topic == f"{REMINDER}{reminder.id}"))
    db.delete(reminder)
    db.commit()
