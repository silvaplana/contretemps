"""Tables du module Alertes (spec/modules/alertes.md §5), préfixées `alert_`.

Pourquoi deux tables : un choix de canaux par (organisation, compte, thème),
sans ligne quand rien n'est allumé ; et les alertes ajoutées à la main, dont
le thème est `reminder:<id>` dans `alert_choices`. Les thèmes des modules ne
sont pas en base : ils sont déclarés dans le code (`Module.alert_topics`)."""

from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AlertChoice(Base):
    __tablename__ = "alert_choices"
    __table_args__ = (UniqueConstraint("org_id", "account_id", "topic"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("comptes.id", ondelete="CASCADE"), nullable=False)
    topic: Mapped[str] = mapped_column(String(100), nullable=False)
    # Sous-ensemble de ["mail", "app", "push"], dans cet ordre.
    channels: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class AlertReminder(Base):
    """Une alerte ajoutée par « + Ajouter une alerte » (§2.1) : publique pour
    tous les administrateurs de l'organisation."""

    __tablename__ = "alert_reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # « Alerte » (rouge) ou « Info » (jaune), choisi à l'ajout (§2.1).
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    due_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # UTC, sans fuseau
    created_by: Mapped[int | None] = mapped_column(ForeignKey("comptes.id", ondelete="SET NULL"), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)


class AlertNotice(Base):
    """Une alerte à montrer en bandeau dans l'appli (canal « Appli », §4),
    jusqu'à ce que la personne la ferme."""

    __tablename__ = "alert_notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("comptes.id", ondelete="CASCADE"), nullable=False, index=True)
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    # L'écran que « Voir » ouvre, ex. « admin:helloasso-impayes » (onglet:sous-onglet).
    link: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Bandeau rouge (« Alerte ») ou jaune (« Info »).
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AlertRule(Base):
    """Une alerte décrite avec ses mots (§2.2) : ce que l'assistant a compris
    et sa formule, rejouée chaque jour sans le rappeler. Publique pour tous
    les administrateurs ; son thème est `rule:<id>` dans `alert_choices`."""

    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")  # les mots de la personne
    understood: Mapped[str] = mapped_column(String(1000), nullable=False, default="")  # « J'ai compris : … »
    code: Mapped[str] = mapped_column(Text, nullable=False)  # fonction alertes(donnees, p)
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_by: Mapped[int | None] = mapped_column(ForeignKey("comptes.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)
    # Jour (Paris) où la formule a donné les alertes du jour, et celles qui restent à envoyer :
    # [{"due_at": UTC ISO, "text"}].
    checked_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    pending: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
