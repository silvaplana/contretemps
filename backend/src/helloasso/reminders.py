"""Unpaid instalments and their reminders (spec/modules/helloasso.md §7.4 bis,
Seb, 1 December 2026): in Admin › À encaisser, one file per unpaid
instalment, with its status, a mail or a text message filled from the
school's « Message de relance », comments, and a log; « Classer le dossier »
puts it away. Everything is filed by season and by the instalment of a
membership (`item_id`, HelloAsso number)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone

from comptes import Compte, rbac
from ecoles.models import Ecole
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from saisons import Saison, saison_courante_id
from saisons.portee import saison_demandee
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import get_db

from .checks import ADULT_AGE, age
from .contact import ContactError, SendMail, phone, prepare_sms, send_mail
from .models import HelloAssoCaseEvent, HelloAssoRegistration, HelloAssoReminder, HelloAssoUnpaidCase
from .stats import PAID, REFUNDED
from .sync import is_cancelled

# Where the member regularises a refused instalment himself (solution 1).
HELLOASSO_SPACE = "https://www.helloasso.com"
SOLUTION_1 = (
    "Solution 1 : dans le mail « Échec de paiement » de HelloAsso, ou dans votre espace HelloAsso "
    f"({HELLOASSO_SPACE}, Se connecter › Mes paiements), cliquez sur « Régulariser mon paiement »."
)

# The words filled for each person, as the screen inserts them.
FIELDS = ("{bonjour}", "{prénom}", "{élève}", "{montant}", "{date}", "{saison}", "{solution 1}", "{solution 3}",
          "{signature}")


def reference(case) -> str:
    """The label of a transfer for this file, the same in the mail and in
    the bank: what lets the accounts find it (« COTISATION MARTIN R12 »)."""
    import unicodedata

    name = unicodedata.normalize("NFKD", case.last_name or "").encode("ascii", "ignore").decode().upper()
    return " ".join(f"COTISATION {name} R{case.id}".split())


def solution_3(iban: str | None, amount: str, label: str) -> str:
    """A transfer to the school's account (Seb, 1 December 2026): only if
    the other solutions did not work. The IBAN of Admin › École."""
    if not iban:
        return ""
    groups = " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
    return (
        "Solution 3, seulement si les autres n'ont pas marché : un virement de "
        f"{amount} sur le compte de l'association, IBAN {groups}, avec exactement ce libellé : {label}"
    )

DEFAULT_SUBJECT = "Rappel important : votre cotisation {saison}"
DEFAULT_BODY = """{bonjour}

Nous faisons le point sur les adhésions de la saison {saison} : le paiement de {montant} prévu le {date} pour {élève} a été refusé par la banque.

Pour des raisons d'assurance et de bon fonctionnement de l'association, l'accès aux cours n'est plus possible sans une adhésion à jour.

Pour continuer les cours, merci de régulariser votre situation avant la prochaine séance.

{solution 1}

{solution 3}

Si vous avez décidé d'arrêter, merci de nous le confirmer en répondant à ce mail, afin que nous puissions clôturer votre dossier et libérer votre place.

Si le paiement est parti ces derniers jours, ne tenez pas compte de ce message. En cas de difficulté, contactez-nous rapidement pour que nous en discutions.

Merci de votre compréhension.

{signature}"""
DEFAULT_SMS = (
    "{bonjour} le paiement de {montant} prévu le {date} pour {élève} a été refusé. Merci de le régulariser "
    "dans votre espace HelloAsso (Mes paiements › Régulariser mon paiement). {signature}"
)

# Bureau functions that can sign, as groups/board.py names them.
SIGNERS = {"treasurer": "Trésorier·e", "president": "Président·e"}

MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _key(p: dict) -> str:
    return str(p.get("installment") or (p.get("date") or "")[:10])


def euros(cents: int) -> str:
    text = f"{cents / 100:,.2f}".replace(",", " ").replace(".", ",")
    return f"{text} €"


def day(iso: str | None) -> str:
    try:
        d = date.fromisoformat((iso or "")[:10])
    except ValueError:
        return ""
    return f"{d.day} {MONTHS[d.month - 1]}"


@dataclass
class Mailboxes:
    """The school's mailboxes, from the Messagerie's Mail (another module,
    plugged by the app, helloasso_contretemps): `boxes(db, org_id)` ->
    [{id, name, address}], `sender(box_id)` -> a SendMail through that box.
    Empty: only the app's mail."""

    boxes: Callable[[Session, int], list[dict]] | None = None
    sender: Callable[[int], SendMail] | None = None

    def list(self, db: Session, org_id: int) -> list[dict]:
        return self.boxes(db, org_id) if self.boxes else []


