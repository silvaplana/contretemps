"""What the HelloAsso statistics read from the other modules of Contretemps
(spec/modules/helloasso.md §7.8): the school's accounts in the Financier
and the licences on the FFST site. Neither module imports the other."""

from __future__ import annotations

from registry.activation import disabled
from sqlalchemy.orm import Session

from ffst.club import Club
from ffst.site import LICENSEES
from finances.ports import Member

# Taken from Sambo Admin (helloasso/summary.py): one licence per member, plus
# the coach's, at the price of a licence (euros).
FFST_LICENCE_PRICE = 24
COACH_LICENCES = 1


def ledger(finances):
    """`finances`: the Financier (core.finances_client). Read in the school's
    name: the HelloAsso screen decides who sees what."""

    def read(db: Session, org_id: int) -> dict | None:
        if "finances" in disabled(db, org_id):
            return None
        return finances.get_ledger(db, Member(person_id=0, org_id=org_id, name="", is_treasurer=True))

    return read


def licences(db: Session, org_id: int, members: int) -> dict | None:
    """Licences still to pay: members + coach - licensees of the last reading
    of the FFST site; None if FFST is off or never read."""
    if "ffst" in disabled(db, org_id) or Club.row(db, org_id) is None:
        return None
    lists, read_at = Club.lists(db, org_id)
    if read_at is None:
        return None
    count = max(0, members + COACH_LICENCES - len(lists[LICENSEES]))
    return {"count": count, "price": FFST_LICENCE_PRICE}


def mailboxes(core):
    """The reminders of unpaid instalments (spec/modules/helloasso.md §7.4
    bis) leave from a box of the Messagerie's Mail when the school chose
    one: replies arrive in that box, where the reminders read them, and a
    copy goes to its « Envoyés »."""
    from fastapi import HTTPException

    def boxes(db: Session, org_id: int) -> list[dict]:
        connection = getattr(core, "mail_connection", None)
        if connection is None or "mail" in disabled(db, org_id):
            return []
        return [{"id": a.id, "name": a.name, "address": a.address} for a in connection.accounts(db, org_id)]

    def sender(box_id: int):
        def send(db: Session, org_id: int, to: str, subject: str, text: str, html: str) -> None:
            from ecoles.models import Ecole

            ecole = db.get(Ecole, org_id)

            def envoyer(w):
                w.sender_name = ecole.nom if ecole else ""
                return w.send(to=to, subject=subject, body=text, html=html)

            try:
                core.mail_receiver._call(db, org_id, box_id, envoyer)
            except HTTPException as erreur:
                raise RuntimeError(erreur.detail) from None
            return None

        return send

    def replies(db: Session, org_id: int, box_id: int, addresses: list[str]) -> list[dict]:
        """The mails of the box's inbox from these addresses (latest page
        of each search)."""

        def read(w):
            found = []
            for address in addresses:
                for m in w.list("inbox", query=address)["messages"]:
                    if any((a.get("address") or "").lower() == address for a in m["from"]):
                        found.append({"from": address, "subject": m["subject"], "date": m["date"],
                                      "snippet": m["snippet"]})
            return found

        try:
            return core.mail_receiver._call(db, org_id, box_id, read)
        except HTTPException as erreur:
            raise RuntimeError(erreur.detail) from None

    return boxes, sender, replies
