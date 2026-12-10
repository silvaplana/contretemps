"""Unpaid instalments and their reminders (spec/modules/helloasso.md §7.4 bis,
Seb, 1 December 2026): in Admin › À encaisser, one file per unpaid
instalment, with its status, a mail or a text message filled from the
school's « Message de relance », comments, and a log; « Classer le dossier »
puts it away. Everything is filed by season and by the instalment of a
membership (`item_id`, HelloAsso number)."""

from __future__ import annotations

import re
import secrets
from html import escape
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone

from comptes import Compte, rbac
from ecoles.models import Ecole
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from saisons import Saison, saison_courante_id
from saisons.portee import saison_demandee
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import get_db

from . import api
from .checks import ADULT_AGE, age
from .contact import ContactError, SendMail, html_of, phone, prepare_sms, send_mail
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
FIELDS = ("{bonjour}", "{prénom}", "{élève}", "{montant}", "{date}", "{saison}", "{solution 1}", "{solution 2}",
          "{solution 3}", "{réponses}", "{signature}")

# The one-click replies (Seb, 1 December 2026): they mark nothing paid or
# stopped, they only tell the club. {key: (button, status)}.
REPLIES = {
    "1": ("J’ai régularisé sur HelloAsso par la solution 1", "régularisé par la solution 1"),
    "2": ("J’ai régularisé sur HelloAsso par la solution 2", "régularisé par la solution 2"),
    "bureau": ("Je souhaite en parler à un membre du bureau", "veut en parler au bureau"),
    "stop": ("J’arrête le club", "arrête le club"),
}

# Seb's trial of a payment link (« Essayer un lien de paiement »): 1 €.
TRIAL_AMOUNT = 100


def solution_2(amount: str, url: str | None) -> str:
    """A payment link of the app, by card in one go (HelloAsso Checkout)."""
    if not url:
        return ""
    return (
        f"Solution 2 : payez {amount} par carte, en une fois, avec ce lien : {url}\n"
        "HelloAsso vous proposera une contribution volontaire à son fonctionnement : vous pouvez la mettre à 0 €. "
        "N’utilisez pas ce lien si vous avez déjà fait la solution 1."
    )


def offered(pay: bool) -> dict:
    """The replies offered: solution 2 only when the school can make a
    payment link."""
    return {key: value for key, value in REPLIES.items() if pay or key != "2"}


def replies_text(url: str | None, sms: bool = False, pay: bool = False) -> str:
    """The one-click replies: one line per button in the mail, one link to
    the page of the buttons in the text message."""
    if not url:
        return ""
    if sms:
        return f"Pour payer ou nous répondre : {url}" if pay else f"Pour nous répondre : {url}"
    lines = [f"- {button} : {url}?c={key}" for key, (button, _) in offered(pay).items()]
    return "\n".join(["Répondez-nous en un clic :", *lines])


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

{solution 2}

{solution 3}

{réponses}

Si vous avez décidé d'arrêter, merci de nous le confirmer en répondant à ce mail, afin que nous puissions clôturer votre dossier et libérer votre place.

Si le paiement est parti ces derniers jours, ne tenez pas compte de ce message. En cas de difficulté, contactez-nous rapidement pour que nous en discutions.

Merci de votre compréhension et de votre réactivité.

Cordialement,

{signature}"""
DEFAULT_SMS = (
    "{bonjour} le paiement de {montant} prévu le {date} pour {élève} a été refusé. Merci de le régulariser "
"dans votre espace HelloAsso (Mes paiements › Régulariser mon paiement). {réponses} {signature}"
)

# Bureau functions that can sign, as groups/board.py names them.
SIGNERS = {"treasurer": "Trésorier·e", "president": "Président·e", "secretary": "Secrétaire"}
# The functions as Seb writes them in the letter.
LETTER_FUNCTIONS = {"Trésorier·e": "Trésorier(ère)", "Président·e": "Président(e)"}
# The signer when no function is chosen.
BOARD = "Le Bureau"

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
    [{id, name, address}], `sender(box_id)` -> a SendMail through that box,
    `replies(db, org_id, box_id, addresses)` -> the mails received in that
    box from these addresses [{from, subject, date, snippet}].
    Empty: only the app's mail."""

    boxes: Callable[[Session, int], list[dict]] | None = None
    sender: Callable[[int], SendMail] | None = None
    replies: Callable[[Session, int, int, list[str]], list[dict]] | None = None

    def list(self, db: Session, org_id: int) -> list[dict]:
        return self.boxes(db, org_id) if self.boxes else []


# --- Files ---