# --- Files ---


def refresh(db: Session, org_id: int, season_id: int, today: date | None = None) -> None:
    """Opens a file for each instalment whose day has passed without payment
    (refused, or never tried) of a membership not cancelled, and notes the
    open files paid since. No commit."""
    today_iso = (today or date.today()).isoformat()
    cases = {
        (c.item_id, c.installment): c
        for c in db.scalars(
            select(HelloAssoUnpaidCase).where(
                HelloAssoUnpaidCase.org_id == org_id, HelloAssoUnpaidCase.season_id == season_id
            )
        )
    }
    for r in db.scalars(
        select(HelloAssoRegistration).where(
            HelloAssoRegistration.org_id == org_id,
            HelloAssoRegistration.season_id == season_id,
            HelloAssoRegistration.gone_at.is_(None),
        )
    ):
        for p in r.payments or []:
            case = cases.get((r.item_id, _key(p)))
            state = p.get("state")
            if case is not None:
                if case.paid_at is None and state in PAID:
                    case.paid_at = _now()
                    db.add(HelloAssoCaseEvent(case_id=case.id, kind="paid", body="Payé sur HelloAsso"))
                continue
            overdue = (p.get("date") or "")[:10] < today_iso
            if overdue and state not in PAID | REFUNDED and not is_cancelled(r.state):
                case = HelloAssoUnpaidCase(
                    org_id=org_id, season_id=season_id, item_id=r.item_id, installment=_key(p),
                    first_name=r.first_name, last_name=r.last_name, due_date=p.get("date"),
                    amount=p.get("amount") or 0,
                )
                db.add(case)
                cases[(r.item_id, case.installment)] = case
    db.flush()


def _events(db: Session, case_ids: list[int]) -> dict[int, list[HelloAssoCaseEvent]]:
    found: dict[int, list[HelloAssoCaseEvent]] = {}
    if case_ids:
        rows = db.scalars(
            select(HelloAssoCaseEvent)
            .where(HelloAssoCaseEvent.case_id.in_(case_ids))
            .order_by(HelloAssoCaseEvent.at, HelloAssoCaseEvent.id)
        )
        for e in rows:
            found.setdefault(e.case_id, []).append(e)
    return found


def status(case: HelloAssoUnpaidCase, events: list[HelloAssoCaseEvent]) -> dict:
    """{key, label}: « Classé », « Payé · à classer », « Relancé le … » or
    « Impayé »."""
    if case.closed_at is not None:
        return {"key": "closed", "label": "Classé"}
    if case.paid_at is not None:
        return {"key": "paid", "label": f"Payé le {day(case.paid_at.isoformat())} · à classer"}
    sent = [e for e in events if (e.kind == "mail" and not e.error) or e.kind == "sms"]
    if sent:
        return {"key": "reminded", "label": f"Relancé le {day(sent[-1].at.isoformat())}"}
    return {"key": "unpaid", "label": "Impayé"}


def _row(case: HelloAssoUnpaidCase, events: list[HelloAssoCaseEvent], member_id: int | None) -> dict:
    return {
        "id": case.id,
        "member_id": member_id,
        "first_name": case.first_name,
        "last_name": case.last_name,
        "amount": case.amount,
        "due_date": case.due_date,
        "installment": case.installment,
        "status": status(case, events),
        "mails": sum(1 for e in events if e.kind == "mail" and not e.error),
        "sms": sum(1 for e in events if e.kind == "sms"),
    }


def _members(db: Session, org_id: int, season_id: int) -> dict[str, HelloAssoRegistration]:
    return {
        r.item_id: r
        for r in db.scalars(
            select(HelloAssoRegistration).where(
                HelloAssoRegistration.org_id == org_id, HelloAssoRegistration.season_id == season_id
            )
        )
    }


