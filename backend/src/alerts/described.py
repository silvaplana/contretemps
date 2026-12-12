"""Les alertes décrites avec ses mots (spec/modules/alertes.md §2.2) :
« Avertis-moi 2 semaines avant les vacances scolaires ». L'assistant redit
ce qu'il a compris et écrit une petite formule Python ; on corrige en lui
répondant, ou on valide. La formule validée est gardée en base et rejouée
chaque jour par l'appli, sans rappeler l'assistant : seules la description
et les corrections coûtent (poste « alerte_decrite » des Ressources).

La formule tourne dans le bac à sable des prévisionnels (finances/sandbox.py :
processus séparé, imports et fonctions limités) : elle ne voit que les
données de `data()`.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone

import anthropic
from finances.sandbox import FormulaError, execute
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import calendar_fr
from .alerts import AlertError, clean_channels, to_paris, to_utc
from .models import AlertChoice, AlertRule

logger = logging.getLogger(__name__)

RULE = "rule:"
FUNCTION = "alertes"
MODEL = "claude-opus-5-5"
# Dollars par million de jetons (entrée, sortie), modèles de repli compris.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-opus-4-8": (5.0, 25.0)}
NEXT_DAYS = 400  # horizon des « prochaines » montrées à l'écran

INSTRUCTIONS = """Tu aides le bureau d'une association à régler une alerte : un message envoyé aux administrateurs \
à certains jours, à une certaine heure. La personne décrit ce qu'elle veut en français ; elle peut ensuite \
te corriger en répondant.

