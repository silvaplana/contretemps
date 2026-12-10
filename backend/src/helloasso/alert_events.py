"""The four HelloAsso alert topics (spec/modules/alertes.md §3): what the
synchronisation saw change, turned into (topic, title, body). Pure: the
sending is the Alerts module's (`core.alert`, or the worker's)."""

from collections.abc import Callable

from .models import HelloAssoRegistration
from .stats import CASHED_OUT, FAILED, PAID
from .sync import is_cancelled

UNPAID = "helloasso.unpaid"
FOLLOW_UP = "helloasso.unpaid_follow_up"
NEW_MEMBER = "helloasso.new_member"
PAYOUT = "helloasso.payout"

MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]

# alert(db, org_id, topic, title, body, link=...)
Alert = Callable[..., None]

# « Voir » sur le bandeau (spec/modules/alertes.md §4) : l'écran de chaque thème.
LINKS = {UNPAID: "admin:helloasso-impayes", FOLLOW_UP: "admin:helloasso-impayes", NEW_MEMBER: "admin:eleves"}


def euros(cents: int) -> str:
    whole, rest = divmod(int(cents), 100)
    return f"{whole:,}".replace(",", " ") + f",{rest:02d} €"


def _day(iso: str | None) -> str:
    try:
        y, m, d = (int(x) for x in (iso or "")[:10].split("-"))
    except ValueError:
        return ""
    return f"{d} {MOIS[m - 1]}"


def _name(r: HelloAssoRegistration) -> str:
    return " ".join(f"{r.first_name or ''} {r.last_name or ''}".split())


def _which(p: dict) -> str:
    n = p.get("installment")
    if isinstance(n, int) and n > 0:
        return f"{'1er' if n == 1 else f'{n}e'} versement"
    return f"Échéance du {_day(p.get('date'))}".strip()


def _pairs(before: list[dict], after: list[dict]):
    """Each payment with its earlier copy (same installment, else same day)."""
    def key(p):
        return p.get("installment") or (p.get("date") or "")[:10]

    old = {key(p): p for p in before or []}
    return [(old.get(key(p)), p) for p in after or []]


def payment_events(changes: list[tuple[HelloAssoRegistration, list[dict]]]) -> list[tuple[str, str, str]]:
    """`changes`: (registration as synchronised now, its payments before).
    A payment newly refused: Impayé ; a refused one now paid: Suivi
    d'impayé ; payments newly paid out: one Versement per payout day."""
    events, payouts = [], {}
    for r, before in changes:
        for old, new in _pairs(before, r.payments):
            if old is None:
                continue
            state, was = new.get("state"), old.get("state")
            if state in FAILED and was not in FAILED and not is_cancelled(r.state):
                events.append((UNPAID, f"Impayé : {_name(r)}",
                               f"{_which(new)} refusé ({euros(new.get('amount') or 0)})"))
            elif state in PAID and was in FAILED:
                events.append((FOLLOW_UP, f"Suivi d’impayé : {_name(r)}",
                               f"a régularisé sur HelloAsso ({euros(new.get('amount') or 0)})"))
            # « Avant le suivi des versements » (no key): not a new payout.
            if (new.get("cash_out_state") in CASHED_OUT and "cash_out_state" in old
                    and old.get("cash_out_state") not in CASHED_OUT):
                day = (new.get("cash_out_date") or "")[:10]
                payouts[day] = payouts.get(day, 0) + (new.get("amount") or 0)
    for day, cents in sorted(payouts.items()):
        events.append((PAYOUT, f"Versement HelloAsso : {euros(cents)}",
                       f"versé sur le compte le {_day(day)}" if day else "versé sur le compte"))
    return events


def new_member_events(registrations: list[HelloAssoRegistration]) -> list[tuple[str, str, str]]:
    return [(NEW_MEMBER, f"Nouvel adhérent : {_name(r)}", r.tier_name or "Inscription HelloAsso")
            for r in registrations]


def send(alert: Alert | None, db, org_id: int, events: list[tuple[str, str, str]]) -> None:
    """Each event to the Alerts module; one that fails stops nothing."""
    for topic, title, body in events if alert is not None else ():
        try:
            alert(db, org_id, topic, title, body, link=LINKS.get(topic))
        except Exception as erreur:  # noqa: BLE001
            db.rollback()
            print(f"HelloAsso, alerte « {title} » de l'école {org_id} : {erreur}")
