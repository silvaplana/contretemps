"""Mail d'invitation (spec/modules/essai.md §4 ter) : inviter un élève à
l'essai à s'inscrire sur HelloAsso. Copie de la relance des impayés
d'Admin › À encaisser (helloasso/reminders.py) : un modèle par école (De,
Signé par, objet, mail, SMS), rempli pour chaque élève et modifiable avant
l'envoi ; en plus, la formule et le code promo à utiliser, et un QR code.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import TrialInvitation, TrialStudent

# Mots du modèle (badges à l'écran). {formule et code} et {QR code} restent
# des repères dans le message de chaque élève : l'écran d'envoi met la
# phrase à la place du premier, l'envoi met l'image à la place du second.
FIELDS = ("{prénom nom}", "{club}", "{lien d'inscription}", "{QR code}", "{formule et code}", "{signature}")
QR_MARK = "[QR code]"
SENTENCE_MARK = "[formule et code]"

DEFAULT_SUBJECT = "Ton inscription à {club}"
DEFAULT_BODY = """Bonjour {prénom nom},

Pour t'inscrire, il faut t'inscrire par HelloAsso en passant par :
{lien d'inscription}
{QR code}

Mode d'emploi :
1. Sur la page Tarifs et inscriptions, choisis ta formule et touche son lien d'inscription : tu arrives sur HelloAsso.
2. Remplis les informations de l'adhérent (nom, prénom, date de naissance, 06, mail) et réponds aux questions du club.
3. Si on t'a donné un code promo, entre-le dans la case « Code promo » avant de payer.
4. HelloAsso propose une contribution volontaire à son fonctionnement : tu peux la mettre à 0 € avec « Modifier ».
5. Choisis de payer en une fois ou en plusieurs fois, puis paie par carte.
6. HelloAsso t'envoie un mail de confirmation : ton inscription est faite.

{formule et code}

Cordialement,
{signature}"""
DEFAULT_SMS = "Bonjour {prénom nom}, pour t'inscrire à {club}, c'est sur HelloAsso : {lien d'inscription} {formule et code} {signature}"

SIGNERS = {"treasurer": "Trésorier(ère)", "president": "Président(e)", "secretary": "Secrétaire"}
BOARD = "Le Bureau"

SendMail = Callable[[Session, int, str, str, str, str], object]


class InvitationError(ValueError):
    """Message affiché tel quel."""


@dataclass
class Plugs:
    """Ce que l'appli branche (trials/module.py) ; vide = rien de plus.
    `offers(db, org_id)` -> (formules, codes) de HelloAsso ; `board(db,
    org_id)` -> {fonction: [{name, phone}]} du Bureau de la saison ;
    `boxes(db, org_id)` -> [{id, name, address}] et `sender(box_id)` ->
    SendMail : les boîtes de la Messagerie ; `app_mail` : le mail de l'appli."""

    offers: Callable[[Session, int], tuple[list[str], list[str]]] | None = None
    board: Callable[[Session, int], dict[str, list[dict]]] | None = None
    boxes: Callable[[Session, int], list[dict]] | None = None
    sender: Callable[[int], SendMail] | None = None
    app_mail: SendMail | None = None
    app_sender: Callable[[Session, int], str] = field(default=lambda db, org_id: "")


def sentence(formula: str, code: str = "") -> str:
    """La phrase avant « Cordialement » (Seb, 4 décembre 2026 : il y a
    toujours une formule)."""
    if not formula:
        return ""
    if code:
        return f"Pour ton inscription, tu devras choisir la formule « {formula} » et entrer le code promo « {code} »."
    return f"Pour ton inscription, tu devras choisir la formule « {formula} »."


def settings(db: Session, org_id: int) -> TrialInvitation:
    row = db.scalar(select(TrialInvitation).where(TrialInvitation.org_id == org_id))
    if row is None:
        row = TrialInvitation(
            org_id=org_id, sign_president=True, link="", formulas=[], codes=[],
            subject=DEFAULT_SUBJECT, body=DEFAULT_BODY, sms=DEFAULT_SMS,
        )
        db.add(row)
        db.flush()
    return row


def save(db: Session, org_id: int, data: dict) -> TrialInvitation:
    row = settings(db, org_id)
    subject, body, sms = ((data.get(k) or "").strip() for k in ("subject", "body", "sms"))
    if not subject or not body:
        raise InvitationError("L'objet et le texte du mail sont obligatoires")
    if "\n" in subject:
        raise InvitationError("L'objet doit tenir sur une ligne")
    signer = data.get("signer")
    row.box_id = data.get("box_id")
    row.sign_treasurer, row.sign_president, row.sign_secretary = (signer == k for k in SIGNERS)
    row.link = (data.get("link") or "").strip()
    row.formulas = _clean(data.get("formulas"))
    row.codes = _clean(data.get("codes"))
    row.subject, row.body, row.sms = subject, body, sms
    db.flush()
    return row


def _clean(values) -> list[str]:
    out: list[str] = []
    for v in values or []:
        v = " ".join(str(v).split())
        if v and v not in out:
            out.append(v)
    return out


def signer(row: TrialInvitation) -> str:
    """La fonction choisie ; « board » quand aucune."""
    return next((k for k, on in (("treasurer", row.sign_treasurer), ("president", row.sign_president),
                                 ("secretary", row.sign_secretary)) if on), "board")


def signature(row: TrialInvitation, board: dict[str, list[dict]], club: str, sms: bool = False) -> str:
    """Nom, fonction, association, 06, ligne par ligne (comme la relance)."""
    key = signer(row)
    if key == "board":
        return f"{BOARD}, {club}" if sms else f"{BOARD}\n{club}"
    person = next(iter(board.get(key, [])), {})
    name, function = person.get("name") or "", SIGNERS[key]
    if sms:
        return f"{name or function}, {club}"
    return "\n".join(x for x in (name, function, club, person.get("phone")) if x)


def fill(text: str, student: TrialStudent, club: str, link: str, sign: str, sms: bool = False) -> str:
    words = {
        "{prénom nom}": f"{student.first_name} {student.last_name}".strip(),
        "{club}": club,
        "{lien d'inscription}": link or "",
        "{QR code}": "" if sms else (QR_MARK if link else ""),
        "{formule et code}": SENTENCE_MARK,
        "{signature}": sign,
    }
    for word, value in words.items():
        text = text.replace(word, value)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def offers(row: TrialInvitation, plugs: Plugs, db: Session) -> tuple[list[str], list[str]]:
    """Ce qu'on peut cocher : les formules de la campagne et les codes vus
    dans les adhésions (HelloAsso), plus ceux écrits à la main."""
    formulas, codes = [], []
    if plugs.offers is not None:
        try:
            formulas, codes = plugs.offers(db, row.org_id)
        except Exception:  # noqa: BLE001 - HelloAsso injoignable : les listes gardées
            formulas, codes = [], []
    return _clean([*formulas, *row.formulas]), _clean([*codes, *row.codes])


def html_of(text: str, qr_url: str | None) -> str:
    """Paragraphes, liens cliquables, et l'image du QR code à son repère."""
    def paragraph(block: str) -> str:
        if block.strip() == QR_MARK:
            return f'<p><img src="{html.escape(qr_url)}" width="180" height="180" alt="QR code"></p>' if qr_url else ""
        escaped = html.escape(block)
        if qr_url:
            escaped = escaped.replace(html.escape(QR_MARK),
                                      f'<br><img src="{html.escape(qr_url)}" width="180" height="180" alt="QR code"><br>')
        else:
            escaped = escaped.replace(html.escape(QR_MARK), "")
        linked = re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', escaped)
        return f"<p>{linked.replace(chr(10), '<br>')}</p>"

    return "".join(paragraph(b) for b in re.split(r"\n\s*\n", text) if b.strip())


def plain(text: str) -> str:
    """Le texte du mail sans les repères."""
    text = "\n".join(line for line in text.split("\n") if line.strip() not in (QR_MARK, SENTENCE_MARK))
    return re.sub(r"\n{3,}", "\n\n", text.replace(QR_MARK, "").replace(SENTENCE_MARK, "")).strip()