def cases(db: Session, org_id: int, season_id: int) -> dict:
    """The open files, unpaid first, oldest due first; and how many were
    put away."""
    rows = list(
        db.scalars(
            select(HelloAssoUnpaidCase).where(
                HelloAssoUnpaidCase.org_id == org_id, HelloAssoUnpaidCase.season_id == season_id
            )
        )
    )
    events = _events(db, [c.id for c in rows])
    members = _members(db, org_id, season_id)
    open_ = [c for c in rows if c.closed_at is None]
    open_.sort(key=lambda c: (c.paid_at is not None, c.due_date or "", c.last_name, c.first_name))
    return {
        "cases": [_row(c, events.get(c.id, []), getattr(members.get(c.item_id), "member_id", None)) for c in open_],
        "closed": [
            _row(c, events.get(c.id, []), getattr(members.get(c.item_id), "member_id", None))
            for c in sorted(rows, key=lambda c: c.closed_at or datetime.min, reverse=True)
            if c.closed_at is not None
        ],
    }


def get(db: Session, org_id: int, case_id: int) -> HelloAssoUnpaidCase | None:
    case = db.get(HelloAssoUnpaidCase, case_id)
    return case if case is not None and case.org_id == org_id else None


def registration(db: Session, case: HelloAssoUnpaidCase) -> HelloAssoRegistration | None:
    return db.scalar(
        select(HelloAssoRegistration).where(
            HelloAssoRegistration.season_id == case.season_id, HelloAssoRegistration.item_id == case.item_id
        )
    )


def detail(db: Session, case: HelloAssoUnpaidCase) -> dict:
    """The file: the row, who the mail goes to, and the log, latest first
    (the refusal by HelloAsso at the bottom)."""
    events = _events(db, [case.id]).get(case.id, [])
    r = registration(db, case)
    log = [
        {"kind": e.kind, "at": e.at, "author": e.author, "subject": e.subject, "body": e.body, "error": e.error}
        for e in reversed(events)
    ]
    log.append({
        "kind": "refused", "at": case.due_date, "author": "HelloAsso", "subject": "",
        "body": f"Paiement {case.installment} non payé" if case.installment.isdigit() else "Échéance non payée",
        "error": None,
    })
    return {
        **_row(case, events, r.member_id if r else None),
        "email": r.payer_email if r else None,
        "has_phone": bool(r and phone(r)),
        "log": log,
    }


# --- Message de relance ---


def settings(db: Session, org_id: int) -> HelloAssoReminder:
    """The school's settings, the defaults when never saved (not stored)."""
    saved = db.scalar(select(HelloAssoReminder).where(HelloAssoReminder.org_id == org_id))
    return saved or HelloAssoReminder(
        org_id=org_id, box_id=None, sign_treasurer=True, sign_president=False,
        subject=DEFAULT_SUBJECT, body=DEFAULT_BODY, sms=DEFAULT_SMS,
    )


def save(db: Session, org_id: int, *, box_id, sign_treasurer, sign_president, subject, body, sms) -> None:
    subject, body, sms = " ".join((subject or "").split()), (body or "").strip(), (sms or "").strip()
    if not subject or not body or not sms:
        raise ContactError("L’objet, le mail et le SMS sont obligatoires")
    row = db.scalar(select(HelloAssoReminder).where(HelloAssoReminder.org_id == org_id))
    if row is None:
        row = HelloAssoReminder(org_id=org_id)
        db.add(row)
    row.box_id, row.sign_treasurer, row.sign_president = box_id, sign_treasurer, sign_president
    row.subject, row.body, row.sms = subject, body, sms
    db.flush()


def bureau(db: Session, org_id: int, season_id: int) -> dict[str, list[dict]]:
    """The Bureau of the season (core groups, groups/board.py):
    {function: [{name, phone, email}]}."""
    from comptes.models import Compte as Fiche
    from groups.board import board

    out: dict[str, list[dict]] = {}
    for member_id, functions in board(db, org_id, season_id).items():
        fiche = db.get(Fiche, member_id)
        if fiche is None:
            continue
        person = {"name": f"{fiche.prenom} {fiche.nom}".strip(), "phone": fiche.telephone or None,
                  "email": next(iter(fiche.emails), None)}
        for function in functions:
            out.setdefault(function, []).append(person)
    return out


def signers(board: dict[str, list[dict]], s: HelloAssoReminder) -> list[dict]:
    """Who signs, from the Bureau of the season: [{function, name, phone,
    email}]."""
    out = []
    for function, wanted in (("treasurer", s.sign_treasurer), ("president", s.sign_president)):
        if wanted:
            out += [{"function": SIGNERS[function], **p} for p in board.get(function, [])]
    return out