Tu renvoies :
- `compris` : ce que tu as compris, en une ou deux phrases simples, avec le jour et l'heure (heure de Paris), \
pour que la personne vérifie. Si un point manque (l'heure, la zone…), choisis le plus courant et dis-le \
(« à 9 h », « zone de l'école : B »).
- `titre` : le nom court de l'alerte, 4 mots au plus (« Vacances scolaires »).
- `formule` : du Python qui définit une fonction alertes(donnees, p) et renvoie la liste des alertes entre \
donnees["debut"] et donnees["fin"] (dates AAAA-MM-JJ, comprises), chacune \
{{"date": "AAAA-MM-JJ", "heure": "HH:MM", "texte": "…"}} ; texte = le message, court (« Dans 2 semaines : \
vacances d'hiver »). Seuls les modules math et datetime peuvent être importés ; pas de fichier, pas de réseau, \
pas de print, pas de nom ni d'attribut commençant par « _ », pas de .format() (f-strings). Simple, commenté \
en français ; p est vide.
Si la demande a besoin d'une information que les données n'ont pas, renvoie une formule vide et dis dans \
`compris` ce qui manque.

Les données (dictionnaire donnees) :
- debut, fin : la période demandée (AAAA-MM-JJ) ;
- ecole : {{"academie", "zone"}} (zone A, B ou C ; null hors métropole) ;
- vacances : [{{"nom", "zone", "debut", "reprise"}}] : les vacances scolaires des zones A, B et C, \
debut = premier jour de vacances, reprise = jour de reprise des cours (null si pas encore publiée).
Aujourd'hui : {today}.
"""


class RuleJson(BaseModel):
    compris: str
    titre: str
    formule: str


def cost_usd(model: str, usage) -> float:
    inp, out = PRICES.get(model, PRICES[MODEL])
    return round(((usage.input_tokens or 0) * inp + (usage.output_tokens or 0) * out) / 1_000_000, 5)


def today_paris(now: datetime | None = None) -> date:
    return to_paris(now or datetime.now(timezone.utc).replace(tzinfo=None)).date()


def data(postal_code: str | None, start: date, end: date) -> dict:
    found = calendar_fr.academy(postal_code)
    return {
        "debut": start.isoformat(),
        "fin": end.isoformat(),
        "ecole": {"academie": found[0], "zone": found[1]} if found else {"academie": None, "zone": None},
        "vacances": calendar_fr.holidays(),
    }


def run(code: str, postal_code: str | None, start: date, end: date) -> list[dict]:
    """Les alertes de la formule entre start et end, triées, contrôlées :
    [{"date", "heure", "texte"}]. FormulaError si elle échoue."""
    out = execute(code, data(postal_code, start, end), {}, FUNCTION)
    if not isinstance(out, list):
        raise FormulaError("La formule doit renvoyer une liste")
    items = []
    for item in out:
        try:
            day = date.fromisoformat(str(item["date"]))
            hour = time.fromisoformat(str(item.get("heure") or "09:00"))
            text = str(item["texte"]).strip()[:200]
        except (KeyError, TypeError, ValueError) as exc:
            raise FormulaError(f"Alerte mal écrite : {item!r}") from exc
        if start <= day <= end and text:
            items.append({"date": day.isoformat(), "heure": hour.strftime("%H:%M"), "texte": text})
    return sorted(items, key=lambda i: (i["date"], i["heure"]))


class Understander:
    # La 2e tentative reçoit l'erreur de la 1re pour corriger la formule.
    ATTEMPTS = 2

    def __init__(
        self,
        note_cost: Callable[[Session, int, float, str], None] | None = None,
        cap_reached: Callable[[Session, int], bool] | None = None,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self.note_cost = note_cost
        self.cap_reached = cap_reached
        self._client = client

    def understand(self, db: Session, org_id: int, postal_code: str | None, conversation: list[dict],
                   today: date | None = None) -> dict:
        """conversation : [{"role": "user"|"assistant", "text"}], la description,
        puis les « J'ai compris » et les corrections. Rend {understood, title,
        code, next, cost_usd}."""
        if self._client is None and not os.environ.get("ANTHROPIC_API_KEY"):
            raise AlertError("L'assistant n'est pas disponible.")
        if self.cap_reached is not None and self.cap_reached(db, org_id):
            raise AlertError("Le plafond mensuel de l'assistant est atteint.")
        if not conversation or conversation[-1].get("role") != "user" or not str(conversation[-1].get("text", "")).strip():
            raise AlertError("Décrivez l'alerte.")
        if self._client is None:
            self._client = anthropic.Anthropic()
        today = today or today_paris()
        messages = [{"role": m["role"], "content": str(m["text"])[:2000]} for m in conversation[-12:]]
        total = 0.0
        for attempt in range(self.ATTEMPTS):
            try:
                answer = self._client.beta.messages.parse(
                    model=MODEL,
                    max_tokens=8000,
                    system=INSTRUCTIONS.format(today=today.isoformat()),
                    messages=messages,
                    output_config={"effort": "low"},
                    output_format=RuleJson,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
            except anthropic.APIError as exc:
                logger.exception("Alerte décrite : appel refusé")
                raise AlertError("L'assistant n'a pas pu lire la demande : réessayez.") from exc
            cost = cost_usd(answer.model, answer.usage)
            total += cost
            if self.note_cost is not None:
                self.note_cost(db, org_id, cost, answer.model)
            read = answer.parsed_output
            if answer.stop_reason == "refusal" or read is None:
                raise AlertError("L'assistant n'a pas pu lire la demande : reformulez-la.")
            result = {"understood": read.compris.strip(), "title": read.titre.strip()[:200], "code": read.formule,
                      "next": [], "cost_usd": round(total, 5)}
            if not read.formule.strip():
                return result
            try:
                result["next"] = run(read.formule, postal_code, today, today + timedelta(days=NEXT_DAYS))[:3]
                return result
            except FormulaError as exc:
                if attempt + 1 == self.ATTEMPTS:
                    raise AlertError("L'assistant n'a pas su écrire la formule : reformulez la demande.") from exc
                messages += [
                    {"role": "assistant", "content": read.model_dump_json()},
                    {"role": "user", "content": f"Ta formule a échoué : {exc}. Corrige-la."},
                ]
        raise AlertError("L'assistant n'a pas su écrire la formule.")  # pragma: no cover


def _pending(rule: AlertRule, items: list[dict], after: datetime) -> list[dict]:
    """Les alertes du jour encore à venir, heure en UTC."""
    out = []
    for i in items:
        due = to_utc(datetime.combine(date.fromisoformat(i["date"]), time.fromisoformat(i["heure"])))
        if due >= after:
            out.append({"due_at": due.isoformat(), "text": i["texte"]})
    return out


def add_rule(db: Session, org_id: int, postal_code: str | None, *, title: str, description: str, understood: str,
             code: str, urgent: bool, author_id: int | None, channels: list[str],
             now: datetime | None = None) -> AlertRule:
    title = title.strip()
    if not title or not code.strip():
        raise AlertError("Rien à valider : décrivez l'alerte.")
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    today = today_paris(now)
    try:
        items = run(code, postal_code, today, today)
    except FormulaError as exc:
        raise AlertError(f"La formule ne fonctionne pas : {exc}") from exc
    rule = AlertRule(org_id=org_id, title=title[:200], description=description.strip()[:4000],
                     understood=understood.strip()[:1000], code=code, urgent=urgent, created_by=author_id,
                     checked_on=today)
    rule.pending = _pending(rule, items, now)
    db.add(rule)
    db.flush()
    if author_id is not None:
        db.add(AlertChoice(org_id=org_id, account_id=author_id, topic=f"{RULE}{rule.id}",
                           channels=clean_channels(channels)))
    db.commit()
    return rule


def rules(db: Session, org_id: int) -> list[AlertRule]:
    return list(db.scalars(select(AlertRule).where(AlertRule.org_id == org_id).order_by(AlertRule.id)))


def delete_rule(db: Session, rule: AlertRule) -> None:
    db.execute(delete(AlertChoice).where(AlertChoice.org_id == rule.org_id, AlertChoice.topic == f"{RULE}{rule.id}"))
    db.delete(rule)
    db.commit()


def send_rules(db: Session, deliver: Callable, postal_codes: Callable[[Session, int], str | None],
               now: datetime | None = None) -> int:
    """Chaque minute (worker de relance) : une fois par jour, la formule de
    chaque alerte décrite donne les alertes du jour ; on envoie celles dont
    l'heure est passée. deliver(db, org_id, topic, title, body, urgent)."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    today = today_paris(now)
    sent = 0
    for rule in rules_all(db):
        if rule.checked_on != today:
            try:
                rule.pending = _pending(rule, run(rule.code, postal_codes(db, rule.org_id), today, today),
                                        datetime.combine(today, time()) - timedelta(days=1))
            except FormulaError:
                logger.exception("Alerte décrite %s : formule en échec", rule.id)
                rule.pending = []
            rule.checked_on = today
            db.commit()
        due = [p for p in rule.pending or [] if datetime.fromisoformat(p["due_at"]) <= now]
        if not due:
            continue
        # Retirées d'abord : une erreur d'envoi ne les renverra pas chaque minute.
        rule.pending = [p for p in rule.pending if p not in due]
        db.commit()
        for p in due:
            deliver(db, rule.org_id, f"{RULE}{rule.id}", rule.title, p["text"], rule.urgent)
            sent += 1
    return sent


def rules_all(db: Session) -> list[AlertRule]:
    return list(db.scalars(select(AlertRule).order_by(AlertRule.id)))


def get_rule(db: Session, rule_id: int) -> AlertRule | None:
    return db.get(AlertRule, rule_id)
