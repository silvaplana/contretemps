"""Table `org_helloasso` : la connexion HelloAsso d'une organisation (une
ligne au plus). La clé secrète est chiffrée (securite/chiffrement.py)."""

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OrgHelloAsso(Base):
    __tablename__ = "org_helloasso"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, unique=True)
    client_id: Mapped[str] = mapped_column(String(200), nullable=False)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # L'association trouvée par le test (nom affiché, slug des appels).
    org_name: Mapped[str] = mapped_column(String(255), nullable=False)
    org_slug: Mapped[str] = mapped_column(String(255), nullable=False)
    connected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)
    # « Déconnecter » garde la ligne (Annuler 10 s) : seulement éteinte.
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Spec §7.5 and §7.10, both off by default (Sambo Admin does it while it
    # runs): check the files of each new member, and tell the admins.
    check_files: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    notify_new: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")


class SeasonHelloAsso(Base):
    """La campagne HelloAsso d'une saison (spec/modules/helloasso.md §3) :
    le formulaire dont les questions sont les champs de la fiche."""

    __tablename__ = "season_helloasso"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False)
    season_id: Mapped[int] = mapped_column(ForeignKey("saisons.id"), nullable=False, unique=True)
    # Le choix de la saison (spec/modules/helloasso.md §8) : `master`
    # « HelloAsso fait tout » (la campagne ci-dessous), `payment` « L'appli
    # fait tout, HelloAsso encaisse » (pas de campagne : formulaire vide).
    # Pas de ligne = sans HelloAsso.
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="master")
    # Nature HelloAsso (`Membership`, `Event`...) et identifiant du formulaire.
    form_type: Mapped[str] = mapped_column(String(30), nullable=False)
    form_slug: Mapped[str] = mapped_column(String(255), nullable=False)
    form_name: Mapped[str] = mapped_column(String(255), nullable=False)
    chosen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)
    # Étape 3 (synchronisation).
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HelloAssoRegistration(Base):
    """Un inscrit de la campagne (une ligne de commande HelloAsso) et la
    fiche de la saison qu'il est devenu (spec/modules/helloasso.md §4).
    L'identifiant HelloAsso évite de recopier deux fois ; la formule, le
    code promo et les paiements sont gardés tels que HelloAsso les donne."""

    __tablename__ = "helloasso_registrations"
    __table_args__ = (UniqueConstraint("season_id", "item_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False)
    season_id: Mapped[int] = mapped_column(ForeignKey("saisons.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(40), nullable=False)
    order_id: Mapped[str] = mapped_column(String(40), nullable=False)
    member_id: Mapped[int | None] = mapped_column(ForeignKey("comptes.id"), nullable=True, index=True)
    first_name: Mapped[str] = mapped_column(String(255), nullable=False)
    last_name: Mapped[str] = mapped_column(String(255), nullable=False)
    payer_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Prénom et nom du payeur (fiche de l'adhérent, spec §7.3).
    payer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tier_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Centimes.
    amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discount_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # État HelloAsso de la ligne : `Processed`, ou résiliée (CANCELLED de
    # sync.py), gardée et grisée « Résilié » (spec §7.1).
    state: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    order_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # [{amount (centimes), date, state, means, installment, cash_out_state,
    # cash_out_date}] : payés ou à venir.
    payments: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Les réponses au formulaire telles que HelloAsso les donne
    # [{id, name, type, answer}] : pour un fichier (photo, certificat),
    # l'adresse du fichier chez HelloAsso, jamais le fichier (spec §7.3).
    answers: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # « Plus sur HelloAsso » : la ligne a disparu ou a été annulée ; la
    # fiche reste, l'admin décide.
    gone_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)


class HelloAssoMail(Base):
    """A mail sent to a member from the members table (spec §7.6), sent or
    failed. Filed under the HelloAsso id of the membership (`item_id`), with
    a copy of the name and address at the time: the log stays readable if
    the member disappears from HelloAsso (Sambo Admin, `member_mails`)."""

    __tablename__ = "helloasso_mails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    first_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    last_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    to_email: Mapped[str] = mapped_column(String(255), nullable=False)
    cc: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # The reason when the mail did not leave (None: sent).
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)


class HelloAssoSms(Base):
    """A text message prepared in the phone's SMS app (spec §7.6): the app
    knows it was prepared, not that it left."""

    __tablename__ = "helloasso_sms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    first_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    last_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(40), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    prepared_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)


class HelloAssoTemplate(Base):
    """A preset message of the school, for mails (`kind` « mail », with a
    subject) or text messages (« sms »)."""

    __tablename__ = "helloasso_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)


class HelloAssoCheck(Base):
    """The check of a member's files (spec §7.5, Sambo Admin `member_checks`):
    `status` « ok », « problem » or « error » (the call failed), the reasons,
    and the cumulated cost of the calls (dollars). « Valider le dossier »
    sets `manual`: the file counts as OK and is not checked again; undoing it
    gives back the reasons. Nothing of the documents is kept."""

    __tablename__ = "helloasso_checks"
    __table_args__ = (UniqueConstraint("org_id", "item_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(40), nullable=False)
    first_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    last_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    issues: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    checked_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)


class HelloAssoUnpaidCase(Base):
    """The file of one unpaid instalment (spec §7.4 bis, Seb, 1 December
    2026): opened when an instalment's day has passed without payment, kept
    until « Classer le dossier », even once paid. `installment` is the
    instalment's HelloAsso number (or its day when it has none)."""

    __tablename__ = "helloasso_unpaid_cases"
    __table_args__ = (UniqueConstraint("season_id", "item_id", "installment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("saisons.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(40), nullable=False)
    installment: Mapped[str] = mapped_column(String(20), nullable=False)
    # A copy, readable if the member leaves HelloAsso.
    first_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    last_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    due_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opened_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)
    # Seen paid by the synchronisation.
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # The secret of the links of the mail and the text message (pay by card,
    # one-click replies), made with the first message.
    token: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    # The last HelloAsso payment link opened from it (solution 2).
    checkout_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class HelloAssoCaseEvent(Base):
    """One line of a file's log: « mail », « sms », « comment », « paid »,
    « closed », « reopened ». `author`: the name of whoever did it."""

    __tablename__ = "helloasso_case_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("helloasso_unpaid_cases.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    author: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    subject: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # A mail that did not leave.
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)


class HelloAssoReminder(Base):
    """« Message de relance » of a school (one row at most): the mailbox it
    is sent from (a box of the Messagerie's Mail; None: the app's mail),
    who signs, and the preset mail and text message."""

    __tablename__ = "helloasso_reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("ecoles.id"), nullable=False, unique=True)
    box_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sign_treasurer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sign_president: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sign_secretary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sms: Mapped[str] = mapped_column(Text, nullable=False)