def signature(people: list[dict], school: str, sms: bool = False) -> str:
    if sms:
        names = " et ".join(p["name"] for p in people)
        return f"{names}, {school}" if names else school
    lines = [
        " · ".join(x for x in (f"{p['name']}, {p['function']}", p.get("phone"), p.get("email")) if x)
        for p in people
    ]
    return "\n".join([*lines, school])


def minor(r: HelloAssoRegistration, today: date | None = None) -> bool:
    answers = {a.get("name"): a.get("answer") for a in r.answers or [] if a.get("type") != "File"}
    years = age(next((v for name, v in answers.items() if "naissance" in (name or "").lower()), None),
                today or date.today())
    return years is not None and years < ADULT_AGE


def fill(text: str, case: HelloAssoUnpaidCase, r: HelloAssoRegistration | None, season: str, sign: str,
         today: date | None = None, iban: str | None = None) -> str:
    """The words of FIELDS for this person: « Bonjour Léa, » for an adult;
    for a minor, the parent who paid on HelloAsso (« Bonjour Sophie
    Martin, ») and « Léa » for the student."""
    payer = (r.payer_name or "").strip() if r else ""
    young = r is not None and minor(r, today)
    hello = f"Bonjour {payer}," if young and payer else ("Bonjour," if young else f"Bonjour {case.first_name},")
    values = {
        "{bonjour}": hello,
        "{prénom}": case.first_name,
        "{élève}": case.first_name,
        "{montant}": euros(case.amount),
        "{date}": day(case.due_date),
        "{saison}": season,
        "{solution 1}": SOLUTION_1,
        "{solution 3}": solution_3(iban, euros(case.amount), reference(case)),
        "{signature}": sign,
    }
    for word, value in values.items():
        text = text.replace(word, value)
    # A solution left empty (no IBAN) leaves no hole.
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip()


def compose(db: Session, case: HelloAssoUnpaidCase, s: HelloAssoReminder, people: list[dict], season: str,
            school: str, iban: str | None = None, today: date | None = None) -> dict:
    """The mail and the text message for this file, ready to be read again
    and changed."""
    r = registration(db, case)
    return {
        "to": r.payer_email if r else None,
        "to_name": ((r.payer_name or "").strip() or f"{case.first_name} {case.last_name}") if r else "",
        "minor": bool(r and minor(r, today)),
        "subject": fill(s.subject, case, r, season, "", today),
        "body": fill(s.body, case, r, season, signature(people, school), today, iban),
        "sms": fill(s.sms, case, r, season, signature(people, school, sms=True), today),
    }


# --- Actions on a file ---


def mail(db: Session, send: SendMail, case: HelloAssoUnpaidCase, author: str, subject: str, text: str):
    """Sends to the payer (logged with the members table's mails) and notes
    it in the file, failed or not."""
    r = registration(db, case)
    if r is None:
        raise ContactError("Cette adhésion n’est plus sur HelloAsso")
    sent = send_mail(db, send, r, subject, text)
    db.add(HelloAssoCaseEvent(case_id=case.id, kind="mail", author=author, subject=sent.subject, body=sent.body,
                              error=sent.error))
    db.flush()
    return sent


def sms(db: Session, case: HelloAssoUnpaidCase, author: str, text: str):
    r = registration(db, case)
    if r is None:
        raise ContactError("Cette adhésion n’est plus sur HelloAsso")
    prepared = prepare_sms(db, r, text)
    db.add(HelloAssoCaseEvent(case_id=case.id, kind="sms", author=author, body=prepared.body))
    db.flush()
    return prepared


def comment(db: Session, case: HelloAssoUnpaidCase, author: str, text: str) -> None:
    text = (text or "").strip()
    if not text:
        raise ContactError("Le commentaire est vide")
    db.add(HelloAssoCaseEvent(case_id=case.id, kind="comment", author=author, body=text))
    db.flush()


def mark_paid(db: Session, case: HelloAssoUnpaidCase, author: str, how: str) -> None:
    """« Marquer comme payé » : a transfer, a cheque or cash, which HelloAsso
    never sees."""
    how = " ".join((how or "").split())
    if not how:
        raise ContactError("Dites comment il a été payé")
    if case.paid_at is None:
        case.paid_at = _now()
    db.add(HelloAssoCaseEvent(case_id=case.id, kind="paid", author=author, body=f"Payé : {how}"))
    db.flush()