def transfers(ledger: dict | None) -> dict[int, tuple[str, float]]:
    """The transfers of solution 3 seen in the accounts, by their label
    (« COTISATION MARTIN R12 », reference()): {file id: (day, euros)}."""
    import unicodedata

    found: dict[int, tuple[str, float]] = {}
    for row in (ledger or {}).get("rows", []):
        amount = row.get("amount") or 0
        if amount <= 0:
            continue
        label = unicodedata.normalize("NFKD", str(row.get("label") or "")).encode("ascii", "ignore").decode().upper()
        match = re.search(r"COTISATION\b.*?\bR\s?(\d+)\b", label)
        if match:
            case_id = int(match[1])
            day_, total = found.get(case_id, (row.get("date") or "", 0.0))
            found[case_id] = (min(day_, row.get("date") or day_), total + amount)
    return found


def refresh(db: Session, org_id: int, season_id: int, today: date | None = None, ledger: dict | None = None) -> None:
    """Opens a file for each instalment whose day has passed without payment
    (refused, or never tried) of a membership not cancelled, and notes the
    open files paid since: on HelloAsso, or by a transfer with the label of
    the file in the Financier's accounts (`ledger`). No commit."""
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
    seen = transfers(ledger)
    for case in cases.values():
        found = seen.get(case.id)
        if found and case.paid_at is None and found[1] * 100 >= case.amount:
            case.paid_at = _now()
            db.add(HelloAssoCaseEvent(case_id=case.id, kind="paid",
                                      body=f"Payé par virement, vu dans les comptes le {day(found[0])}"))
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
    """{key, label}: « Classé », « Payé · à classer », « A répondu : … »,
    « Relancé le … » or « Impayé »."""
    if case.closed_at is not None:
        return {"key": "closed", "label": "Classé"}
    if case.paid_at is not None:
        return {"key": "paid", "label": f"Payé le {day(case.paid_at.isoformat())} · à classer"}
    answers = [e for e in events if e.kind in ("reply", "received")]
    if answers:
        last = answers[-1]
        said = REPLIES[last.subject][1] if last.kind == "reply" and last.subject in REPLIES else "par mail"
        return {"key": "replied", "label": f"A répondu : {said}"}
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
    def row(c):
        r = members.get(c.item_id)
        return {**_row(c, events.get(c.id, []), getattr(r, "member_id", None)), "has_phone": bool(r and phone(r))}

    return {
        "cases": [row(c) for c in open_],
        "closed": [
            row(c)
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


THANKS = "Merci de votre compréhension et de votre réactivité."


def closing(body: str) -> str:
    """The end of Seb's model (2 December 2026), given to a message saved
    before it: the thanks, « Cordialement, », then {signature}. A message
    that already says « Cordialement » is left as it is."""
    if "cordialement" in body.lower():
        return body
    text = body.rstrip()
    if "réactivité" not in text:
        if "Merci de votre compréhension." in text:
            text = text.replace("Merci de votre compréhension.", THANKS, 1)
        else:
            text = text.removesuffix("{signature}").rstrip() + "\n\n" + THANKS
    if "{signature}" in text:
        return text.replace("{signature}", "Cordialement,\n\n{signature}", 1)
    return text + "\n\nCordialement,\n\n{signature}"


def settings(db: Session, org_id: int) -> HelloAssoReminder:
    """The school's settings, the defaults when never saved (not stored).
    A message saved before Seb's model of 2 December gets its end
    (closing()), kept at the next save."""
    saved = db.scalar(select(HelloAssoReminder).where(HelloAssoReminder.org_id == org_id))
    if saved is not None:
        saved.body = closing(saved.body)
    return saved or HelloAssoReminder(
        org_id=org_id, box_id=None, sign_treasurer=True, sign_president=False, sign_secretary=False,
        subject=DEFAULT_SUBJECT, body=DEFAULT_BODY, sms=DEFAULT_SMS,
    )


def save(db: Session, org_id: int, *, box_id, sign_treasurer, sign_president, sign_secretary=False, subject, body,
         sms) -> None:
    subject, body, sms = " ".join((subject or "").split()), (body or "").strip(), (sms or "").strip()
    if not subject or not body or not sms:
        raise ContactError("L’objet, le mail et le SMS sont obligatoires")
    row = db.scalar(select(HelloAssoReminder).where(HelloAssoReminder.org_id == org_id))
    if row is None:
        row = HelloAssoReminder(org_id=org_id)
        db.add(row)
    row.box_id, row.sign_treasurer, row.sign_president = box_id, sign_treasurer, sign_president
    row.sign_secretary = sign_secretary
    row.subject, row.body, row.sms = subject, body, sms
    db.flush()


def national(number: str | None) -> str | None:
    """+33686138454 -> 06 86 13 84 54, as a mobile is written in a letter."""
    if number and number.startswith("+33") and len(number) == 12:
        digits = "0" + number[3:]
        return " ".join(digits[i : i + 2] for i in range(0, 10, 2))
    return number


def bureau(db: Session, org_id: int, season_id: int) -> dict[str, list[dict]]:
    """The Bureau of the season (core groups, groups/board.py):
    {function: [{name, phone, email}]}."""
    from comptes.models import Compte as Fiche
    from groups.board import board

    from .contact import phone
    from .members import _by_member, _main

    # A member of the Bureau who is also a student: his mobile is in his
    # HelloAsso registration, not on his card (Seb, 2 December 2026).
    registrations = _by_member(db, org_id, season_id)
    out: dict[str, list[dict]] = {}
    for member_id, functions in board(db, org_id, season_id).items():
        fiche = db.get(Fiche, member_id)
        if fiche is None:
            continue
        mobile = fiche.telephone or (member_id in registrations and national(phone(_main(registrations[member_id]))))
        person = {"name": f"{fiche.prenom} {fiche.nom}".strip(), "phone": mobile or None,
                  "email": next(iter(fiche.emails), None)}
        for function in functions:
            out.setdefault(function, []).append(person)
    return out


def signers(board: dict[str, list[dict]], s: HelloAssoReminder) -> list[dict]:
    """Who signs (Seb, 2 December 2026: « juste celui qu'on choisit »): the
    one function chosen in the settings, the first of its people in the
    Bureau of the season; none chosen is « Le Bureau ». [{function, name,
    phone}]."""
    function = next((f for f, wanted in (("treasurer", s.sign_treasurer), ("president", s.sign_president),
                                         ("secretary", s.sign_secretary)) if wanted), None)
    if function is None:
        return [{"function": BOARD, "name": "", "phone": None}]
    person = next(iter(board.get(function, [])), {"name": "", "phone": None})
    return [{"function": SIGNERS[function], **person}]


def signature(people: list[dict], school: str, sms: bool = False) -> str:
    if sms:
        names = " et ".join(p["name"] or LETTER_FUNCTIONS.get(p["function"], p["function"]) for p in people)
        return f"{names}, {school}" if names else school
    # Seb's model (2 December 2026), line by line: name, function,
    # association, mobile.
    if not people:
        return school
    return "\n\n".join(
        "\n".join(x for x in (p["name"], LETTER_FUNCTIONS.get(p["function"], p["function"]), school, p.get("phone"))
                  if x)
        for p in people
    )


def minor(r: HelloAssoRegistration, today: date | None = None) -> bool:
    answers = {a.get("name"): a.get("answer") for a in r.answers or [] if a.get("type") != "File"}
    years = age(next((v for name, v in answers.items() if "naissance" in (name or "").lower()), None),
                today or date.today())
    return years is not None and years < ADULT_AGE


_GUARDIAN = re.compile(r"responsable|repr[ée]sentant|parent|tuteur|tutrice|p[èe]re|m[èe]re", re.I)


def _plain(text: str) -> str:
    import unicodedata

    return " ".join(unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower().split())


def guardian(r: HelloAssoRegistration, case: HelloAssoUnpaidCase) -> str | None:
    """The name of a minor's legal guardian: the payer on HelloAsso when it
    is not the student himself (on HelloAsso, a parent may fill in the
    payer with the child's name), else the form's « responsable légal »
    questions (first name, name, or the whole name)."""
    payer = (r.payer_name or "").strip()
    student = _plain(f"{case.first_name} {case.last_name}")
    if payer and _plain(payer) not in (student, _plain(f"{case.last_name} {case.first_name}")):
        return payer
    first = last = whole = None
    for a in r.answers or []:
        name, answer = a.get("name") or "", str(a.get("answer") or "").strip()
        if a.get("type") == "File" or not answer or not _GUARDIAN.search(name):
            continue
        if "@" in answer or sum(c.isdigit() for c in answer) >= 4 or _plain(answer) == student:
            continue
        if re.search(r"pr[ée]nom", name, re.I):
            first = first or answer
        elif re.search(r"\bnom\b", name, re.I):
            last = last or answer
        else:
            whole = whole or answer
    return " ".join(x for x in (first, last) if x) or whole


def fill(text: str, case: HelloAssoUnpaidCase, r: HelloAssoRegistration | None, season: str, sign: str,
         today: date | None = None, iban: str | None = None, page: str | None = None, pay: bool = False,
         sms: bool = False) -> str:
    """The words of FIELDS for this person: « Bonjour Léa, » for an adult;
    for a minor, the legal guardian (guardian(): « Bonjour Sophie Martin, »,
    or « Bonjour responsable légal de Léa, ») and « Léa » for the student."""
    if r is not None and minor(r, today):
        parent = guardian(r, case)
        hello = f"Bonjour {parent}," if parent else f"Bonjour responsable légal de {case.first_name},"
    else:
        hello = f"Bonjour {case.first_name},"
    values = {
        "{bonjour}": hello,
        "{prénom}": case.first_name,
        "{élève}": case.first_name,
        "{montant}": euros(case.amount),
        "{date}": day(case.due_date),
        "{saison}": season,
        "{solution 1}": SOLUTION_1,
        "{solution 2}": solution_2(euros(case.amount), f"{page}/payer" if page and pay else None),
        "{solution 3}": solution_3(iban, euros(case.amount), reference(case)),
        "{réponses}": replies_text(page, sms, pay),
        "{signature}": sign,
    }
    for word, value in values.items():
        text = text.replace(word, value)
    # A solution left empty (no IBAN) leaves no hole.
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return re.sub(r"  +", " ", text).strip()


def page(case: HelloAssoUnpaidCase, app_url: str | None) -> str | None:
    """The file's public page (replies, payment by card), its secret made
    the first time."""
    if not app_url:
        return None
    if case.token is None:
        case.token = secrets.token_urlsafe(16)
    return f"{app_url}/api/helloasso/r/{case.token}"


def compose(db: Session, case: HelloAssoUnpaidCase, s: HelloAssoReminder, people: list[dict], season: str,
            school: str, iban: str | None = None, today: date | None = None, app_url: str | None = None,
            pay: bool = False) -> dict:
    """The mail and the text message for this file, ready to be read again
    and changed. `app_url`: the school's address, for the links of the
    file's page (one-click replies); `pay`: the school's HelloAsso keys can
    make a payment link (solution 2)."""
    r = registration(db, case)
    url = page(case, app_url)
    return {
        "to": r.payer_email if r else None,
        "to_name": ((r.payer_name or "").strip() or f"{case.first_name} {case.last_name}") if r else "",
        "minor": bool(r and minor(r, today)),
        "subject": fill(s.subject, case, r, season, "", today),
        "body": fill(s.body, case, r, season, signature(people, school), today, iban, url, pay),
        "sms": fill(s.sms, case, r, season, signature(people, school, sms=True), today, page=url, pay=pay, sms=True),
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


def reply(db: Session, case: HelloAssoUnpaidCase, key: str) -> bool:
    """A one-click reply of the member: noted in the file (twice the same
    in a row, once ; False then), it marks nothing paid or stopped."""
    if key not in REPLIES:
        raise ContactError("Réponse inconnue")
    last = db.scalar(
        select(HelloAssoCaseEvent)
        .where(HelloAssoCaseEvent.case_id == case.id, HelloAssoCaseEvent.kind == "reply")
        .order_by(HelloAssoCaseEvent.id.desc())
    )
    if last is not None and last.subject == key:
        return False
    r = registration(db, case)
    db.add(HelloAssoCaseEvent(case_id=case.id, kind="reply", subject=key, body=REPLIES[key][0],
                              author=(r.payer_name or "").strip() if r else ""))
    db.flush()
    return True


def received(db: Session, rows: list[HelloAssoUnpaidCase], found: list[dict]) -> None:
    """Notes in each open file the mails received from its payer after the
    first reminder mail (`found`: Mailboxes.replies), each once."""
    for case in rows:
        r = registration(db, case)
        address = (r.payer_email or "").strip().lower() if r else ""
        events = _events(db, [case.id]).get(case.id, [])
        mails = [e.at for e in events if e.kind == "mail" and not e.error]
        if not address or not mails:
            continue
        known = {(e.subject, e.at) for e in events if e.kind == "received"}
        for m in found:
            if (m.get("from") or "").lower() != address:
                continue
            try:
                at = datetime.fromisoformat(m["date"]).astimezone(timezone.utc).replace(tzinfo=None)
            except (KeyError, TypeError, ValueError):
                continue
            subject = (m.get("subject") or "")[:255]
            if at > mails[0] and (subject, at) not in known:
                db.add(HelloAssoCaseEvent(case_id=case.id, kind="received", author=m["from"], subject=subject,
                                          body=m.get("snippet") or "", at=at))
                known.add((subject, at))
    db.flush()


def school_keys(db: Session, org_id: int) -> tuple[str, str, str] | None:
    """(client_id, secret, slug) of the school's HelloAsso connection, any
    season choice; None when not connected."""
    from .campaign import Campaigns
    from .connection import Connection

    connection = Connection.row(db, org_id)
    if connection is None or not connection.active:
        return None
    try:
        return Campaigns._keys(connection)
    except api.HelloAssoError:
        return None


def pay_by_card(db: Session, case: HelloAssoUnpaidCase, intent: dict) -> bool:
    """Notes the file paid when this HelloAsso checkout is its own and paid
    (solution 2). No commit."""
    if str((intent.get("metadata") or {}).get("unpaid_case")) != str(case.id) or api.checkout_paid(intent) is None:
        return False
    if case.paid_at is None:
        case.paid_at = _now()
        db.add(HelloAssoCaseEvent(case_id=case.id, kind="paid", body="Payé par carte avec le lien de paiement"))
        db.flush()
    return True


def check_checkouts(db: Session, org_id: int, rows: list[HelloAssoUnpaidCase]) -> None:
    """The payment links opened and not yet seen paid (a payer who closed
    the page before coming back)."""
    waiting = [c for c in rows if c.checkout_id and c.paid_at is None and c.closed_at is None]
    keys = school_keys(db, org_id) if waiting else None
    for case in waiting if keys else []:
        try:
            pay_by_card(db, case, api.get_checkout(*keys, case.checkout_id))
        except api.HelloAssoError as erreur:
            print(f"HelloAsso, dossier d'impayé {case.id} : lien de paiement illisible ({erreur})")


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
    sign_secretary: bool = False
    subject: str = Field(max_length=255)
    body: str = Field(max_length=20000)
    sms: str = Field(max_length=2000)


class RemindersReceiver:
    """Every admin, the shown season (like the rest of À encaisser)."""

    def __init__(self, app: FastAPI, helloasso, mailboxes: Mailboxes, sources=None) -> None:
        """`helloasso`: the HelloAssoReceiver (its campaigns and the core's
        mail service, `send_mail`); `sources`: the statistics' Sources (the
        Financier's accounts, for the transfers of solution 3)."""
        self.helloasso = helloasso
        # Alertes « Suivi d'impayé » (spec/modules/alertes.md §3) : alert(db,
        # org_id, thème, titre, détail), branchée par module.py.
        self.alert = None
        self.mailboxes = mailboxes
        self.sources = sources
        # Last reading of the replies in the box, by school (every 5 min).
        self._read_at: dict[int, float] = {}
        base = "/ecoles/{ecole_id}/helloasso/relances"
        app.get(base)(self.liste)
        app.get("/ecoles/{ecole_id}/helloasso/message-de-relance")(self.reglage)
        app.put("/ecoles/{ecole_id}/helloasso/message-de-relance")(self.regler)
        app.get(base + "/{case_id}")(self.dossier)
        app.get(base + "/{case_id}/message")(self.message)
        app.post(base + "/{case_id}/mail")(self.mail)
        app.post(base + "/{case_id}/sms")(self.sms)
        app.post(base + "/{case_id}/essai-mail")(self.essai_mail)
        app.post(base + "/{case_id}/commentaire")(self.commentaire)
        app.post(base + "/{case_id}/paye")(self.paye)
        app.post(base + "/{case_id}/classer")(self.classer)
        app.delete(base + "/{case_id}/classer")(self.rouvrir)
        app.post("/ecoles/{ecole_id}/helloasso/essai-paiement")(self.essai)
        # Public pages, opened from the mail or the text message (no login).
        app.get("/helloasso/r/{token}", response_class=HTMLResponse)(self.public_page)
        app.post("/helloasso/r/{token}/reponse", response_class=HTMLResponse)(self.public_reply)
        app.get("/helloasso/r/{token}/payer")(self.public_pay)
        app.get("/helloasso/r/{token}/retour", response_class=HTMLResponse)(self.public_paid)
        app.get("/helloasso/essai/{ecole_id}/retour", response_class=HTMLResponse)(self.essai_retour)
        app.post("/helloasso/essai/{ecole_id}/rembourser", response_class=HTMLResponse)(self.essai_rembourser)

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
        refresh(db, ecole_id, season_id, ledger=self._ledger(db, ecole_id))
        rows = list(db.scalars(select(HelloAssoUnpaidCase).where(
            HelloAssoUnpaidCase.org_id == ecole_id, HelloAssoUnpaidCase.season_id == season_id
        )))
        check_checkouts(db, ecole_id, rows)
        self._replies(db, ecole_id, rows)
        db.commit()
        return {"campaign": True, **cases(db, ecole_id, season_id)}

    def _iban(self, db: Session, ecole: Ecole | None) -> str | None:
        """The IBAN of solution 3: Admin › École's, else the current
        account's in the Financier (bank connection)."""
        if ecole is None or ecole.iban:
            return ecole.iban if ecole else None
        accounts = (self._ledger(db, ecole.id) or {}).get("accounts", [])
        found = [a.get("iban") for a in accounts if a.get("iban") and a.get("kind") != "savings"]
        return "".join(found[0].split()).upper() if found else None

    def _ledger(self, db: Session, ecole_id: int) -> dict | None:
        reader = getattr(self.sources, "ledger", None)
        try:
            return reader(db, ecole_id) if reader else None
        except Exception as erreur:  # noqa: BLE001 (the list never depends on it)
            print(f"HelloAsso, impayés de l'école {ecole_id} : comptes illisibles ({erreur})")
            return None

    def _replies(self, db: Session, ecole_id: int, rows: list[HelloAssoUnpaidCase]) -> None:
        """The replies arrived in the chosen box, read at most every 5 min."""
        import time

        s = settings(db, ecole_id)
        open_ = [c for c in rows if c.closed_at is None and c.paid_at is None]
        if s.box_id is None or self.mailboxes.replies is None or not open_:
            return
        if time.monotonic() - self._read_at.get(ecole_id, -1e9) < 300:
            return
        self._read_at[ecole_id] = time.monotonic()
        addresses = sorted({(r.payer_email or "").strip().lower() for c in open_
                            if (r := registration(db, c)) is not None and r.payer_email})
        try:
            found = self.mailboxes.replies(db, ecole_id, s.box_id, addresses)
        except Exception as erreur:  # noqa: BLE001 (the list never depends on it)
            print(f"HelloAsso, impayés de l'école {ecole_id} : boîte illisible ({erreur})")
            return
        received(db, open_, found)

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
            "sign_secretary": s.sign_secretary,
            "subject": s.subject, "body": s.body, "sms": s.sms,
            "boxes": self.mailboxes.list(db, ecole_id),
            "app_sender": app_sender(db.get(Ecole, ecole_id)),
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
        message = compose(db, case, s, people, saison.nom if saison else "", ecole.nom if ecole else "",
                          iban=self._iban(db, ecole), app_url=app_url(ecole),
                          pay=school_keys(db, ecole_id) is not None)
        db.commit()  # the secret of the links
        return {
            **message,
            "sender": f"{box['name'] or box['address']} ({box['address']})" if box
            else " ".join(x for x in ("Mail de l’appli", f"({app_sender(ecole)})" if app_sender(ecole) else "") if x),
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

    def essai_mail(self, ecole_id: int, case_id: int, data: CaseIn, db: Session = Depends(get_db),
                   appelant: Compte = Depends(rbac.compte_appelant)):
        """« M'envoyer un essai » : the same mail, to the person connected,
        from the same box; nothing goes in the file."""
        self._case(db, ecole_id, case_id, appelant)
        to = next(iter(getattr(appelant, "emails", None) or []), None)
        if not to:
            raise HTTPException(status_code=422, detail="Votre fiche n’a pas d’adresse mail")
        try:
            self._send(db, ecole_id)(db, ecole_id, to, f"[Essai] {data.subject}".strip(), data.message,
                                     html_of(data.message))
        except Exception as erreur:  # noqa: BLE001 - shown as is
            raise HTTPException(status_code=502, detail=f"Le mail n’est pas parti : {erreur}") from None
        return {"to": to}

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

    # --- Seb's trial of a payment link (Message de relance) ---

    def essai(self, ecole_id: int, db: Session = Depends(get_db), appelant: Compte = Depends(rbac.compte_appelant)):
        """A real payment of 1 € to the school, by card, to see the link
        work; the page HelloAsso comes back to offers to refund it."""
        rbac.require_admin(appelant, ecole_id)
        keys = school_keys(db, ecole_id)
        if keys is None:
            raise HTTPException(status_code=409, detail="HelloAsso n’est pas connecté (Admin › École › Connexions)")
        base = app_url(db.get(Ecole, ecole_id))
        try:
            intent = api.create_checkout(
                *keys, TRIAL_AMOUNT, "Essai du lien de paiement", back_url=base, error_url=base,
                return_url=f"{base}/api/helloasso/essai/{ecole_id}/retour", metadata={"trial": ecole_id},
            )
        except api.HelloAssoError as erreur:
            raise HTTPException(status_code=502, detail=str(erreur)) from None
        return {"url": intent["redirectUrl"]}

    def _trial(self, db: Session, ecole_id: int, checkout_id: int) -> tuple[tuple, int | None]:
        keys = school_keys(db, ecole_id)
        if keys is None:
            raise api.HelloAssoError("HelloAsso n’est plus connecté")
        intent = api.get_checkout(*keys, checkout_id)
        if str((intent.get("metadata") or {}).get("trial")) != str(ecole_id):
            raise api.HelloAssoError("Ce paiement n’est pas un essai")
        return keys, api.checkout_paid(intent)

    def essai_retour(self, ecole_id: int, checkoutIntentId: int = 0, db: Session = Depends(get_db)):  # noqa: N803
        base = app_url(db.get(Ecole, ecole_id))
        try:
            _keys, payment = self._trial(db, ecole_id, checkoutIntentId)
        except api.HelloAssoError as erreur:
            return _html("Essai du lien de paiement", f"<p>{escape(str(erreur))}</p>", base)
        if payment is None:
            return _html("Essai du lien de paiement", "<p>Le paiement n’est pas passé.</p>", base)
        return _html("L’essai a marché", (
            f"<p>{euros(TRIAL_AMOUNT)} payé par carte : il arrive dans l’espace HelloAsso de l’association.</p>"
            f"<form method='post' action='rembourser?checkoutIntentId={checkoutIntentId}'>"
            "<button class='main'>Rembourser l’essai</button></form>"
        ), base)

    def essai_rembourser(self, ecole_id: int, checkoutIntentId: int = 0, db: Session = Depends(get_db)):  # noqa: N803
        base = app_url(db.get(Ecole, ecole_id))
        try:
            keys, payment = self._trial(db, ecole_id, checkoutIntentId)
            if payment is None:
                raise api.HelloAssoError("Le paiement n’est pas passé : rien à rembourser.")
            api.refund(*keys[:2], payment)
        except api.HelloAssoError as erreur:
            return _html("Remboursement", (
                f"<p>{escape(str(erreur))}</p><p>Vous pouvez aussi le rembourser dans l’espace HelloAsso de "
                "l’association.</p>"
            ), base)
        return _html("Essai remboursé", f"<p>HelloAsso rembourse {euros(TRIAL_AMOUNT)} sur la carte.</p>", base)

    # --- The file's public page (mail, text message) ---

    def _by_token(self, db: Session, token: str) -> HelloAssoUnpaidCase:
        case = db.scalar(select(HelloAssoUnpaidCase).where(HelloAssoUnpaidCase.token == token)) if token else None
        if case is None:
            raise HTTPException(status_code=404, detail="Lien inconnu")
        return case

    def public_page(self, token: str, c: str = "", db: Session = Depends(get_db)):
        case = self._by_token(db, token)
        ecole = db.get(Ecole, case.org_id)
        title = ecole.nom if ecole else "Cotisation"
        head = f"<p>{escape(case.first_name)} {escape(case.last_name)} · paiement de {euros(case.amount)} du {day(case.due_date)}</p>"
        if case.paid_at is not None:
            return _html(title, head + "<p><b>Ce paiement est réglé. Merci !</b></p>")
        if c in REPLIES:
            # From a button of the mail: sent at once by the page (a mail
            # reader that opens the links in advance does not answer).
            return _html(title, head + (
                f"<form id='f' method='post' action='{token}/reponse?c={c}'><p>Votre réponse :</p>"
                f"<button class='main'>{escape(REPLIES[c][0])}</button></form>"
                "<script>document.getElementById('f').submit()</script>"
            ))
        body = head
        pay = school_keys(db, case.org_id) is not None
        if pay:
            body += (
                f"<a class='main' href='{token}/payer'>Payer {euros(case.amount)} par carte</a>"
                "<p class='small'>HelloAsso vous proposera une contribution volontaire à son fonctionnement : "
                "vous pouvez la mettre à 0 €. N’utilisez pas ce lien si vous avez déjà régularisé dans votre "
                "espace HelloAsso.</p>"
            )
        body += "<p>Ou répondez-nous :</p>" + "".join(
            f"<form method='post' action='{token}/reponse?c={key}'><button>{escape(button)}</button></form>"
            for key, (button, _) in offered(pay).items()
        )
        return _html(title, body)

    def public_reply(self, token: str, c: str = "", db: Session = Depends(get_db)):
        case = self._by_token(db, token)
        try:
            noted = reply(db, case, c)
        except ContactError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        db.commit()
        if noted:
            self._follow_up(db, case, f"a répondu : « {REPLIES[c][0]} »")
        ecole = db.get(Ecole, case.org_id)
        return _html(ecole.nom if ecole else "Merci", (
            f"<p>Merci, votre réponse est transmise au club :</p><p><b>{escape(REPLIES[c][0])}</b></p>"
        ))

    def _follow_up(self, db: Session, case: HelloAssoUnpaidCase, text: str) -> None:
        from .alert_events import FOLLOW_UP, send

        name = " ".join(f"{case.first_name} {case.last_name}".split())
        send(self.alert, db, case.org_id, [(FOLLOW_UP, f"Suivi d’impayé : {name}", text)])

    def public_pay(self, token: str, db: Session = Depends(get_db)):
        """A fresh HelloAsso checkout for the amount of the instalment, then
        HelloAsso's page (a link of HelloAsso lasts only a little while)."""
        case = self._by_token(db, token)
        page_url = f"{app_url(db.get(Ecole, case.org_id))}/api/helloasso/r/{token}"
        keys = school_keys(db, case.org_id)
        if case.paid_at is not None or keys is None:
            return RedirectResponse(page_url, status_code=303)
        saison = db.get(Saison, case.season_id)
        name = f"Cotisation {saison.nom if saison else ''} de {case.first_name} {case.last_name}"
        try:
            intent = api.create_checkout(
                *keys, case.amount, " ".join(name.split()), back_url=page_url, error_url=page_url,
                return_url=f"{page_url}/retour", metadata={"unpaid_case": case.id},
            )
        except api.HelloAssoError as erreur:
            raise HTTPException(status_code=502, detail=str(erreur)) from None
        case.checkout_id = intent["id"]
        db.commit()
        return RedirectResponse(intent["redirectUrl"], status_code=303)

    def public_paid(self, token: str, checkoutIntentId: int = 0, db: Session = Depends(get_db)):  # noqa: N803
        """HelloAsso comes back here: the payment is checked with HelloAsso,
        never trusted from the address."""
        case = self._by_token(db, token)
        ecole = db.get(Ecole, case.org_id)
        title = ecole.nom if ecole else "Cotisation"
        keys = school_keys(db, case.org_id)
        paid, before = False, case.paid_at
        if keys is not None and checkoutIntentId:
            try:
                paid = pay_by_card(db, case, api.get_checkout(*keys, checkoutIntentId))
            except api.HelloAssoError:
                paid = False
        db.commit()
        if paid and before is None:
            self._follow_up(db, case, f"a payé par carte avec le lien de paiement ({euros(case.amount)})")
        if paid:
            return _html(title, f"<p><b>Merci, votre paiement de {euros(case.amount)} est bien reçu.</b></p>")
        return _html(title, "<p>Le paiement n’est pas encore confirmé par HelloAsso.</p>"
                            f"<a class='main' href='../{token}'>Revenir</a>")


def app_sender(ecole: Ecole | None) -> str:
    """Where the app's mail leaves from (its brand's address, ecoles/
    mail_ecole.py) and where replies go (the school's contact email)."""
    from personnalisation import brands

    if ecole is None:
        return ""
    from inscriptions.email_envoi import EmailEnvoi

    sender = brands.of_nature(ecole.nature).sender_email or EmailEnvoi().expediteur or ""
    contact = (ecole.email_contact or "").strip()
    return ", ".join(x for x in (sender, f"réponses à {contact}" if contact else "") if x)


def app_url(ecole: Ecole | None) -> str:
    """The school's address (Admin › École › Personnalisation)."""
    from auth.mails import MailsAcces

    return MailsAcces().appli(ecole.sous_domaine if ecole else None, ecole.nature if ecole else None)


STYLE = (
    "body{font-family:system-ui,sans-serif;font-size:18px;max-width:520px;margin:0 auto;padding:16px;color:#111}"
    "h1{font-size:24px}button,.main{display:block;width:100%;box-sizing:border-box;min-height:52px;margin:10px 0;"
    "padding:12px;border:1px solid #111;border-radius:10px;background:#fff;font-size:18px;text-align:center;"
    "color:#111;text-decoration:none}.main{background:#111;color:#fff;font-weight:700}.small{font-size:17px;"
    "color:#555}"
)


def _html(title: str, body: str, back: str | None = None) -> HTMLResponse:
    link = f"<p><a href='{escape(back)}'>Revenir à l’appli</a></p>" if back else ""
    return HTMLResponse(
        "<!doctype html><html lang='fr'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<meta name='robots' content='noindex'><title>{escape(title)}</title><style>{STYLE}</style></head>"
        f"<body><h1>{escape(title)}</h1>{body}{link}</body></html>"
    )