def close(db: Session, case: HelloAssoUnpaidCase, author: str, closed: bool) -> None:
    """« Classer le dossier », or reopen it."""
    if (case.closed_at is not None) == closed:
        return
    case.closed_at = _now() if closed else None
    db.add(HelloAssoCaseEvent(case_id=case.id, kind="closed" if closed else "reopened", author=author))
    db.flush()


# --- Routes (Admin › À encaisser) ---


class CaseIn(BaseModel):
    subject: str = Field("", max_length=255)
    message: str = Field(min_length=1, max_length=20000)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


class ReminderIn(BaseModel):
    box_id: int | None = None
    sign_treasurer: bool = True
    sign_president: bool = False
    subject: str = Field(max_length=255)
    body: str = Field(max_length=20000)
    sms: str = Field(max_length=2000)


class RemindersReceiver:
    """Every admin, the shown season (like the rest of À encaisser)."""

    def __init__(self, app: FastAPI, helloasso, mailboxes: Mailboxes) -> None:
        """`helloasso`: the HelloAssoReceiver (its campaigns and the core's
        mail service, `send_mail`)."""
        self.helloasso = helloasso
        self.mailboxes = mailboxes
        base = "/ecoles/{ecole_id}/helloasso/relances"
        app.get(base)(self.liste)
        app.get("/ecoles/{ecole_id}/helloasso/message-de-relance")(self.reglage)
        app.put("/ecoles/{ecole_id}/helloasso/message-de-relance")(self.regler)
        app.get(base + "/{case_id}")(self.dossier)
        app.get(base + "/{case_id}/message")(self.message)
        app.post(base + "/{case_id}/mail")(self.mail)
        app.post(base + "/{case_id}/sms")(self.sms)
        app.post(base + "/{case_id}/commentaire")(self.commentaire)
        app.post(base + "/{case_id}/paye")(self.paye)
        app.post(base + "/{case_id}/classer")(self.classer)
        app.delete(base + "/{case_id}/classer")(self.rouvrir)

    @staticmethod
    def _author(appelant: Compte) -> str:
        return f"{getattr(appelant, 'prenom', '')} {getattr(appelant, 'nom', '')}".strip()

    def _season(self, db: Session, ecole_id: int) -> int | None:
        season_id = saison_demandee() or saison_courante_id(db, ecole_id)
        if season_id is None or self.helloasso.campaigns.current(db, season_id) is None:
            return None
        return season_id

    def _case(self, db: Session, ecole_id: int, case_id: int, appelant: Compte) -> HelloAssoUnpaidCase:
        rbac.require_admin(appelant, ecole_id)
        case = get(db, ecole_id, case_id)
        if case is None:
            raise HTTPException(status_code=404, detail="Dossier introuvable")
        return case

    def liste(self, ecole_id: int, db: Session = Depends(get_db), appelant: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(appelant, ecole_id)
        season_id = self._season(db, ecole_id)
        if season_id is None:
            return {"campaign": False, "cases": [], "closed": []}
        refresh(db, ecole_id, season_id)
        db.commit()
        return {"campaign": True, **cases(db, ecole_id, season_id)}

    def dossier(self, ecole_id: int, case_id: int, db: Session = Depends(get_db),
                appelant: Compte = Depends(rbac.compte_appelant)):
        return detail(db, self._case(db, ecole_id, case_id, appelant))

    def _signers(self, db: Session, ecole_id: int, season_id: int, s: HelloAssoReminder) -> list[dict]:
        return signers(bureau(db, ecole_id, season_id), s)

    def reglage(self, ecole_id: int, db: Session = Depends(get_db), appelant: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(appelant, ecole_id)
        s = settings(db, ecole_id)
        season_id = saison_demandee() or saison_courante_id(db, ecole_id)
        board = bureau(db, ecole_id, season_id) if season_id else {}
        return {
            "box_id": s.box_id, "sign_treasurer": s.sign_treasurer, "sign_president": s.sign_president,
            "subject": s.subject, "body": s.body, "sms": s.sms,
            "boxes": self.mailboxes.list(db, ecole_id),
            "board": {f: board.get(f, []) for f in SIGNERS},
            "fields": list(FIELDS),
        }

    def regler(self, ecole_id: int, data: ReminderIn, db: Session = Depends(get_db),
               appelant: Compte = Depends(rbac.compte_appelant)):
        rbac.require_admin(appelant, ecole_id)
        if data.box_id is not None and data.box_id not in {b["id"] for b in self.mailboxes.list(db, ecole_id)}:
            raise HTTPException(status_code=422, detail="Cette boîte mail n’est pas connectée")
        try:
            save(db, ecole_id, **data.model_dump())
        except ContactError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        db.commit()
        return self.reglage(ecole_id, db, appelant)

    def message(self, ecole_id: int, case_id: int, db: Session = Depends(get_db),
                appelant: Compte = Depends(rbac.compte_appelant)):
        """The mail and text message filled for this person, and where the
        mail leaves from."""
        case = self._case(db, ecole_id, case_id, appelant)
        s = settings(db, ecole_id)
        ecole = db.get(Ecole, ecole_id)
        saison = db.get(Saison, case.season_id)
        people = self._signers(db, ecole_id, case.season_id, s)
        box = next((b for b in self.mailboxes.list(db, ecole_id) if b["id"] == s.box_id), None)
        return {
            **compose(db, case, s, people, saison.nom if saison else "", ecole.nom if ecole else "",
                      iban=ecole.iban if ecole else None),
            "sender": f"{box['name'] or box['address']} ({box['address']})" if box else "Mail de l’appli",
        }

    def _send(self, db: Session, ecole_id: int) -> SendMail:
        s = settings(db, ecole_id)
        if s.box_id is not None and self.mailboxes.sender is not None and any(
            b["id"] == s.box_id for b in self.mailboxes.list(db, ecole_id)
        ):
            return self.mailboxes.sender(s.box_id)
        if self.helloasso.send_mail is None:
            raise HTTPException(status_code=503, detail="L’envoi de mails n’est pas configuré sur ce serveur")
        return self.helloasso.send_mail

    def mail(self, ecole_id: int, case_id: int, data: CaseIn, db: Session = Depends(get_db),
             appelant: Compte = Depends(rbac.compte_appelant)):
        case = self._case(db, ecole_id, case_id, appelant)
        try:
            sent = mail(db, self._send(db, ecole_id), case, self._author(appelant), data.subject, data.message)
        except ContactError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        db.commit()
        if sent.error:
            raise HTTPException(status_code=502, detail=f"Le mail n’est pas parti : {sent.error}")
        return {"to": sent.to_email}

    def sms(self, ecole_id: int, case_id: int, data: CaseIn, db: Session = Depends(get_db),
            appelant: Compte = Depends(rbac.compte_appelant)):
        case = self._case(db, ecole_id, case_id, appelant)
        try:
            prepared = sms(db, case, self._author(appelant), data.message)
        except ContactError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        db.commit()
        return {"phone": prepared.phone}

    def commentaire(self, ecole_id: int, case_id: int, data: TextIn, db: Session = Depends(get_db),
                    appelant: Compte = Depends(rbac.compte_appelant)):
        case = self._case(db, ecole_id, case_id, appelant)
        try:
            comment(db, case, self._author(appelant), data.text)
        except ContactError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        db.commit()
        return detail(db, case)

    def paye(self, ecole_id: int, case_id: int, data: TextIn, db: Session = Depends(get_db),
             appelant: Compte = Depends(rbac.compte_appelant)):
        case = self._case(db, ecole_id, case_id, appelant)
        try:
            mark_paid(db, case, self._author(appelant), data.text)
        except ContactError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        db.commit()
        return detail(db, case)

    def classer(self, ecole_id: int, case_id: int, db: Session = Depends(get_db),
                appelant: Compte = Depends(rbac.compte_appelant)):
        case = self._case(db, ecole_id, case_id, appelant)
        close(db, case, self._author(appelant), True)
        db.commit()
        return detail(db, case)

    def rouvrir(self, ecole_id: int, case_id: int, db: Session = Depends(get_db),
                appelant: Compte = Depends(rbac.compte_appelant)):
        case = self._case(db, ecole_id, case_id, appelant)
        close(db, case, self._author(appelant), False)
        db.commit()
        return detail(db, case)
