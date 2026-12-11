"""Documents de l'AG (spec/modules/financier.md §8.6) : Synthèse
Dépenses-Recettes, Balance, Grand livre, Honoraires par professeur, calculés
au centime depuis les lignes de banque (compte du plan confirmé, voir
accounting.py) et la caisse, pour la saison d'un bilan. Jamais un chiffre
écrit par un modèle : des additions.

Comptabilité de trésorerie : chaque ligne de banque est une écriture à deux
lignes (compte du plan contre 512x la banque, 530 la caisse) ; les soldes de
départ des comptes de trésorerie sont repris dans 110 « Report à nouveau »
pour que la Balance soit équilibrée.

Niveau Complet (partie double, §8.7) : une ligne de banque qui a une pièce
passe par le tiers (achat du jour de la facture 6xx contre 401, honoraires et
notes de frais contre 467x ; paiement 401 contre 512x, même lettre) ; les
soldes de départ viennent de la saisie du trésorier (fin_opening_balances)
ou de la clôture de la saison précédente (fin_closings), sinon de la
trésorerie des relevés. Les écritures ne sont pas stockées : elles sont
recalculées depuis les lignes de banque, de caisse et les pièces, donc
toujours justes ; la clôture fige le résultat et les soldes reportés.

Une ligne sans compte confirmé va dans « À classer » (dépense ou recette
selon le sens) plutôt que d'être inventée.
"""

from __future__ import annotations

import html
import io
import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session

from .accounting import Accounting
from .balance_reader import read_balance
from .exports import _CSS, _eur, _fr, html_to_pdf
from .chart import GENERAL, is_cheque_deposit
from .models import EXPENSE, FULL, INCOME, THIRD_PARTY, FinAccount, FinBudgetLine, FinCashLine, FinClosing, FinManualEntry, FinOpeningBalance, FinOperation, FinOperationAccount, FinSeasonNote, FinDocumentChoice, FinDocumentTemplate, FinYearEndEntry
from .ports import Member, Season
from . import presentation, year_end
from .season_documents import BASE, LABELS, ON_REQUEST, OTHER, RAPPORT, default_name, next_name, provisional_name, recognize

# Numéros des comptes de trésorerie et de report (plan associatif).
BANK_BASE = "512"
CASH = "530"
CARRY_FORWARD = "110"
# Virements entre comptes bancaires, en Complet : 512a → 580 → 512b (forme
# des logiciels de comptabilité ; Seb, 10 novembre 2026).
INTERNAL_TRANSFERS = "580"
# Compte de tiers par nature de pièce (préfixe du plan associatif).
THIRD_PARTY_PREFIX = {"achat": "401", "honoraires": "467", "frais": "467"}
FEE_PREFIX = "467"
THIRD_PARTY_JOURNAL = {"achat": "AC", "honoraires": "HO", "frais": "NF"}
UNCLASSIFIED = {EXPENSE: ("65900", "Dépenses à classer"), INCOME: ("75900", "Recettes à classer")}

CLASS_LABELS = {
    "60": "Achats",
    "61": "Services extérieurs",
    "62": "Autres services extérieurs",
    "63": "Impôts et taxes",
    "64": "Charges de personnel",
    "65": "Autres charges",
    "66": "Charges financières",
    "67": "Charges exceptionnelles",
    "68": "Dotations",
    "70": "Ventes et prestations",
    "74": "Subventions",
    "75": "Produits de gestion courante",
    "76": "Produits financiers",
    "77": "Produits exceptionnels",
    "78": "Reprises",
}

KINDS = {
    "synthese": ("Synthèse Dépenses-Recettes", "xlsx", "simple"),
    "balance": ("Balance", "pdf", "complet"),
    "grand-livre": ("Grand livre", "pdf", "complet"),
    "bilan": ("Bilan actif-passif", "pdf", "complet"),
    "honoraires": ("Honoraires par professeur", "xlsx", "complet"),
    "fec": ("FEC", "txt", "simple"),
    "budget": ("Budget prévisionnel", "xlsx", "simple"),
}

# Fichier des écritures comptables (article A47 A-1 du livre des procédures
# fiscales) : 18 colonnes séparées par une tabulation, dates AAAAMMJJ,
# montants à virgule.
FEC_COLUMNS = [
    "JournalCode", "JournalLib", "EcritureNum", "EcritureDate", "CompteNum", "CompteLib", "CompAuxNum", "CompAuxLib",
    "PieceRef", "PieceDate", "EcritureLib", "Debit", "Credit", "EcritureLet", "DateLet", "ValidDate", "Montantdevise", "Idevise",
]
JOURNALS = {"AN": "A-nouveaux", "BQ": "Banque", "CA": "Caisse", "AC": "Achats", "VE": "Ventes", "HO": "Honoraires", "NF": "Notes de frais", "OD": "Opérations diverses"}
# Mise en page des états comptables (Grand livre, Balance) : bandeau, titre
# centré, bloc par compte, totaux en gras ; sobre, le nom de l'association seul.
_REPORT_CSS = """
th.l, td.l { text-align: left; } th.c { text-align: center; }
table.bandeau { border: 1px solid #8a6; background: #eef7ee; }
table.bandeau td { border: 0; padding: 4pt 6pt; text-align: left; }
table.bandeau .org { font-size: 13pt; font-weight: bold; color: #264; }
td.edition { text-align: right !important; color: #666; }
h1.titre { text-align: center; font-size: 14pt; margin: 8pt 0 4pt; }
h1.titre .periode { font-size: 12pt; font-weight: bold; }
table.ligne td { border: 0; font-weight: bold; padding: 2pt 0 8pt; text-align: left; }
table.ligne td.edition { color: #222; }
table.compte { margin-top: 6pt; table-layout: fixed; }
tr.compte th { background: #f3e2cf; font-size: 8pt; padding: 2pt 3pt; }
tr.total.grand td { font-size: 10pt; border-top: 2px solid #333; border-bottom: 2px solid #333; padding: 4pt 3pt; }
"""
# Le cadenas de la colonne Type du Grand livre (écriture validée), en SVG : pas d'emoji dans le PDF.
_PADLOCK = (
    "<svg width='9' height='11' viewBox='0 0 24 28' aria-label='validée'><rect x='3' y='12' width='18' height='14' rx='2' fill='#333'/>"
    "<path d='M7 12V8a5 5 0 0 1 10 0v4' fill='none' stroke='#333' stroke-width='3'/></svg>"
)


@dataclass
class AgPorts:
    """Ce que l'appli hôte fournit : les pièces à payer (fournisseurs,
    Synthèse), les honoraires payés par prof et par mois (DAS-2), et le
    rangement d'un fichier dans Docs › Financier › AG (ids des fichiers)."""

    unpaid: Callable[[Session, int], list[dict]] | None = None
    fees: Callable[[Session, int, str, str], list[dict]] | None = None
    store: Callable[[Session, Member, list[str], list[tuple[str, Path]]], list[int]] | None = None
    folder: Callable[[Session, Member], int | None] | None = None  # le dossier AG de Docs, pour l'ouvrir
    org_name: Callable[[Session, int], str] | None = None
    # « Repartir à zéro » (§8.7) : défaire les pièces datées de la période et
    # les justifications des transactions données ; rend le nombre de pièces.
    reset_pieces: Callable[[Session, Member, str, str, list[int]], int] | None = None
    # La Balance de la saison précédente déposée dans Docs (nom, fichier), pour
    # en reprendre les soldes de départ (§8.7, Seb 10/11) ; None : aucune.
    balance_file: Callable[[Session, Member, Season], tuple[str, Path] | None] | None = None
    # Lecture de secours de cette Balance par le modèle quand ses colonnes ne se lisent pas.
    balance_model: Callable[[Session, int, Path, str], list[tuple[str, str, int]]] | None = None
    # (db, org_id, xlsx, nom, chiffres) → ([{cell, label, keys}], coût) : le repérage, une fois, des
    # cases du tableau de l'an dernier (presentation.PresentationReader.read) ; None : présentation de l'appli.
    presentation: Callable[[Session, int, bytes, str, dict], tuple[list[dict], float]] | None = None
    # Les fichiers du Bilan financier d'une saison dans Docs (id, nom, fichier) :
    # les documents de l'an dernier servent de modèle (§8.10, étape 6).
    previous_documents: Callable[[Session, Member, Season], list[tuple[int, str, Path]]] | None = None
    # Dépose les documents d'une saison clôturée dans son Bilan financier de
    # Docs, à la demande de la trésorière (§8.10, étape 7, Seb 13/11) ; rend
    # l'endroit (« Financier › BILAN FINANCIER »).
    deposit: Callable[[Session, Member, Season, list[tuple[str, bytes]]], str] | None = None


@dataclass
class Line:
    """Une ligne du grand livre : date, journal, libellé, pièce, débit et
    crédit en centimes."""

    date: str
    journal: str
    label: str
    piece: str
    debit: int = 0
    credit: int = 0
    letter: str = ""
    operation_id: int | None = None
    piece_id: int | None = None  # la pièce (Financier › Pièces) dont vient la ligne


@dataclass
class Account:
    number: str
    label: str
    nature: str  # depense, recette, banque, caisse, report
    event: str | None = None
    lines: list[Line] = field(default_factory=list)

    @property
    def debit(self) -> int:
        return sum(l.debit for l in self.lines)

    @property
    def credit(self) -> int:
        return sum(l.credit for l in self.lines)

    @property
    def balance(self) -> int:
        """Solde signé : positif = débiteur."""
        return self.debit - self.credit


class AgDocuments:
    def __init__(
        self,
        ledger: Callable[[Session, Member], dict],
        accounting: Accounting,
        seasons: Callable[[Session, int], list[Season]],
        ports: AgPorts | None = None,
    ) -> None:
        self.ledger = ledger
        self.accounting = accounting
        self.seasons = seasons
        self.ports = ports or AgPorts()

    # ----- le grand livre en mémoire -----

    def books(self, db: Session, member: Member, season: Season, full: bool | None = None) -> dict[str, Account]:
        """Tous les comptes mouvementés sur la saison, avec leurs lignes, les
        soldes de départ et le report à nouveau. full : partie double (par
        défaut selon le niveau de l'organisation)."""
        ledger = self.ledger(db, member)
        rows = [r for r in reversed(ledger["rows"]) if season.start_date <= r["date"] <= season.end_date]
        # Arrêté au dernier jour connu des comptes (jamais avant le début).
        as_of = max((a["asOf"] for a in ledger["accounts"] if a.get("asOf")), default=season.end_date)
        cutoff = max(season.start_date, min(season.end_date, as_of))
        chart = {a.id: a for a in self.accounting.accounts(db, member.org_id)}
        books: dict[str, Account] = {}

        def account(number: str, label: str, nature: str, event: str | None = None) -> Account:
            return books.setdefault(number, Account(number, label, nature, event))

        # Numéro du compte au Grand livre : choisi par le trésorier dans la
        # fiche du compte, sinon 512 + rang (service.ledger_numbers).
        bank_numbers = {a["id"]: (a["ledgerNumber"], a["name"]) for a in ledger["allAccounts"]}

        # Soldes de départ de la trésorerie (banque : solde de la veille de la
        # saison, ou premier solde connu moins les opérations qui y mènent ;
        # caisse : lignes antérieures) contre 110.
        def effect(r: dict, aid: int, name: str) -> int:
            """Ce qu'une ligne de l'historique fait au compte aid (centimes)."""
            cents = round(r["amount"] * 100)
            if r.get("transfer"):
                return (-cents if r["accountId"] == aid else 0) + (cents if r["transfer"]["to"] == name else 0)
            return cents if r["accountId"] == aid else 0

        if full is None:
            full = self.accounting.level(db, member.org_id) == FULL
        opening_total = 0
        all_rows = list(reversed(ledger["rows"]))
        entered = self._opening_lines(db, member.org_id, season) if full else None
        if entered is not None:
            for number, label, nature, balance in entered:
                account(number, label, nature).lines.append(
                    Line(season.start_date, "AN", "Solde au début de la saison", "", max(balance, 0), max(-balance, 0))
                )
            bank_numbers_for_opening = {}
        else:
            bank_numbers_for_opening = bank_numbers
        for aid, (number, name) in bank_numbers_for_opening.items():
            known = [r for r in all_rows if r["balances"].get(str(aid)) is not None]
            before = [r for r in known if r["date"] < season.start_date]
            if before:
                opening_cents = round(before[-1]["balances"][str(aid)] * 100)
            else:
                first = next((r for r in known if r["date"] >= season.start_date), None)
                if first is None:
                    continue
                until = all_rows[: all_rows.index(first) + 1]
                opening_cents = round(first["balances"][str(aid)] * 100) - sum(effect(r, aid, name) for r in until)
            acc = account(number, name, "banque")
            acc.lines.append(Line(season.start_date, "AN", "Solde au début de la saison", "", max(opening_cents, 0), max(-opening_cents, 0)))
            opening_total += opening_cents
        cash_before = sum(
            l.amount for l in db.scalars(select(FinCashLine).where(FinCashLine.org_id == member.org_id, FinCashLine.date < date.fromisoformat(season.start_date)))
        ) if entered is None else 0
        if cash_before:
            account(CASH, "Caisse", "caisse").lines.append(Line(season.start_date, "AN", "Solde au début de la saison", "", max(cash_before, 0), max(-cash_before, 0)))
            opening_total += cash_before
        if opening_total:
            account(CARRY_FORWARD, "Report à nouveau", "report").lines.append(
                Line(season.start_date, "AN", "Trésorerie au début de la saison", "", max(-opening_total, 0), max(opening_total, 0))
            )

        # Caisse de la saison, et les retraits au distributeur (la ligne de
        # banque va alors dans 530, pas dans un compte du plan).
        cash_lines = list(
            db.scalars(
                select(FinCashLine).where(
                    FinCashLine.org_id == member.org_id,
                    FinCashLine.date >= date.fromisoformat(season.start_date),
                    FinCashLine.date <= date.fromisoformat(season.end_date),
                ).order_by(FinCashLine.date, FinCashLine.id)
            )
        )
        withdrawals = {l.transfer_operation_id for l in cash_lines if l.transfer_operation_id is not None}

        # Lignes de banque : compte du plan (ou à classer) contre 512x ; en
        # Complet, une ligne avec pièce passe par le tiers, avec une lettre.
        confirmed = self.accounting._lines(db, member.org_id)
        if full:
            unpaid = list(self.ports.unpaid(db, member.org_id)) if self.ports.unpaid else []
            if self._create_fee_accounts(db, member, [r["piece"] for r in rows if r.get("piece")] + unpaid, chart.values()):
                chart = {a.id: a for a in self.accounting.accounts(db, member.org_id)}
        third_parties = [a for a in chart.values() if a.nature == THIRD_PARTY and a.active] if full else []
        letters: dict[str, int] = defaultdict(int)
        # Une facture payée en plusieurs fois (acompte puis « Reste dû », qui la `settles`) : une
        # seule lettre pour la facture et tous ses paiements, posée quand leur somme fait la facture.
        paid_by_group: dict[int, int] = defaultdict(int)
        invoice_by_group: dict[int, int] = {}
        for r in rows:
            p = r.get("piece")
            cents = round(r["amount"] * 100)
            if not p or r.get("transfer") or cents >= 0:
                continue
            group = p.get("settles") or p["id"]
            paid_by_group[group] += -cents
            if not p.get("settles"):
                invoice_by_group[group] = round(float(p.get("amount") or 0) * 100) or -cents
        group_letters: dict[int, str] = {}

        def group_letter(third_number: str, group: int) -> str:
            if paid_by_group[group] != invoice_by_group.get(group):
                return ""
            if group not in group_letters:
                letters[third_number] += 1
                group_letters[group] = _letter(letters[third_number])
            return group_letters[group]

        for r in rows:
            cents = round(r["amount"] * 100)
            if r.get("transfer"):
                # Virement interne : 512a → 512b (le débit porte la ligne) ;
                # en Complet, par 580 Virements internes, soldé aussitôt.
                src = bank_numbers[r["accountId"]]
                dst = next((n for aid, n in bank_numbers.items() if n[1] == r["transfer"]["to"]), None)
                account(*src, "banque").lines.append(Line(r["date"], "BQ", r["label"], "", 0, cents))
                if full:
                    via = account(INTERNAL_TRANSFERS, "Virements internes", "virement").lines
                    via.append(Line(r["date"], "BQ", r["label"], "", cents, 0))
                    if dst:
                        via.append(Line(r["date"], "BQ", r["label"], "", 0, cents))
                if dst:
                    account(*dst, "banque").lines.append(Line(r["date"], "BQ", r["label"], "", cents, 0))
                continue
            bank_number, bank_name = bank_numbers[r["accountId"]]
            journal = f"BQ{bank_number[-1]}"
            if (r.get("piece") or {}).get("nature") == "vente":
                journal = "VE"  # la banque contre les comptes de la vente, au journal des ventes (§8.12)
            # Colonne Pièce : le numéro donné à la validation (AC-2025-001), sinon le titre de la pièce.
            piece = (r["piece"].get("number") or r["piece"]["title"]) if r.get("piece") else ""
            account(bank_number, bank_name, "banque").lines.append(
                Line(r["date"], journal, r["label"], piece, max(cents, 0), max(-cents, 0), operation_id=r["id"])
            )
            if r["id"] in withdrawals:
                account(CASH, "Caisse", "caisse").lines.append(Line(r["date"], journal, r["label"], "", -cents, 0, operation_id=r["id"]))
                continue
            if cents < 0 and r.get("piece") and r["piece"].get("settles"):
                # « Reste dû » : le solde d'une facture déjà passée en charge ; au
                # Complet, un paiement de plus sur le tiers, rien d'autre (§8.7).
                third = _third_party(third_parties, r["piece"])
                if third is not None:
                    tiers = account(third.number, third.label, THIRD_PARTY)
                    tiers.lines.append(Line(r["date"], journal, r["label"], piece, -cents, 0, group_letter(third.number, r["piece"]["settles"]), r["id"]))
                    continue
            splits = confirmed.get(r["id"])
            parts = [(chart[l.account_id], l.amount) for l in splits] if splits else [(None, cents)]
            third = _third_party(third_parties, r.get("piece")) if cents < 0 and splits else None
            if third is not None:
                # Achat du jour de la facture : 6xx contre le tiers, au montant de
                # la facture ; paiement : tiers contre 512x, au montant de la
                # banque. Même montant (en une ou plusieurs fois) : lettrés ; sinon
                # (acompte, écart à régler) les lignes restent ouvertes sur le tiers (§8.7).
                invoice = round(float(r["piece"].get("amount") or 0) * 100) or -cents
                letter = group_letter(third.number, r["piece"]["id"])
                day = max(r["piece"]["date"], season.start_date) if r["piece"].get("date") else r["date"]
                buy = THIRD_PARTY_JOURNAL[r["piece"]["nature"]]
                tiers = account(third.number, third.label, THIRD_PARTY)
                tiers.lines.append(Line(day, buy, r["piece"]["title"], piece, 0, invoice, letter, r["id"]))
                tiers.lines.append(Line(r["date"], journal, r["label"], piece, -cents, 0, letter, r["id"]))
                # La charge au montant de la facture, répartie comme la banque l'a été.
                for acc_row, amount in parts:
                    share = round(amount * invoice / -cents) if cents else -invoice
                    acc = account(acc_row.number, acc_row.label, acc_row.nature, acc_row.event)
                    acc.lines.append(Line(day, buy, r["piece"]["title"], piece, -share, 0, operation_id=r["id"]))
                continue
            for acc_row, amount in parts:
                if acc_row is None:
                    number, label = UNCLASSIFIED[EXPENSE if amount < 0 else INCOME]
                    acc = account(number, label, EXPENSE if amount < 0 else INCOME)
                else:
                    acc = account(acc_row.number, acc_row.label, acc_row.nature, acc_row.event)
                acc.lines.append(Line(r["date"], journal, r["label"], piece, max(-amount, 0), max(amount, 0), operation_id=r["id"]))

        # Complet : les factures validées pas encore payées, datées de la saison,
        # entrent en charge le jour de la facture contre leur tiers (401 / 467x),
        # sans lettre : elles sont dues au dernier jour de la saison (§8.10, étape 4).
        if full and self.ports.unpaid:
            by_number = {a.number: a for a in chart.values() if a.active}
            for u in unpaid:
                day = u.get("date")
                if not day or not (season.start_date <= day <= season.end_date) or u.get("settles"):
                    continue  # un « Reste dû » n'est pas une facture : la sienne est déjà passée
                third = _third_party(third_parties, u)
                if third is None:
                    continue
                cents = round(u["amount"] * 100)
                charge = by_number.get(u.get("account") or "")
                if charge is None or charge.nature != EXPENSE:
                    number, label = UNCLASSIFIED[EXPENSE]
                    acc = account(number, label, EXPENSE)
                else:
                    acc = account(charge.number, charge.label, charge.nature, charge.event)
                journal = THIRD_PARTY_JOURNAL[u["nature"]]
                ref = u.get("number") or u["title"]
                acc.lines.append(Line(day, journal, u["title"], ref, cents, 0, piece_id=u.get("id")))
                account(third.number, third.label, THIRD_PARTY).lines.append(Line(day, journal, u["title"], ref, 0, cents, piece_id=u.get("id")))

        # Complet : les écritures saisies à la main (journal OD, §8.10 étape 4).
        if full:
            for e in self._manual_entries(db, member.org_id, season):
                debit, credit = chart.get(e.debit_account_id), chart.get(e.credit_account_id)
                if debit is None or credit is None:
                    continue
                day = e.date.isoformat()
                account(debit.number, debit.label, debit.nature, debit.event).lines.append(Line(day, "OD", e.label, "", e.amount, 0))
                account(credit.number, credit.label, credit.nature, credit.event).lines.append(Line(day, "OD", e.label, "", 0, e.amount))

        # Complet : les écritures de fin d'année validées (§8.14), recalculées depuis les choix.
        if full:
            previous = self._previous(db, member.org_id, season)
            carried = previous is not None and self.closing(db, member.org_id, previous.id) is not None
            by_number = {a.number: a for a in chart.values()}
            for day, label, debit, credit, cents in year_end.lines(
                self._year_end_entries(db, member.org_id), {a.id: a.number for a in chart.values()}, season.id,
                date.fromisoformat(season.start_date), date.fromisoformat(season.end_date), previous.id if carried else None,
            ):
                for number, d, c in ((debit, cents, 0), (credit, 0, cents)):
                    a = by_number.get(number)
                    label_, nature = (a.label, a.nature) if a else year_end.ACCOUNTS[number][:2]
                    account(number, label_, nature, a.event if a else None).lines.append(Line(day.isoformat(), "OD", label, "", d, c))

        # Caisse : compte du plan contre 530 (un retrait est déjà passé par
        # la banque ci-dessus).
        for l in cash_lines:
            if l.transfer_operation_id is not None:
                continue
            day = l.date.isoformat()
            account(CASH, "Caisse", "caisse").lines.append(Line(day, "CA", l.label, "", max(l.amount, 0), max(-l.amount, 0)))
            acc_row = chart.get(l.account_id)
            if acc_row is None:
                number, label = UNCLASSIFIED[EXPENSE if l.amount < 0 else INCOME]
                acc = account(number, label, EXPENSE if l.amount < 0 else INCOME)
            else:
                acc = account(acc_row.number, acc_row.label, acc_row.nature, acc_row.event)
            acc.lines.append(Line(day, "CA", l.label, "", max(-l.amount, 0), max(l.amount, 0)))
        # La pièce de chaque ligne de banque (Balance : toucher la pièce ouvre sa fiche).
        piece_of = {r["id"]: r["piece"]["id"] for r in rows if r.get("piece")}
        for acc in books.values():
            for l in acc.lines:
                if l.piece_id is None and l.piece and l.operation_id in piece_of:
                    l.piece_id = piece_of[l.operation_id]
            acc.lines.sort(key=lambda l: l.date)
        books["_cutoff"] = cutoff  # type: ignore[assignment]
        return books

    # ----- soldes de départ et clôture (Complet, §8.7) -----

    def _previous(self, db: Session, org_id: int, season: Season) -> Season | None:
        seasons = sorted(self.seasons(db, org_id), key=lambda s: s.start_date)
        index = next((i for i, s in enumerate(seasons) if s.id == season.id), None)
        return seasons[index - 1] if index else None

    def closing(self, db: Session, org_id: int, season_id: int) -> FinClosing | None:
        """La clôture en vigueur d'une saison (pas rouverte)."""
        return db.scalar(
            select(FinClosing).where(FinClosing.org_id == org_id, FinClosing.season_id == season_id, FinClosing.reopened_at.is_(None))
        )

    def _create_fee_accounts(self, db: Session, member: Member, pieces: list[dict], accounts) -> bool:
        """Un prof sans compte d'honoraires (Seb, 10/11) : à sa première facture,
        l'appli crée « 467n Honoraires Nom » (prochain numéro libre) plutôt que
        de le ranger chez un autre prof. Rend True si un compte a été créé."""
        fee_accounts = [a for a in accounts if a.number.startswith(FEE_PREFIX)]
        taken = {a.number for a in accounts}
        created = False
        for piece in pieces:
            person = str(piece.get("person") or "").strip()
            if piece.get("nature") != "honoraires" or not person:
                continue
            if _third_party(fee_accounts, piece) is not None and any(_named(a, person) for a in fee_accounts):
                continue
            n = 1
            while f"{FEE_PREFIX}{n}" in taken:
                n += 1
            number = f"{FEE_PREFIX}{n}"
            new = self.accounting.create_account(db, member, {"number": number, "label": f"Honoraires {person}", "nature": THIRD_PARTY})
            fee_accounts.append(SimpleNamespace(number=number, label=new["label"], nature=THIRD_PARTY, active=True))
            taken.add(number)
            created = True
        return created

    def _opening_lines(self, db: Session, org_id: int, season: Season) -> list[tuple[str, str, str, int]] | None:
        """Les soldes de départ (numéro, libellé, nature, solde signé) :
        saisis par le trésorier, sinon reportés de la clôture précédente,
        sinon None (trésorerie des relevés). Toujours équilibrés par 110."""
        entered = list(
            db.scalars(select(FinOpeningBalance).where(FinOpeningBalance.org_id == org_id, FinOpeningBalance.season_id == season.id))
        )
        if entered:
            lines = [(b.number, b.label, _nature_of(b.number, db, self.accounting, org_id), b.balance) for b in entered]
        else:
            previous = self._previous(db, org_id, season)
            closing = self.closing(db, org_id, previous.id) if previous else None
            if closing is None:
                return None
            lines = [(b["number"], b["label"], b["nature"], b["balance"]) for b in closing.balances]
        lines = [l for l in lines if l[3]]
        gap = sum(l[3] for l in lines)
        if gap:
            lines = [l for l in lines if l[0] != CARRY_FORWARD]
            carried = next((l[3] for l in lines if l[0] == CARRY_FORWARD), 0)
            lines.append((CARRY_FORWARD, "Report à nouveau", "report", carried - gap))
        return lines

    def opening_missing(self, db: Session, member: Member, season: Season) -> bool:
        """Au niveau Complet, les soldes de départ de la saison ne sont ni
        repris (saisis) ni reportés par la clôture d'avant : la Balance et le
        Grand-livre n'ont que la banque des relevés, sans tiers ni fonds
        (Seb, 20/11 : le dire en haut de ces écrans)."""
        if self.accounting.level(db, member.org_id) != FULL:
            return False
        saisis = db.scalar(
            select(FinOpeningBalance.id).where(FinOpeningBalance.org_id == member.org_id, FinOpeningBalance.season_id == season.id)
        )
        return not saisis and self._opening_lines(db, member.org_id, season) is None

    def opening(self, db: Session, member: Member, season: Season) -> dict:
        """Les soldes de départ à l'écran : d'où ils viennent, un solde par
        compte du bilan (en euros), et la vérification des 512x contre les
        relevés."""
        entered = self._opening_lines(db, member.org_id, season)
        source = "saisie" if db.scalar(
            select(FinOpeningBalance.id).where(FinOpeningBalance.org_id == member.org_id, FinOpeningBalance.season_id == season.id)
        ) else ("cloture" if entered is not None else "releves")
        # Trésorerie des relevés au début de la saison : sans soldes saisis,
        # c'est ce que books() prend ; sinon la référence de la vérification.
        books = self.books(db, member, season, full=False)
        statements = self._statement_opening(db, member, season, books)
        if entered is None:
            lines = [(n, label, nature, balance) for n, (label, nature, balance) in statements.items()]
            total = sum(l[3] for l in lines)
            if total:
                lines.append((CARRY_FORWARD, "Report à nouveau", "report", -total))
        else:
            lines = entered
        by_number = {l[0]: l for l in lines}
        for a in self.accounting.accounts(db, member.org_id, active_only=True):
            if a.nature == THIRD_PARTY or a.number.startswith("47"):
                by_number.setdefault(a.number, (a.number, a.label, a.nature, 0))
        for number, (label, nature, _) in statements.items():
            by_number.setdefault(number, (number, label, nature, 0))
        by_number.setdefault(CARRY_FORWARD, (CARRY_FORWARD, "Report à nouveau", "report", 0))
        accounts = [
            {"number": n, "label": label, "nature": nature, "balance": balance / 100}
            for n, label, nature, balance in sorted(by_number.values(), key=lambda l: l[0])
        ]
        check = [
            {"number": n, "label": label, "statements": balance / 100, "entered": by_number.get(n, (0, 0, 0, 0))[3] / 100}
            for n, (label, _, balance) in statements.items()
        ]
        # De quoi expliquer un solde qui n'est pas à zéro (Seb, 10/11) : les
        # transactions bancaires des trois premiers mois (celle du même montant
        # règle sans doute le solde) et les pièces non payées d'avant la saison.
        limit = date.fromisoformat(season.start_date).replace(day=1)
        limit = date(limit.year + (limit.month + 2) // 12, (limit.month + 2) % 12 + 1, 1).isoformat()
        early = sorted(
            ({"date": l.date, "label": l.label, "amount": (l.debit - l.credit) / 100}
             for a in books.values() if isinstance(a, Account) and a.nature in ("banque", "caisse")
             for l in a.lines if l.journal != "AN" and season.start_date <= l.date < limit),
            key=lambda t: t["date"],
        )
        unpaid = self.ports.unpaid(db, member.org_id) if self.ports.unpaid else []
        unpaid_before = [
            {"title": u["title"], "date": u["date"], "amount": u["amount"], "number": u.get("number")}
            for u in unpaid if u.get("date") and u["date"] < season.start_date
        ]
        return {
            "season": season.name, "source": source, "accounts": accounts, "bankCheck": check,
            "closed": self.closing(db, member.org_id, season.id) is not None,
            "earlyTransactions": early, "unpaidBefore": unpaid_before,
        }

    def previous_opening(self, db: Session, member: Member, season: Season) -> dict:
        """« Reprendre les soldes de l'an dernier » (§8.7, Seb 10/11) : les
        soldes de clôture lus dans la Balance de la saison précédente déposée
        dans Docs, proposés à l'écran avec la vérification des 512x contre les
        relevés ; rien n'est écrit tant que le trésorier n'a pas confirmé."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        previous = self._previous(db, member.org_id, season)
        if previous is None:
            raise ValueError("Première saison : il n'y a pas de saison précédente à reprendre.")
        if self.closing(db, member.org_id, previous.id) is not None:
            raise ValueError(f"La saison {previous.name} est clôturée dans l'appli : ses soldes sont déjà reportés.")
        found = self.ports.balance_file(db, member, previous) if self.ports.balance_file else None
        if found is None:
            raise ValueError(
                f"Aucune Balance en PDF dans Docs › Financier (saison {previous.name} ou en cours) : déposez-y celle de l'an dernier, "
                "« Balance » dans son nom."
            )
        name, path = found
        lines, read_by = read_balance(path), "colonnes"
        if not lines and self.ports.balance_model is not None:
            lines, read_by = self.ports.balance_model(db, member.org_id, path, name), "lecture"
        if not lines:
            raise ValueError(f"Rien de lisible dans « {name} » : saisissez les soldes à la main d'après votre Balance.")
        statements = self._statement_opening(db, member, season)
        by_number = {n: (n, label, balance) for n, label, balance in lines}
        bank_check = [
            {"number": n, "label": label, "statements": balance / 100, "entered": by_number.get(n, (0, 0, 0))[2] / 100}
            for n, (label, _, balance) in statements.items()
        ]
        return {
            "season": season.name, "previousSeason": previous.name, "file": name, "readBy": read_by,
            "accounts": [{"number": n, "label": label, "balance": balance / 100} for n, label, balance in lines],
            "bankCheck": bank_check,
        }

    def _statement_opening(self, db: Session, member: Member, season: Season, books: dict | None = None) -> dict[str, tuple[str, str, int]]:
        """Trésorerie des relevés et de la caisse à la veille de la saison :
        {numéro: (libellé, nature, centimes)}, comme books() sans saisie."""
        books = books if books is not None else self.books(db, member, season, full=False)
        out = {}
        for a in books.values():
            if isinstance(a, Account) and a.nature in ("banque", "caisse"):
                opening = sum(l.debit - l.credit for l in a.lines if l.journal == "AN")
                out[a.number] = (a.label, a.nature, opening)
        return out

    def set_opening(self, db: Session, member: Member, season: Season, accounts: list[dict]) -> dict:
        """« Reprendre ces soldes » : les soldes de départ saisis (euros,
        positif = débiteur) ; la différence va dans 110."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        if self.closing(db, member.org_id, season.id) is not None:
            raise ValueError("Saison clôturée : rouvrez-la d'abord.")
        for old in db.scalars(select(FinOpeningBalance).where(FinOpeningBalance.org_id == member.org_id, FinOpeningBalance.season_id == season.id)):
            db.delete(old)
        for a in accounts:
            number = str(a.get("number", "")).strip()
            balance = round(float(a.get("balance", 0) or 0) * 100)
            if not number or not balance:
                continue
            db.add(FinOpeningBalance(org_id=member.org_id, season_id=season.id, number=number[:10], label=str(a.get("label", ""))[:80], balance=balance, created_by=member.person_id))
        db.commit()
        return self.opening(db, member, season)

    def close(self, db: Session, member: Member, season: Season) -> dict:
        """Clôture (§8.7) : le résultat va dans 110, les soldes des comptes de
        bilan sont reportés sur la saison suivante, la saison est verrouillée."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        if self.accounting.level(db, member.org_id) != FULL:
            raise ValueError("La clôture est en Engagement (partie double) (Comptes › ⋯ › Plan comptable).")
        if self.closing(db, member.org_id, season.id) is not None:
            raise ValueError("Saison déjà clôturée.")
        books = self.books(db, member, season)
        books.pop("_cutoff")
        result = sum(a.balance for a in books.values() if a.nature in (EXPENSE, INCOME))
        balances = {a.number: {"number": a.number, "label": a.label, "nature": a.nature, "balance": a.balance} for a in books.values() if a.nature not in (EXPENSE, INCOME)}
        carry = balances.setdefault(CARRY_FORWARD, {"number": CARRY_FORWARD, "label": "Report à nouveau", "nature": "report", "balance": 0})
        carry["balance"] += result
        db.add(
            FinClosing(
                org_id=member.org_id, season_id=season.id, start_date=date.fromisoformat(season.start_date), end_date=date.fromisoformat(season.end_date),
                result=result, balances=[b for b in sorted(balances.values(), key=lambda b: b["number"]) if b["balance"]], closed_by=member.person_id,
            )
        )
        db.commit()
        return self.closing_status(db, member.org_id, season)

    def reopen(self, db: Session, member: Member, season: Season) -> dict:
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        closing = self.closing(db, member.org_id, season.id)
        if closing is None:
            raise ValueError("Saison pas clôturée.")
        closing.reopened_by, closing.reopened_at = member.person_id, datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        return self.closing_status(db, member.org_id, season)

    def reset_season(self, db: Session, member: Member, season: Season, confirm: str, snapshot_id: int | None = None) -> dict:
        """« Repartir à zéro sur cette saison » (§8.7, Seb 10/11) : efface le
        travail du trésorier sur la saison pour la refaire (pièces, comptes
        confirmés et ventilations, justifications, écritures à la main,
        soldes de départ, explications, clôture), remet une copie mémorisée du
        plan comptable (la dernière, ou celle choisie) s'il y en a ; garde les relevés et transactions
        bancaires, la caisse. Irréversible : le nom de la saison doit être
        retapé."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        if confirm.strip() != season.name:
            raise ValueError("Tapez le nom de la saison tel quel pour confirmer.")
        start, end = date.fromisoformat(season.start_date), date.fromisoformat(season.end_date)
        operation_ids = list(
            db.scalars(
                select(FinOperation.id).join(FinAccount).where(FinAccount.org_id == member.org_id, FinOperation.date >= start, FinOperation.date <= end)
            )
        )
        lines = 0
        if operation_ids:
            for line in db.scalars(select(FinOperationAccount).where(FinOperationAccount.operation_id.in_(operation_ids))):
                db.delete(line)
                lines += 1
        for model in (FinClosing, FinOpeningBalance, FinSeasonNote, FinManualEntry, FinYearEndEntry):
            for row in db.scalars(select(model).where(model.org_id == member.org_id, model.season_id == season.id)):
                db.delete(row)
        db.commit()
        pieces = self.ports.reset_pieces(db, member, season.start_date, season.end_date, operation_ids) if self.ports.reset_pieces else 0
        chart = self.accounting.restore_chart(db, member, snapshot_id)
        return {"pieces": pieces, "lines": lines, "chart": chart}

    def closing_status(self, db: Session, org_id: int, season: Season) -> dict | None:
        closing = self.closing(db, org_id, season.id)
        if closing is None:
            return None
        return {"closedAt": closing.closed_at.isoformat(timespec="seconds"), "result": closing.result / 100}

    def provisional(self, db: Session, org_id: int, season: Season) -> bool:
        """Avant la clôture (Engagement), un document est « provisoire » (Seb,
        20/11), comme dans les logiciels du métier ; en Trésorerie il n'y a pas
        de clôture, donc pas de mention."""
        return self.accounting.level(db, org_id) == FULL and self.closing(db, org_id, season.id) is None

    def _mention(self, db: Session, org_id: int, season: Season) -> str:
        return " (provisoire)" if self.provisional(db, org_id, season) else ""

    def closing_history(self, db: Session, org_id: int, season: Season) -> list[dict]:
        """Les clôtures rouvertes de la saison (§8.7, trace gardée) : clôturée le…, rouverte le…"""
        rows = db.scalars(
            select(FinClosing).where(FinClosing.org_id == org_id, FinClosing.season_id == season.id, FinClosing.reopened_at.is_not(None)).order_by(FinClosing.closed_at)
        )
        return [{"closedAt": c.closed_at.isoformat(timespec="seconds"), "reopenedAt": c.reopened_at.isoformat(timespec="seconds")} for c in rows]

    def operation_entries(self, db: Session, member: Member, operation_id: int, day: str) -> list[dict]:
        """Les écritures générées pour une opération (fiche, §8.4) : une
        ligne par compte mouvementé."""
        season = next((s for s in self.seasons(db, member.org_id) if s.start_date <= day <= s.end_date), None)
        if season is None:
            return []
        books = self.books(db, member, season)
        books.pop("_cutoff")
        entries = []
        for a in sorted(books.values(), key=lambda a: a.number):
            for l in a.lines:
                if l.operation_id == operation_id:
                    entries.append({"date": l.date, "journal": l.journal, "account": f"{a.number} {a.label}", "label": l.label, "debit": l.debit / 100, "credit": l.credit / 100, "letter": l.letter})
        entries.sort(key=lambda e: (e["date"], e["journal"]))
        return entries

    # ----- Le bilan en parcours (financier.md §8.10) -----

    def preparation(self, db: Session, member: Member, season: Season, calendar: dict | None = None) -> dict:
        """L'état des six étapes de Préparer pour une saison : relevés complets
        (`calendar` : la grille statement_calendar de la saison), soldes de
        départ, un compte sur chaque transaction bancaire (à confirmer une par
        une quand l'appli ne propose rien, sinon regroupées par compte proposé
        pour « Valider le compte »), hors banque (pas encore), contrôles,
        documents. Rien n'est écrit."""
        if not member.keeps_accounts:
            raise PermissionError("Réservé aux trésoriers")
        # 1. Relevés.
        cells = [m for a in (calendar or {}).get("accounts", []) for m in a["months"]]
        missing = sum(m["state"] in ("missing", "before", "bank") for m in cells)
        waiting = sum(m["state"] == "waiting" for m in cells)
        statements = {"missing": missing, "waiting": waiting, "accounts": len((calendar or {}).get("accounts", [])), "ok": missing == 0}
        # 2. Soldes de départ.
        opening = self.opening(db, member, season)
        mismatches = [c for c in opening["bankCheck"] if round(c["statements"] - c["entered"], 2) != 0]
        # Au Complet, la trésorerie des relevés ne suffit pas : les soldes de l'an dernier
        # (dettes, créances, fonds) doivent être repris ou reportés (Seb, 10/11).
        to_carry = opening["source"] == "releves" and self.accounting.level(db, member.org_id) == FULL
        opening_step = {"source": opening["source"], "mismatches": len(mismatches), "toCarry": to_carry, "ok": not mismatches and not to_carry}
        # 3. Un compte sur chaque transaction bancaire.
        rows = [r for r in self.ledger(db, member)["rows"] if season.start_date <= r["date"] <= season.end_date and not r.get("transfer")]
        self.accounting.annotate(db, member.org_id, rows)
        unsure, by_account, mismatches = [], {}, []
        confirmed = self.accounting._lines(db, member.org_id)
        chart = {a.id: a for a in self.accounting.accounts(db, member.org_id)}
        for r in rows:
            if r["account"] is not None:
                # Pièce et transaction pas dans le même compte (Seb, 20/11) : le compte confirmé l'a emporté,
                # le trésorier choisit lequel garder. Une vente ou un salaire a plusieurs comptes : pas comparé.
                piece = r.get("piece") or {}
                numbers = [chart[l.account_id].number for l in confirmed.get(r["id"], [])]
                if piece.get("account") and piece.get("nature") not in ("vente", "salaire") and piece["account"] not in numbers:
                    keep = next((a for a in chart.values() if a.number == piece["account"] and a.active), None)
                    mismatches.append({
                        "id": r["id"], "date": r["date"], "label": r["label"], "amount": r["amount"],
                        "piece": {"id": piece["id"], "title": piece["title"], "account": piece["account"],
                                  "accountId": keep.id if keep else None, "accountLabel": keep.label if keep else ""},
                        "account": {k: r["account"][k] for k in ("number", "label", "split")},
                    })
                elif r["account"].get("auto"):
                    # Posé par la catégorisation automatique (Seb, 20/11) : à valider en lot avec les sûres.
                    group = by_account.setdefault(r["account"]["id"], {"account": {k: r["account"][k] for k in ("id", "number", "label")}, "operations": []})
                    group["operations"].append({
                        "id": r["id"], "date": r["date"], "label": r["label"], "amount": r["amount"], "piece": r.get("piece"),
                        "chequeDeposit": False, "reason": "Posé automatiquement", "auto": True,
                    })
                continue
            cheque = is_cheque_deposit(r["label"], r.get("details", ""))
            line = {"id": r["id"], "date": r["date"], "label": r["label"], "amount": r["amount"], "piece": r.get("piece"), "chequeDeposit": cheque}
            if r["proposal"] is None or cheque:
                # Une remise de chèques n'est jamais « sûre » : la banque ne dit
                # pas ce que payent les chèques, le trésorier la ventile.
                unsure.append(line)
            else:
                group = by_account.setdefault(r["proposal"]["id"], {"account": {k: r["proposal"][k] for k in ("id", "number", "label")}, "operations": []})
                group["operations"].append({**line, "reason": r["proposal"]["reason"]})
        sure = sorted(by_account.values(), key=lambda g: g["account"]["number"])
        classify = {
            "withoutAccount": len(unsure) + sum(len(g["operations"]) for g in sure), "unsure": unsure, "sure": sure,
            "mismatches": mismatches, "ok": not unsure and not sure and not mismatches,
        }
        # 5. Contrôles, en clair.
        fec = self.fec_check(db, member, season)
        controls = [
            {"label": "Relevés complets sur la saison", "ok": statements["ok"], "detail": "" if statements["ok"] else f"{missing} mois à importer"},
            {"label": "Soldes de départ repris et égaux aux relevés", "ok": opening_step["ok"], "detail": "" if opening_step["ok"] else "l'an dernier n'est pas repris" if to_carry else f"{len(mismatches)} compte(s) en écart"},
            {"label": "Un compte du plan sur chaque transaction bancaire", "ok": not classify["withoutAccount"], "detail": "" if not classify["withoutAccount"] else f"{classify['withoutAccount']} transaction(s) sans compte"},
            {"label": "Pièce et transaction dans le même compte", "ok": not mismatches, "detail": "" if not mismatches else f"{len(mismatches)} écart(s) à trancher"},
            {"label": "FEC juste", "ok": fec["ok"], "detail": "" if fec["ok"] else " ".join(fec["problems"])},
        ]
        # 4. Hors banque : caisse, factures non payées (401 / 467x au niveau Complet).
        level = self.accounting.level(db, member.org_id)
        cash = self.accounting.cash(db, member)
        unpaid = self.ports.unpaid(db, member.org_id) if self.ports.unpaid else []
        unpaid = [u for u in unpaid if not u.get("date") or u["date"] <= season.end_date]
        off_bank = {
            "cash": cash["balance"], "cashLines": len(cash["lines"]),
            "unpaid": unpaid, "unpaidTotal": round(sum(u["amount"] for u in unpaid), 2),
            "unpaidInBooks": level == FULL,
            "entries": self.manual_entries(db, member, season),
        }
        # 6. Comparaison avec la saison précédente, compte par compte.
        comparison = self.comparison(db, member, season)
        controls.append({
            "label": "Écarts avec la saison précédente expliqués", "ok": not comparison["unexplained"],
            "detail": "" if not comparison["unexplained"] else f"{comparison['unexplained']} compte(s) marqué(s) « ? »",
        })
        return {
            "season": {"id": season.id, "name": season.name, "startDate": season.start_date, "endDate": season.end_date},
            "level": level,
            "statements": statements,
            "opening": opening_step,
            "classify": classify,
            "offBank": off_bank,
            "controls": controls,
            "comparison": comparison,
            "closed": opening["closed"],
        }

    # ----- Écritures à la main (journal OD, §8.10 étape 4) -----

    def _manual_entries(self, db: Session, org_id: int, season: Season) -> list[FinManualEntry]:
        return list(db.scalars(
            select(FinManualEntry).where(FinManualEntry.org_id == org_id, FinManualEntry.season_id == season.id)
            .order_by(FinManualEntry.date, FinManualEntry.id)
        ))

    def manual_entries(self, db: Session, member: Member, season: Season) -> list[dict]:
        """Les écritures à la main de la saison, à l'écran (montants en euros)."""
        if not member.keeps_accounts:
            raise PermissionError("Réservé aux trésoriers")
        chart = {a.id: a for a in self.accounting.accounts(db, member.org_id)}

        def acc(account_id: int) -> dict:
            a = chart.get(account_id)
            return {"id": account_id, "number": a.number if a else "?", "label": a.label if a else ""}

        return [
            {"id": e.id, "date": e.date.isoformat(), "label": e.label, "debit": acc(e.debit_account_id), "credit": acc(e.credit_account_id), "amount": e.amount / 100}
            for e in self._manual_entries(db, member.org_id, season)
        ]

    def add_manual_entry(self, db: Session, member: Member, season: Season, data: dict) -> list[dict]:
        """Une écriture OD : date dans la saison, libellé, compte débité, compte
        crédité (deux comptes actifs du plan, ni banque ni caisse : ceux-là
        passent par les relevés et la caisse), montant positif. Niveau Complet."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        if self.accounting.level(db, member.org_id) != FULL:
            raise ValueError("Les écritures à la main sont en Engagement (partie double) (Comptes › ⋯ › Plan comptable).")
        if self.closing(db, member.org_id, season.id) is not None:
            raise ValueError("Saison clôturée : rouvrez-la d'abord.")
        try:
            day = date.fromisoformat(str(data.get("date", "")))
        except ValueError as exc:
            raise ValueError("Date invalide.") from exc
        if not (season.start_date <= day.isoformat() <= season.end_date):
            raise ValueError(f"La date doit être dans la saison {season.name}.")
        label = " ".join(str(data.get("label", "")).split())[:120]
        if not label:
            raise ValueError("Donnez un libellé à l'écriture.")
        amount = round(float(data.get("amount", 0) or 0) * 100)
        if amount <= 0:
            raise ValueError("Le montant doit être positif : le sens est donné par les comptes débité et crédité.")
        active = {a.id: a for a in self.accounting.accounts(db, member.org_id, active_only=True)}
        accounts = []
        for key in ("debitAccountId", "creditAccountId"):
            a = active.get(int(data.get(key) or 0))
            if a is None:
                raise ValueError("Compte inconnu ou inactif.")
            if a.nature in ("banque", "caisse"):
                raise ValueError("La banque et la caisse ne se saisissent pas à la main : relevés et Comptes › Caisse.")
            accounts.append(a)
        if accounts[0].id == accounts[1].id:
            raise ValueError("Le compte débité et le compte crédité doivent être différents.")
        db.add(FinManualEntry(
            org_id=member.org_id, season_id=season.id, date=day, label=label,
            debit_account_id=accounts[0].id, credit_account_id=accounts[1].id, amount=amount, created_by=member.person_id,
        ))
        db.commit()
        return self.manual_entries(db, member, season)

    def delete_manual_entry(self, db: Session, member: Member, entry_id: int) -> None:
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        entry = db.scalar(select(FinManualEntry).where(FinManualEntry.id == entry_id, FinManualEntry.org_id == member.org_id))
        if entry is None:
            raise LookupError("Écriture inconnue.")
        season = next((s for s in self.seasons(db, member.org_id) if s.id == entry.season_id), None)
        if season is not None and self.closing(db, member.org_id, season.id) is not None:
            raise ValueError("Saison clôturée : rouvrez-la d'abord.")
        db.delete(entry)
        db.commit()

    # ----- Écritures de fin d'année (§8.14, Seb 20/11) -----

    def _year_end_entries(self, db: Session, org_id: int, season_id: int | None = None) -> list[FinYearEndEntry]:
        query = select(FinYearEndEntry).where(FinYearEndEntry.org_id == org_id).order_by(FinYearEndEntry.id)
        return list(db.scalars(query if season_id is None else query.where(FinYearEndEntry.season_id == season_id)))

    def _year_end_candidates(self, db: Session, member: Member, season: Season) -> list[dict]:
        chart = {a.id: a for a in self.accounting.accounts(db, member.org_id)}
        confirmed = self.accounting._lines(db, member.org_id)
        operations = []
        for r in self.ledger(db, member)["rows"]:
            split = confirmed.get(r["id"]) or []
            a = chart.get(split[0].account_id) if len(split) == 1 else None
            if a is None or r.get("transfer") or a.nature not in (EXPENSE, INCOME):
                continue
            operations.append({
                "id": r["id"], "date": date.fromisoformat(r["date"]), "label": r["label"], "amount": round(r["amount"] * 100),
                "accountId": a.id, "number": a.number, "accountLabel": a.label, "nature": a.nature,
            })
        return year_end.candidates(
            operations, date.fromisoformat(season.start_date), date.fromisoformat(season.end_date), self.next_season_name(db, member.org_id, season),
            "706" if self.accounting.base(db, member.org_id) == GENERAL else year_end.SUBSCRIPTION_PREFIX,
        )

    def year_end(self, db: Session, member: Member, season: Season) -> dict:
        """L'écran des écritures de fin d'année : ce que l'appli propose (ou,
        une fois validés, les choix gardés), le choix conseillé et sa raison,
        l'écriture de chaque ligne, le résultat avant ces écritures."""
        if not member.keeps_accounts:
            raise PermissionError("Réservé aux trésoriers")
        if self.accounting.level(db, member.org_id) != FULL:
            raise ValueError("Les écritures de fin d'année sont en Engagement (partie double) (Comptes › ⋯ › Plan comptable).")
        start, end = date.fromisoformat(season.start_date), date.fromisoformat(season.end_date)
        stored = self._year_end_entries(db, member.org_id, season.id)
        chart = {a.id: a for a in self.accounting.accounts(db, member.org_id)}
        if stored:
            rows = [
                {"key": e.key, "kind": e.kind, "label": e.label, "text": e.text, "reason": e.reason, "date": e.date, "amount": e.amount,
                 "accountId": e.account_id, "keep": e.keep, "years": e.years}
                for e in stored
            ]
        else:
            rows = [{**c, "keep": year_end.advised(c["kind"], c["amount"]), "years": year_end.DEFAULT_YEARS if c["kind"] == year_end.DEPRECIATION else None}
                    for c in self._year_end_candidates(db, member, season)]

        def name(number: str) -> str:
            a = next((a for a in chart.values() if a.number == number), None)
            return f"{number} {a.label if a else year_end.ACCOUNTS[number][0]}"

        def entry(row: dict, years: int | None) -> dict:
            """Montant, effet sur le résultat et écriture de la ligne (pour une durée, si amortissement)."""
            account = chart.get(row["accountId"])
            mine = f"{account.number} {account.label}" if account else "?"
            if row["kind"] == year_end.DEPRECIATION:
                dotation = year_end.allowance(row["amount"], row["date"], years, start, end)
                months = min(year_end.month_index(end) - year_end.month_index(row["date"]) + 1, years * 12)
                return {
                    "amount": dotation / 100, "effect": year_end.effect(row["kind"], row["amount"], dotation) / 100,
                    "note": f"Sur {years} ans : {_eur(row['amount'] / years / 100)} par an, {_eur(dotation / 100)} cette saison ({months} mois). "
                            "L'achat sort des dépenses de la saison et passe au bilan.",
                    "lines": [
                        {"account": name(year_end.ASSET), "debit": row["amount"] / 100, "credit": 0},
                        {"account": mine, "debit": 0, "credit": row["amount"] / 100},
                        {"account": name(year_end.ALLOWANCE), "debit": dotation / 100, "credit": 0},
                        {"account": name(year_end.DEPRECIATED), "debit": 0, "credit": dotation / 100},
                    ],
                }
            other = name(year_end.COUNTERPART[row["kind"]])
            debit, credit = (other, mine) if row["kind"] == year_end.PREPAID_EXPENSE else (mine, other)
            amount = row["amount"] / 100
            return {
                "amount": amount, "effect": year_end.effect(row["kind"], row["amount"]) / 100,
                "lines": [{"account": debit, "debit": amount, "credit": 0}, {"account": credit, "debit": 0, "credit": amount}],
            }

        items = []
        for row in rows:
            item = {
                "key": row["key"], "kind": row["kind"], "title": year_end.TITLES[row["kind"]], "text": row["text"], "reason": row["reason"],
                "advised": year_end.advised(row["kind"], row["amount"]), "keep": row["keep"], "years": row["years"],
            }
            if row["kind"] == year_end.DEPRECIATION:
                item["byYears"] = {str(y): entry(row, y) for y in year_end.YEARS}
                item["purchase"] = row["amount"] / 100
            else:
                item.update(entry(row, None))
            items.append(item)
        # Le résultat sans ces écritures : celui des livres, moins ce que les choix validés y ont mis.
        books = self.books(db, member, season)
        books.pop("_cutoff")
        result = -sum(a.balance for a in books.values() if a.nature in (EXPENSE, INCOME))
        done = sum(
            year_end.effect(e.kind, e.amount, year_end.allowance(e.amount, e.date, e.years or year_end.DEFAULT_YEARS, start, end) if e.kind == year_end.DEPRECIATION else 0)
            for e in stored if e.keep
        )
        return {
            "items": items, "validated": bool(stored), "resultBefore": (result - done) / 100,
            "season": season.name, "next": self.next_season_name(db, member.org_id, season), "endDate": season.end_date,
            "closed": self.closing(db, member.org_id, season.id) is not None,
        }

    def _year_end_open(self, db: Session, member: Member, season: Season) -> None:
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        if self.accounting.level(db, member.org_id) != FULL:
            raise ValueError("Les écritures de fin d'année sont en Engagement (partie double) (Comptes › ⋯ › Plan comptable).")
        if self.closing(db, member.org_id, season.id) is not None:
            raise ValueError("Saison clôturée : rouvrez-la d'abord.")

    def set_year_end(self, db: Session, member: Member, season: Season, items: list[dict]) -> dict:
        """« Valider mes choix » : écrit le choix de chaque ligne proposée
        (celui conseillé si rien n'est dit), et crée dans le plan les comptes
        que les écritures gardées mouvementent (486, 487, 408, 2154, 28154, 6811)."""
        self._year_end_open(db, member, season)
        chosen = {str(i.get("key")): i for i in items}
        candidates = self._year_end_candidates(db, member, season)
        for e in self._year_end_entries(db, member.org_id, season.id):
            db.delete(e)
        db.flush()
        taken = {a.number for a in self.accounting.accounts(db, member.org_id)}
        for c in candidates:
            choice = chosen.get(c["key"], {})
            keep = bool(choice["keep"]) if choice.get("keep") is not None else year_end.advised(c["kind"], c["amount"])
            years = None
            if c["kind"] == year_end.DEPRECIATION:
                years = int(choice.get("years") or year_end.DEFAULT_YEARS)
                if years not in year_end.YEARS:
                    raise ValueError("Durée d'amortissement : 3, 5 ou 10 ans.")
            db.add(FinYearEndEntry(
                org_id=member.org_id, season_id=season.id, key=c["key"], kind=c["kind"], label=c["label"][:120], text=c["text"][:400], reason=c["reason"][:200],
                date=c["date"], amount=c["amount"], account_id=c["accountId"], keep=keep, years=years, created_by=member.person_id,
            ))
            for number in year_end.needed_accounts(c["kind"]) if keep else ():
                if number not in taken:
                    label, nature, heading = year_end.ACCOUNTS[number]
                    self.accounting.create_account(db, member, {"number": number, "label": label, "nature": nature, "natureLabel": heading})
                    taken.add(number)
        db.commit()
        return self.year_end(db, member, season)

    def cancel_year_end(self, db: Session, member: Member, season: Season) -> dict:
        """« Annuler » : les choix validés sont effacés, leurs écritures avec ; les propositions reviennent."""
        self._year_end_open(db, member, season)
        for e in self._year_end_entries(db, member.org_id, season.id):
            db.delete(e)
        db.commit()
        return self.year_end(db, member, season)

    # Au-delà de cet écart (en %), un compte est marqué « ? » jusqu'à son explication.
    FLAG_PCT = 30

    def comparison(self, db: Session, member: Member, season: Season) -> dict:
        """Compte par compte, la saison et la précédente (Synthèse) : montant,
        écart, % ; « ? » (flag) quand l'écart dépasse FLAG_PCT ou que le compte
        apparaît ou disparaît, tant que la trésorière ne l'a pas expliqué en
        une ligne (fin_season_notes)."""
        previous = self._previous(db, member.org_id, season)
        current = self.synthese(db, member, season)
        before = self.synthese(db, member, previous) if previous is not None else None
        notes = {n.number: n.note for n in db.scalars(select(FinSeasonNote).where(FinSeasonNote.org_id == member.org_id, FinSeasonNote.season_id == season.id))}

        def lines(synthese: dict | None, side: str) -> dict[str, dict]:
            return {l["number"]: l for group in (synthese or {}).get(side, []) for l in group["lines"]}

        out = []
        for side in ("produits", "charges"):
            now, old = lines(current, side), lines(before, side)
            for number in sorted(set(now) | set(old)):
                a, b = now.get(number, {}).get("amount", 0.0), old.get(number, {}).get("amount", 0.0)
                label = (now.get(number) or old.get(number))["label"]
                delta = round(a - b, 2)
                pct = round(delta / abs(b) * 100, 1) if b else None
                flag = before is not None and ((pct is None and abs(delta) > 0) or (pct is not None and abs(pct) > self.FLAG_PCT))
                out.append({
                    "side": side, "number": number, "label": label, "current": a, "previous": b, "delta": delta, "pct": pct,
                    "flag": flag, "note": notes.get(number, ""),
                })
        return {
            "previousSeason": previous.name if previous else None,
            "lines": out,
            "unexplained": sum(1 for l in out if l["flag"] and not l["note"]),
            "totals": {"produits": (current["totalProduits"], before["totalProduits"] if before else None),
                       "charges": (current["totalCharges"], before["totalCharges"] if before else None),
                       "result": (current["result"], before["result"] if before else None)},
        }

    def set_note(self, db: Session, member: Member, season: Season, number: str, note: str) -> dict:
        """L'explication d'un compte en une ligne ; vide = effacée."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        number, note = number.strip()[:10], " ".join(note.split())[:300]
        row = db.scalar(select(FinSeasonNote).where(FinSeasonNote.org_id == member.org_id, FinSeasonNote.season_id == season.id, FinSeasonNote.number == number))
        if not note:
            if row is not None:
                db.delete(row)
        elif row is None:
            db.add(FinSeasonNote(org_id=member.org_id, season_id=season.id, number=number, note=note, created_by=member.person_id))
        else:
            row.note, row.created_by = note, member.person_id
        db.commit()
        return self.comparison(db, member, season)

    # ----- les documents de la saison, d'après ceux de l'an dernier (§8.10, étape 6) -----

    def season_documents(self, db: Session, member: Member, season: Season) -> dict:
        """Les fichiers du Bilan financier de la saison précédente, chacun avec
        sa nature (reconnue ou corrigée) et s'il est refait, puis les documents
        de cette saison, nommés comme ceux de l'an dernier. Sans modèle :
        Synthèse, Balance, Rapport. Rien n'est rangé dans Docs."""
        level = self.accounting.level(db, member.org_id)
        available = {k for k, (_, _, needed) in KINDS.items() if level == FULL or needed == "simple"} | {RAPPORT}
        previous = self._previous(db, member.org_id, season)
        files = self.ports.previous_documents(db, member, previous) if previous is not None and self.ports.previous_documents else []
        choices = list(db.scalars(select(FinDocumentChoice).where(FinDocumentChoice.org_id == member.org_id, FinDocumentChoice.season_id == season.id)))
        by_node = {c.node_id: c for c in choices if c.node_id is not None}
        models = []
        for node_id, name, path in files:
            guess = recognize(name, path)
            choice = by_node.get(node_id)
            kind = choice.kind if choice else guess
            models.append({"nodeId": node_id, "name": name, "kind": kind, "guess": guess, "selected": choice.selected if choice else kind not in (OTHER, *ON_REQUEST)})
        documents = [
            {"kind": m["kind"], "name": m["name"] if m["kind"] == OTHER else next_name(m["name"], m["kind"]), "model": m["name"], "nodeId": m["nodeId"]}
            for m in models
            if m["selected"]
        ]
        added = [c.kind for c in choices if c.node_id is None and c.selected]
        if not files and not any(c.node_id is None for c in choices):
            added = list(BASE)
        documents += [{"kind": k, "name": default_name(k, season.name), "model": None, "nodeId": None} for k in added]
        # Le budget de la saison suivante, toujours là (Seb, 20/11) : à remplir.
        next_season = self.next_season_name(db, member.org_id, season)
        filled = db.scalar(select(FinBudgetLine.id).where(FinBudgetLine.org_id == member.org_id, FinBudgetLine.season_id == season.id)) is not None
        documents = [d for d in documents if d["kind"] != "budget"]
        documents.append({"kind": "budget", "name": f"Budget prévisionnel {next_season}.xlsx", "model": None, "nodeId": None, "filled": filled})
        order = list(LABELS)
        documents.sort(key=lambda d: order.index(d["kind"]) if d["kind"] in order else len(order))
        # Avant la clôture, le nom du fichier le dit (Seb, 20/11) ; le budget, lui, parle de la saison suivante.
        provisional = self.provisional(db, member.org_id, season)
        for d in documents:
            d["label"] = LABELS.get(d["kind"], d["kind"])
            d["available"] = d["kind"] == OTHER or d["kind"] in available
            if provisional and d["kind"] not in (OTHER, "budget"):
                d["name"] = provisional_name(d["name"])
        # Une ligne par document que l'appli sait faire (Seb, 20/11) : comme l'an
        # dernier (« same »), nouveau (« new ») ou pas produit (« none »).
        by_kind = {d["kind"]: d for d in reversed(documents)}
        rows = []
        for kind in order:
            if kind in (OTHER, "budget") or kind not in available:
                continue
            model = next((m for m in models if m["kind"] == kind), None)
            doc = by_kind.get(kind)
            if kind in ON_REQUEST and doc is None:
                continue
            new = default_name(kind, season.name)
            row = {
                "kind": kind,
                "label": LABELS[kind],
                "lastYear": model["name"] if model else None,
                "choice": "none" if doc is None else "same" if doc["nodeId"] is not None else "new",
                "name": doc["name"] if doc else provisional_name(new) if provisional else new,
                # Présentation de l'an dernier reprise (tableau Excel) : prête ou à préparer, et ce qui reste à vérifier.
                "layout": None,
            }
            if row["choice"] == "same" and self._layout_possible(kind, doc["model"]):
                template = self._template(db, member.org_id, doc["nodeId"])
                row["layout"] = {"ready": template is not None, "warnings": json.loads(template.warnings) if template else []}
            rows.append(row)
        produced = {d["kind"] for d in documents}
        return {
            "level": level,
            "previousSeason": previous.name if previous is not None else None,
            "models": models,
            "documents": documents,
            "rows": rows,
            "provisional": provisional,
            "addable": [k for k in ON_REQUEST if k in available and k not in produced],
            "labels": LABELS,
            "fecCheck": self.fec_check(db, member, season) if "fec" in produced else None,
            "closing": self.closing_status(db, member.org_id, season),
            "closingHistory": self.closing_history(db, member.org_id, season),
        }

    def set_document_choices(self, db: Session, member: Member, season: Season, items: list[dict]) -> dict:
        """Les cases et natures choisies (fichiers de l'an dernier, documents ajoutés)."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        for old in db.scalars(select(FinDocumentChoice).where(FinDocumentChoice.org_id == member.org_id, FinDocumentChoice.season_id == season.id)):
            db.delete(old)
        for item in items:
            kind = str(item.get("kind") or "")
            if kind not in LABELS:
                raise ValueError(f"Nature de document inconnue : {kind}")
            node_id = item.get("nodeId")
            db.add(FinDocumentChoice(
                org_id=member.org_id, season_id=season.id, node_id=int(node_id) if node_id is not None else None,
                name=str(item.get("name") or "")[:255], kind=kind, selected=bool(item.get("selected", True)),
            ))
        db.commit()
        return self.season_documents(db, member, season)

    def deposit(self, db: Session, member: Member, season: Season, extra: list[tuple[str, bytes]] = ()) -> dict:
        """« Déposer les documents dans Docs » (étape 7, Seb 13/11) : la trésorière
        range elle-même, après la clôture, les documents cochés de la saison
        (figés tels qu'au jour du dépôt) ; `extra` : le Rapport financier rédigé.
        Un fichier du même nom devient une nouvelle version."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        if self.closing_status(db, member.org_id, season) is None:
            raise ValueError("Clôturez d'abord la saison.")
        if self.ports.deposit is None:
            raise LookupError("Le dépôt dans Docs n'est pas branché.")
        files = [
            self.season_file(db, member, season, d["kind"], d["name"])[:2][::-1]
            for d in self.season_documents(db, member, season)["documents"]
            if d["kind"] in KINDS and d["available"] and d.get("filled", True)
        ]
        files += list(extra)
        if not files:
            raise ValueError("Aucun document à déposer.")
        place = self.ports.deposit(db, member, season, files)
        return {"count": len(files), "place": place, "names": [name for name, _ in files]}

    def season_file(self, db: Session, member: Member, season: Season, kind: str, name: str | None = None) -> tuple[bytes, str, str]:
        """Un document de la saison, produit sans le ranger dans Docs (Seb 10/11).
        « Comme l'an dernier » sur un tableau Excel : avec sa présentation (Seb, 20/11)."""
        if kind not in KINDS:
            raise ValueError("Document inconnu")
        name = (name or "").strip().replace("/", "-")[:200]
        laid_out = self._laid_out(db, member, season, kind)
        if laid_out is not None:
            content, default = laid_out, f"{KINDS[kind][0]} {season.name}.xlsx"
            media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            content, default, media = self._build(db, member, season, kind)
        return content, name if name.lower().endswith("." + default.rsplit(".", 1)[-1]) else default, media

    # ----- présentation de l'an dernier (Seb, 20/11) -----

    # Pour l'instant le Compte de résultat seulement, sur un tableur.
    def _layout_possible(self, kind: str, model_name: str | None) -> bool:
        return kind == "synthese" and self.ports.presentation is not None and Path(model_name or "").suffix.lower() in (".xls", ".xlsx", ".xlsm", ".ods")

    @staticmethod
    def _template(db: Session, org_id: int, node_id: int) -> FinDocumentTemplate | None:
        return db.scalar(select(FinDocumentTemplate).where(FinDocumentTemplate.org_id == org_id, FinDocumentTemplate.node_id == node_id))

    def _model_file(self, db: Session, member: Member, season: Season, kind: str) -> tuple[int, str, Path] | None:
        """Le fichier de l'an dernier choisi « Comme l'an dernier » pour ce document."""
        doc = next((d for d in self.season_documents(db, member, season)["documents"] if d["kind"] == kind and d["nodeId"] is not None), None)
        if doc is None or not self._layout_possible(kind, doc["model"]):
            return None
        previous = self._previous(db, member.org_id, season)
        return next((f for f in self.ports.previous_documents(db, member, previous) if f[0] == doc["nodeId"]), None)

    def _laid_out(self, db: Session, member: Member, season: Season, kind: str) -> bytes | None:
        """Le document dans le fichier de l'an dernier : le repérage des cases
        est fait par le modèle la première fois, puis gardé ; les montants sont
        toujours posés par l'appli. None : présentation de l'appli."""
        found = self._model_file(db, member, season, kind)
        if found is None:
            return None
        node_id, model_name, path = found
        xlsx = presentation.to_xlsx(path, model_name)
        if xlsx is None:
            return None
        fees = self.ports.fees(db, member.org_id, season.start_date, season.end_date) if self.ports.fees else []
        available = presentation.figures(self.synthese(db, member, season), fees)
        template = self._template(db, member.org_id, node_id)
        if template is None:
            mapping, cost = self.ports.presentation(db, member.org_id, xlsx, model_name, available)
            template = FinDocumentTemplate(org_id=member.org_id, node_id=node_id, kind=kind, mapping=json.dumps(mapping, ensure_ascii=False), cost_usd=cost)
            db.add(template)
        content, warnings = presentation.fill(xlsx, json.loads(template.mapping), available)
        template.warnings = json.dumps(warnings, ensure_ascii=False)
        db.commit()
        return content

    def reset_layout(self, db: Session, member: Member, season: Season, kind: str) -> dict:
        """« Refaire la présentation » : le repérage est oublié, le prochain « Produire » le refait."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        found = self._model_file(db, member, season, kind)
        template = self._template(db, member.org_id, found[0]) if found else None
        if template is not None:
            db.delete(template)
            db.commit()
        return self.season_documents(db, member, season)

    def notes(self, db: Session, org_id: int, season: Season) -> dict[str, str]:
        """Les explications de la trésorière sur la saison : {numéro: note}."""
        return {n.number: n.note for n in db.scalars(select(FinSeasonNote).where(FinSeasonNote.org_id == org_id, FinSeasonNote.season_id == season.id))}

    # ----- Synthèse -----

    def synthese(self, db: Session, member: Member, season: Season) -> dict:
        """La Synthèse à l'écran (forme du modèle Excel) : charges et produits
        par classe, totaux, résultat, trésorerie, fournisseurs à payer, un
        bloc par événement."""
        books = self.books(db, member, season)
        cutoff = books.pop("_cutoff")
        accounts = [a for a in books.values() if a.nature in (EXPENSE, INCOME)]

        def grouped(nature: str) -> list[dict]:
            classes: dict[str, list] = defaultdict(list)
            for a in sorted(accounts, key=lambda a: a.number):
                if a.nature == nature:
                    amount = a.balance if nature == EXPENSE else -a.balance
                    if amount:
                        classes[a.number[:2]].append({"number": a.number, "label": a.label, "amount": amount / 100})
            return [
                {"code": code, "label": CLASS_LABELS.get(code, "Autres"), "lines": lines, "total": round(sum(l["amount"] for l in lines), 2)}
                for code, lines in sorted(classes.items())
            ]

        charges, produits = grouped(EXPENSE), grouped(INCOME)
        total_charges = round(sum(c["total"] for c in charges), 2)
        total_produits = round(sum(p["total"] for p in produits), 2)
        treasury = [
            {"label": a.label, "amount": a.balance / 100} for a in sorted(books.values(), key=lambda a: a.number) if a.nature in ("banque", "caisse")
        ]
        unpaid = self.ports.unpaid(db, member.org_id) if self.ports.unpaid else []
        events: dict[str, dict] = {}
        for a in accounts:
            if a.event:
                e = events.setdefault(a.event, {"event": a.event, "resources": 0.0, "cost": 0.0})
                if a.nature == INCOME:
                    e["resources"] += -a.balance / 100
                else:
                    e["cost"] += a.balance / 100
        for e in events.values():
            e["profit"] = round(e["resources"] - e["cost"], 2)
        return {
            "season": season.name,
            "start": season.start_date,
            "end": season.end_date,
            "cutoff": cutoff,
            "charges": charges,
            "produits": produits,
            "totalCharges": total_charges,
            "totalProduits": total_produits,
            "result": round(total_produits - total_charges, 2),
            "treasury": treasury,
            "treasuryTotal": round(sum(t["amount"] for t in treasury), 2),
            "unpaid": unpaid,
            "unpaidTotal": round(sum(u["amount"] for u in unpaid), 2),
            "events": sorted(events.values(), key=lambda e: e["event"]),
            "unclassified": round(sum(a.balance for a in accounts if a.number == UNCLASSIFIED[EXPENSE][0]) / 100
                                  - sum(a.balance for a in accounts if a.number == UNCLASSIFIED[INCOME][0]) / 100, 2),
        }

    def synthese_xlsx(self, synthese: dict, org_name: str) -> bytes:
        bold = Font(bold=True)
        head = PatternFill("solid", fgColor="E9E3F5")
        money = '#,##0.00 "€";-#,##0.00 "€";""'
        wb = Workbook()
        ws = wb.active
        ws.title = "Synthèse"
        ws.append([f"{org_name} — Synthèse Dépenses-Recettes {synthese['season']}"])
        ws["A1"].font = Font(bold=True, size=14)
        ws.append([f"Du {_fr(synthese['start'])} au {_fr(synthese['cutoff'])}"])
        ws.append([])

        def block(title: str, groups: list[dict], total_label: str, total: float) -> None:
            ws.append([title])
            ws.cell(ws.max_row, 1).font, ws.cell(ws.max_row, 1).fill = bold, head
            for g in groups:
                ws.append([f"{g['code']} · {g['label']}"])
                ws.cell(ws.max_row, 1).font = bold
                for line in g["lines"]:
                    ws.append([f"{line['number']} {line['label']}", line["amount"]])
                    ws.cell(ws.max_row, 2).number_format = money
            ws.append([total_label, total])
            ws.cell(ws.max_row, 1).font = ws.cell(ws.max_row, 2).font = bold
            ws.cell(ws.max_row, 2).number_format = money
            ws.append([])

        block("CHARGES", synthese["charges"], "Total des charges", synthese["totalCharges"])
        block("PRODUITS", synthese["produits"], "Total des produits", synthese["totalProduits"])
        ws.append(["Déficit" if synthese["result"] < 0 else "Excédent", synthese["result"]])
        ws.cell(ws.max_row, 1).font = ws.cell(ws.max_row, 2).font = bold
        ws.cell(ws.max_row, 2).number_format = money
        ws.append([])
        ws.append([f"Trésorerie au {_fr(synthese['cutoff'])}"])
        ws.cell(ws.max_row, 1).font, ws.cell(ws.max_row, 1).fill = bold, head
        for t in synthese["treasury"]:
            ws.append([t["label"], t["amount"]])
            ws.cell(ws.max_row, 2).number_format = money
        ws.append(["Solde de trésorerie", synthese["treasuryTotal"]])
        ws.cell(ws.max_row, 1).font = ws.cell(ws.max_row, 2).font = bold
        ws.cell(ws.max_row, 2).number_format = money
        ws.append(["Fournisseurs à payer", synthese["unpaidTotal"]])
        ws.cell(ws.max_row, 2).number_format = money
        for e in synthese["events"]:
            ws.append([])
            ws.append([e["event"].capitalize()])
            ws.cell(ws.max_row, 1).font, ws.cell(ws.max_row, 1).fill = bold, head
            for label, key in (("Ressources", "resources"), ("Coût", "cost"), ("Bénéfice", "profit")):
                ws.append([f"{label} : {e['event']}", e[key]])
                ws.cell(ws.max_row, 2).number_format = money
        ws.column_dimensions["A"].width = 44
        ws.column_dimensions["B"].width = 16
        buffer = io.BytesIO()
        wb.save(buffer)
        return buffer.getvalue()

    # ----- Balance et Grand livre -----

    def _period(self, db: Session, member: Member, season: Season, start: str | None, end: str | None) -> tuple[list[Account], str, str, str]:
        """Les comptes de la saison réduits aux lignes de la période (bornée à
        la saison), la période, et le dernier jour connu des comptes en banque."""
        books = self.books(db, member, season)
        cutoff = books.pop("_cutoff")
        start = max(start or season.start_date, season.start_date)
        end = min(end or season.end_date, season.end_date)
        accounts = []
        for a in sorted(books.values(), key=lambda a: a.number):
            lines = [l for l in a.lines if start <= l.date <= end]
            if lines:
                accounts.append(Account(a.number, a.label, a.nature, a.event, lines))
        return accounts, start, end, cutoff

    def balance(self, db: Session, member: Member, season: Season, start: str | None = None, end: str | None = None) -> dict:
        """La Balance à l'écran (Comptes › ⋯ › Balance, §8.6) : recalculée à
        chaque ouverture, compte par compte avec ses écritures. Montants en euros."""
        accounts, start, end, cutoff = self._period(db, member, season, start, end)
        return {
            "seasonId": season.id,
            "seasonName": season.name,
            "start": start,
            "end": end,
            "knownUntil": cutoff,
            "closed": self.closing(db, member.org_id, season.id) is not None,
            "openingMissing": self.opening_missing(db, member, season),
            "accounts": [
                {
                    "number": a.number,
                    "label": a.label,
                    "debit": a.debit / 100,
                    "credit": a.credit / 100,
                    "lines": [
                        {"date": l.date, "journal": l.journal, "label": l.label, "piece": l.piece, "debit": l.debit / 100, "credit": l.credit / 100, "letter": l.letter, "pieceId": l.piece_id}
                        for l in a.lines
                    ],
                }
                for a in accounts
            ],
        }

    def income_statement(self, db: Session, member: Member, season: Season, start: str | None = None, end: str | None = None) -> dict:
        """Comptes › Compte de résultat (Seb, 20/11) : charges (classe 6) et
        produits (classe 7) de la période, par classe et par compte, à côté de
        la saison d'avant sur la même période (comme les logiciels du métier :
        N et N-1). En cours de saison, la période s'arrête au dernier jour
        connu des banques, et la saison d'avant est prise aux mêmes dates un
        an plus tôt. Montants en euros."""
        accounts, start, end, cutoff = self._period(db, member, season, start, end)
        end = min(end, max(cutoff, start)) if cutoff else end
        current = {a.number: a for a in accounts if a.number[:1] in "67"}
        previous_season = next(
            (s for s in sorted(self.seasons(db, member.org_id), key=lambda s: s.start_date, reverse=True) if s.end_date < season.start_date),
            None,
        )
        before: dict[str, Account] = {}
        previous = None
        if previous_season is not None:
            p_start = max(_year_before(start), previous_season.start_date)
            p_end = previous_season.end_date if end == season.end_date else min(_year_before(end), previous_season.end_date)
            p_accounts, p_start, p_end, _ = self._period(db, member, previous_season, p_start, p_end)
            before = {a.number: a for a in p_accounts if a.number[:1] in "67"}
            previous = {"seasonName": previous_season.name, "start": p_start, "end": p_end}

        def amount(a: Account | None, sign: int) -> int:
            return 0 if a is None else sign * a.balance

        def section(cls: str, sign: int) -> dict:
            numbers = sorted(n for n in set(current) | set(before) if n[0] == cls)
            groups = []
            for code in sorted({n[:2] for n in numbers}):
                rows = [
                    {
                        "number": n, "label": (current.get(n) or before[n]).label,
                        "amount": amount(current.get(n), sign) / 100,
                        "previous": amount(before.get(n), sign) / 100 if previous else None,
                    }
                    for n in numbers if n[:2] == code
                ]
                groups.append({
                    "code": code, "label": CLASS_LABELS.get(code, "Autres"), "accounts": rows,
                    "total": round(sum(r["amount"] for r in rows), 2),
                    "previousTotal": round(sum(r["previous"] for r in rows), 2) if previous else None,
                })
            return {
                "groups": groups,
                "total": round(sum(g["total"] for g in groups), 2),
                "previousTotal": round(sum(g["previousTotal"] for g in groups), 2) if previous else None,
            }

        charges, produits = section("6", 1), section("7", -1)
        return {
            "seasonId": season.id, "seasonName": season.name, "start": start, "end": end,
            "full": end == season.end_date, "previous": previous,
            "charges": charges, "produits": produits,
            "result": round(produits["total"] - charges["total"], 2),
            "previousResult": round(produits["previousTotal"] - charges["previousTotal"], 2) if previous else None,
        }

    def balance_season(self, db: Session, org_id: int) -> Season | None:
        """La saison sur laquelle s'ouvre la Balance : la dernière saison
        terminée si elle n'est pas clôturée (celle dont on prépare le bilan),
        sinon la saison en cours. Les vieilles saisons jamais clôturées
        (créées par l'import des relevés) ne comptent pas."""
        today = date.today().isoformat()
        seasons = sorted(self.seasons(db, org_id), key=lambda s: s.start_date)
        ended = [s for s in seasons if s.end_date < today]
        if ended and self.closing(db, org_id, ended[-1].id) is None:
            return ended[-1]
        return next((s for s in seasons if s.current), seasons[-1] if seasons else None)

    def balance_pdf(self, db: Session, member: Member, season: Season, org_name: str, start: str | None = None, end: str | None = None) -> bytes:
        """La Balance au format comptable standard (celui des logiciels de
        la trésorière, §8.6) : Total Période débit / crédit, Solde Période
        débit / crédit, totaux des comptes de Bilan (classes 1 à 5), de
        Résultat (6 et 7) et de la Balance."""
        accounts, start, end, cutoff = self._period(db, member, season, start, end)
        cutoff = min(end, cutoff)
        e = html.escape
        rows = []
        for a in accounts:
            sd, sc = max(a.balance, 0), max(-a.balance, 0)
            rows.append(f"<tr><td>{e(a.number)}</td><td class='l'>{e(a.label)}</td><td>{_c(a.debit)}</td><td>{_c(a.credit)}</td><td>{_c(sd)}</td><td>{_c(sc)}</td></tr>")

        def total(label: str, group: list) -> str:
            d, c = sum(a.debit for a in group), sum(a.credit for a in group)
            net = d - c
            return f"<tr class='total'><td></td><td class='l'>{label}</td><td>{_c(d)}</td><td>{_c(c)}</td><td>{_c(max(net, 0))}</td><td>{_c(max(-net, 0))}</td></tr>"

        bilan = [a for a in accounts if a.number[:1] in "12345"]
        resultat = [a for a in accounts if a.number[:1] in "67"]
        grand = (
            f"<tr class='total grand'><td></td><td class='l'>Total de la Balance</td><td>{_c(sum(a.debit for a in accounts))}</td><td>{_c(sum(a.credit for a in accounts))}</td>"
            f"<td>{_c(sum(max(a.balance, 0) for a in accounts))}</td><td>{_c(sum(max(-a.balance, 0) for a in accounts))}</td></tr>"
        )
        body = (
            self._report_header(org_name, f"Balance {season.name}{self._mention(db, member.org_id, season)}", start, cutoff, accounts)
            + "<table><tr><th rowspan='2'>N° Compte</th><th rowspan='2' class='l'>Intitulé</th><th colspan='2' class='c'>Total Période</th><th colspan='2' class='c'>Solde Période</th></tr>"
            "<tr><th>Débit</th><th>Crédit</th><th>Débit</th><th>Crédit</th></tr>"
            + "".join(rows)
            + total("Total des comptes de Bilan", bilan)
            + total("Total des comptes de Résultat", resultat)
            + grand
            + "</table>"
        )
        return html_to_pdf(body, _CSS + _REPORT_CSS)

    @staticmethod
    def _report_header(org_name: str, title: str, start: str, end: str, accounts: list) -> str:
        """En-tête des états comptables (Grand livre, Balance) : nom de
        l'association, édition du, titre, période, devise, comptes de … à …"""
        e = html.escape
        numbers = [a.number for a in accounts]
        span = f"Comptes {e(min(numbers))} à {e(max(numbers))}" if numbers else "Aucun compte"
        return (
            f"<table class='bandeau'><tr><td class='org'>{e(org_name)}</td><td class='edition'>Édition du {datetime.now():%d/%m/%Y à %H:%M}</td></tr></table>"
            f"<h1 class='titre'>{e(title)}<br><span class='periode'>Du {_fr(start)} au {_fr(end)}</span></h1>"
            f"<table class='ligne'><tr><td>{span}</td><td class='edition'>Devise : EUR</td></tr></table>"
        )

    # ----- Bilan actif / passif -----

    def bilan(self, db: Session, member: Member, season: Season) -> dict:
        """Le bilan au dernier jour de la saison (PCA 2018, forme simplifiée des
        petites associations) : à l'actif ce qu'on a (créances, banque, caisse),
        au passif ce qu'on doit et les fonds propres (report à nouveau, résultat
        de la saison). Depuis les soldes des comptes de bilan de `books()` : un
        solde débiteur va à l'actif, un solde créditeur au passif ; le résultat
        de la saison (comptes 6 et 7) est porté aux fonds associatifs, ce qui
        équilibre les deux colonnes. Montants en centimes."""
        books = self.books(db, member, season)
        cutoff = books.pop("_cutoff")
        actif = {"immobilisations": [], "creances": [], "tresorerie": []}
        passif = {"fonds": [], "dettes": []}
        result = -sum(a.balance for a in books.values() if a.nature in (EXPENSE, INCOME))  # excédent positif
        for a in sorted(books.values(), key=lambda a: a.number):
            if a.nature in (EXPENSE, INCOME) or not a.balance:
                continue
            line = {"number": a.number, "label": a.label, "amount": abs(a.balance)}
            if a.number.startswith("1"):
                passif["fonds"].append({**line, "amount": -a.balance})  # créditeur = positif ; un report débiteur se lit en négatif
            elif a.number.startswith("2"):
                actif["immobilisations"].append({**line, "amount": a.balance})  # un amortissement (28) se lit en négatif
            elif a.balance > 0:
                actif["tresorerie" if a.number.startswith("5") else "creances"].append(line)
            else:
                passif["dettes"].append(line)
        passif["fonds"].append({"number": "", "label": "Résultat de la saison" + (" (déficit)" if result < 0 else ""), "amount": result})
        total_actif = sum(l["amount"] for g in actif.values() for l in g)
        total_passif = sum(l["amount"] for g in passif.values() for l in g)
        return {"cutoff": cutoff, "actif": actif, "passif": passif, "result": result, "totalActif": total_actif, "totalPassif": total_passif}

    def bilan_pdf(self, db: Session, member: Member, season: Season, org_name: str) -> bytes:
        b = self.bilan(db, member, season)
        e = html.escape

        def bloc(title: str, lines: list[dict]) -> str:
            rows = "".join(f"<tr><td class='l'>{e(l['number'])} {e(l['label'])}</td><td>{_signed(l['amount'])}</td></tr>" for l in lines)
            total = sum(l["amount"] for l in lines)
            return f"<tr class='sous'><td class='l'>{e(title)}</td><td>{_signed(total)}</td></tr>{rows}"

        actif = (bloc("Immobilisations", b["actif"]["immobilisations"]) if b["actif"]["immobilisations"] else "") + bloc("Créances", b["actif"]["creances"]) + bloc("Trésorerie", b["actif"]["tresorerie"])
        passif = bloc("Fonds associatifs", b["passif"]["fonds"]) + bloc("Dettes", b["passif"]["dettes"])
        ecart = b["totalActif"] - b["totalPassif"]
        body = (
            f"<h1>{e(org_name)} — Bilan {e(season.name)}{self._mention(db, member.org_id, season)}</h1>"
            f"<p class='muted'>Au {_fr(b['cutoff'])}. Ce que l'association possède (actif) et ce qu'elle doit, y compris à elle-même (passif).</p>"
            "<div class='cols'>"
            f"<table><tr><th class='l'>Actif</th><th></th></tr>{actif}<tr class='total'><td class='l'>Total actif</td><td>{_signed(b['totalActif'])}</td></tr></table>"
            f"<table><tr><th class='l'>Passif</th><th></th></tr>{passif}<tr class='total'><td class='l'>Total passif</td><td>{_signed(b['totalPassif'])}</td></tr></table>"
            "</div>"
            + (f"<p class='muted'>Écart actif − passif : {_signed(ecart)} (une ligne de banque sans compte, ou des soldes de départ incomplets).</p>" if ecart else "")
        )
        return html_to_pdf(body, _CSS + " th.l, td.l { text-align: left; } .cols { display: flex; gap: 24px; align-items: flex-start; } .cols table { flex: 1; } tr.sous td { font-weight: bold; padding-top: 10px; }")

    def grand_livre_pdf(self, db: Session, member: Member, season: Season, org_name: str) -> bytes:
        """Le Grand livre au format comptable standard (§8.6) : un bloc par
        compte, Type / Date / Journal / Pièce / Libellé / Lettre / Débit /
        Crédit / Solde, « Total pour le compte », « Total du Grand-Livre »."""
        books = self.books(db, member, season)
        cutoff = books.pop("_cutoff")
        e = html.escape
        accounts = sorted(books.values(), key=lambda a: a.number)
        # Colonne Type : le cadenas = écriture validée, ce que la clôture de
        # la saison fait de toutes ses écritures (§8.7).
        closing = self.closing(db, member.org_id, season.id)
        kind = _PADLOCK if closing is not None else ""
        parts = [self._report_header(org_name, f"Grand livre {season.name}{self._mention(db, member.org_id, season)}", season.start_date, cutoff, accounts)]
        parts.append("<p class='muted'>Journaux : AN à-nouveaux, BQn banque, CA caisse, AC achats, HO honoraires, NF notes de frais, OD écritures à la main.</p>")
        if closing is not None:
            parts.append(f"<p class='muted'>{_PADLOCK} Écritures validées par la clôture du {closing.closed_at:%d/%m/%Y} : elles ne changent plus.</p>")
        # Mêmes largeurs de colonnes d'un compte à l'autre.
        cols = "<colgroup><col style='width:4%'><col style='width:9%'><col style='width:7%'><col style='width:12%'><col style='width:35%'><col style='width:6%'><col style='width:9%'><col style='width:9%'><col style='width:9%'></colgroup>"
        head = "<tr><th>Type</th><th>Date</th><th>Journal</th><th class='l'>Pièce</th><th class='l'>Libellé</th><th>Lettre</th><th>Débit</th><th>Crédit</th><th>Solde</th></tr>"
        total_d = total_c = 0
        for a in accounts:
            running = 0
            lines = []
            for l in a.lines:
                running += l.debit - l.credit
                lines.append(
                    f"<tr><td>{kind}</td><td>{_fr(l.date)}</td><td>{e(l.journal)}</td><td class='l'>{e(l.piece)}</td><td class='l'>{e(l.label)}</td><td>{e(l.letter)}</td>"
                    f"<td>{_c(l.debit)}</td><td>{_c(l.credit)}</td><td>{_signed(running)}</td></tr>"
                )
            total_d, total_c = total_d + a.debit, total_c + a.credit
            parts.append(
                f"<table class='small compte'>{cols}<tr class='compte'><th colspan='9' class='l'>{e(a.number)}&nbsp;&nbsp;&nbsp;{e(a.label)}</th></tr>"
                + head
                + "".join(lines)
                + f"<tr class='total'><td></td><td></td><td></td><td></td><td class='l'>Total pour le compte {e(a.number)}</td><td></td><td>{_c(a.debit)}</td><td>{_c(a.credit)}</td><td>{_signed(a.balance)}</td></tr></table>"
            )
        parts.append(
            f"<table class='small compte'>{cols}<tr class='total grand'><td colspan='6' class='l'>Total du Grand-Livre</td><td>{_c(total_d)}</td><td>{_c(total_c)}</td><td>{_signed(total_d - total_c)}</td></tr></table>"
        )
        return html_to_pdf("".join(parts), _CSS + _REPORT_CSS)

    # ----- Budget prévisionnel de la saison suivante (§8.10, étape 6) -----

    def next_season_name(self, db: Session, org_id: int, season: Season) -> str:
        """Le nom de la saison suivante : celle qui existe, sinon les années
        avancées d'un an (« 2025-2026 » → « 2026-2027 »)."""
        after = sorted((s for s in self.seasons(db, org_id) if s.start_date > season.end_date), key=lambda s: s.start_date)
        if after:
            return after[0].name
        return re.sub(r"\d{4}", lambda m: str(int(m.group()) + 1), season.name) if re.search(r"\d{4}", season.name) else f"après {season.name}"

    def budget(self, db: Session, member: Member, season: Season) -> dict:
        """Le budget prévisionnel de la saison suivante, préparé avec le bilan
        de `season` (Seb, 20/11) : une ligne par compte de charges et de
        produits actif (sans « à classer »), le réalisé de la saison en face
        (euros, positif), le prévu tapé ; totaux et résultat prévu calculés.
        L'appli ne décide d'aucun chiffre."""
        books = self.books(db, member, season)
        books.pop("_cutoff")
        realised = {
            a.number: (a.label, a.nature, a.balance if a.nature == EXPENSE else -a.balance)
            for a in books.values() if a.nature in (EXPENSE, INCOME)
        }
        for a in self.accounting.accounts(db, member.org_id, active_only=True):
            if a.nature in (EXPENSE, INCOME):
                realised.setdefault(a.number, (a.label, a.nature, 0))
        skip = {n for n, _ in UNCLASSIFIED.values()}
        planned = {
            l.number: l.amount
            for l in db.scalars(select(FinBudgetLine).where(FinBudgetLine.org_id == member.org_id, FinBudgetLine.season_id == season.id))
        }

        def side(nature: str) -> dict:
            lines = [
                {"number": n, "label": label, "realised": amount / 100, "planned": planned[n] / 100 if n in planned else None}
                for n, (label, nat, amount) in sorted(realised.items()) if nat == nature and n not in skip
            ]
            return {
                "lines": lines,
                "realised": round(sum(l["realised"] for l in lines), 2),
                "planned": round(sum(l["planned"] or 0 for l in lines), 2),
            }

        charges, produits = side(EXPENSE), side(INCOME)
        return {
            "seasonId": season.id, "seasonName": season.name, "nextName": self.next_season_name(db, member.org_id, season),
            "charges": charges, "produits": produits,
            "result": round(produits["planned"] - charges["planned"], 2),
            "realisedResult": round(produits["realised"] - charges["realised"], 2),
            "filled": bool(planned),
        }

    def set_budget(self, db: Session, member: Member, season: Season, lines: dict[str, float | None]) -> dict:
        """Les montants prévus tapés ({numéro: euros}, vide = effacé)."""
        if not member.is_treasurer:
            raise PermissionError("Réservé au trésorier")
        rows = {
            l.number: l
            for l in db.scalars(select(FinBudgetLine).where(FinBudgetLine.org_id == member.org_id, FinBudgetLine.season_id == season.id))
        }
        for number, euros in lines.items():
            number = str(number).strip()[:10]
            row = rows.get(number)
            if euros is None or euros == "":
                if row is not None:
                    db.delete(row)
                continue
            amount = round(float(euros) * 100)
            if amount < 0:
                raise ValueError("Un montant prévu est positif.")
            if row is None:
                db.add(FinBudgetLine(org_id=member.org_id, season_id=season.id, number=number, amount=amount, updated_by=member.person_id))
            else:
                row.amount, row.updated_by, row.updated_at = amount, member.person_id, datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        return self.budget(db, member, season)

    def take_realised(self, db: Session, member: Member, season: Season) -> dict:
        """« Reprendre le réalisé » : chaque ligne prend le chiffre de la saison, à corriger ensuite."""
        current = self.budget(db, member, season)
        return self.set_budget(
            db, member, season, {l["number"]: l["realised"] for side in ("charges", "produits") for l in current[side]["lines"]}
        )

    def budget_xlsx(self, budget: dict, org_name: str) -> bytes:
        """Le budget prévisionnel pour l'AG : Compte, Réalisé N, Prévu N+1."""
        wb = Workbook()
        ws = wb.active
        ws.title = "Budget prévisionnel"
        bold, money = Font(bold=True), '#,##0.00 €'
        ws.append([f"{org_name} — Budget prévisionnel {budget['nextName']}".strip(" —")])
        ws.cell(1, 1).font = Font(bold=True, size=14)
        ws.append([])
        ws.append(["Compte", "Libellé", f"Réalisé {budget['seasonName']}", f"Prévu {budget['nextName']}"])
        for c in ws[ws.max_row]:
            c.font = bold
        for title, key in (("Charges", "charges"), ("Produits", "produits")):
            ws.append([title])
            ws.cell(ws.max_row, 1).font = bold
            for l in budget[key]["lines"]:
                ws.append([l["number"], l["label"], l["realised"], l["planned"] or 0])
            ws.append(["", f"Total des {title.lower()}", budget[key]["realised"], budget[key]["planned"]])
            for c in ws[ws.max_row]:
                c.font = bold
        ws.append([])
        ws.append(["", "Résultat", budget["realisedResult"], budget["result"]])
        for c in ws[ws.max_row]:
            c.font = bold
        for row in ws.iter_rows(min_row=4, min_col=3, max_col=4):
            for c in row:
                c.number_format = money
        ws.column_dimensions["A"].width = 10
        ws.column_dimensions["B"].width = 40
        ws.column_dimensions["C"].width = 18
        ws.column_dimensions["D"].width = 18
        buffer = io.BytesIO()
        wb.save(buffer)
        return buffer.getvalue()

    # ----- Honoraires par professeur -----

    def fees_xlsx(self, db: Session, member: Member, season: Season, org_name: str) -> bytes:
        fees = self.ports.fees(db, member.org_id, season.start_date, season.end_date) if self.ports.fees else []
        months = sorted({f["month"] for f in fees})
        by_person: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for f in fees:
            by_person[f["person"]][f["month"]] += f["amount"]
        bold = Font(bold=True)
        money = '#,##0.00 "€";-#,##0.00 "€";""'
        wb = Workbook()
        ws = wb.active
        ws.title = "Honoraires"
        ws.append([f"{org_name} — Honoraires par professeur {season.name} (DAS-2)"])
        ws["A1"].font = Font(bold=True, size=14)
        ws.append(["Professeur", *months, "Total"])
        for cell in ws[2]:
            cell.font = bold
        for person in sorted(by_person):
            amounts = [by_person[person].get(m, 0.0) for m in months]
            ws.append([person, *amounts, round(sum(amounts), 2)])
            for col in range(2, len(months) + 3):
                ws.cell(ws.max_row, col).number_format = money
        ws.append(["Total", *[round(sum(by_person[p].get(m, 0.0) for p in by_person), 2) for m in months], round(sum(f["amount"] for f in fees), 2)])
        for cell in ws[ws.max_row]:
            cell.font = bold
        for col in range(2, len(months) + 3):
            ws.cell(ws.max_row, col).number_format = money
        ws.column_dimensions["A"].width = 30
        buffer = io.BytesIO()
        wb.save(buffer)
        return buffer.getvalue()

    # ----- FEC et son contrôle -----

    def fec_entries(self, db: Session, member: Member, season: Season) -> list[dict]:
        """Les écritures de la saison (celles du Grand livre), regroupées :
        une écriture = les lignes d'un même journal, d'un même jour, d'une
        même opération de banque (ou du même libellé ; les à-nouveaux en une
        seule), numérotées par date."""
        books = self.books(db, member, season)
        books.pop("_cutoff")
        groups: dict[tuple, list[tuple[Account, Line]]] = defaultdict(list)
        for a in books.values():
            for l in a.lines:
                same = "" if l.journal == "AN" else l.operation_id if l.operation_id is not None else l.label
                groups[(l.date, l.journal, same)].append((a, l))
        lettered: dict[tuple[str, str], str] = {}
        for a in books.values():
            for l in a.lines:
                if l.letter:
                    key = (a.number, l.letter)
                    lettered[key] = max(lettered.get(key, ""), l.date)
        entries = []
        for n, key in enumerate(sorted(groups, key=lambda k: (k[0], k[1] != "AN", k[1], str(k[2]))), start=1):
            day, journal, _ = key
            entries.append({"number": n, "date": day, "journal": journal, "lines": [
                {"account": a.number, "accountLabel": a.label, "label": l.label, "piece": l.piece, "debit": l.debit,
                 "credit": l.credit, "letter": l.letter, "letterDate": lettered.get((a.number, l.letter), "") if l.letter else ""}
                for a, l in groups[key]
            ]})
        return entries

    def fec(self, db: Session, member: Member, season: Season) -> bytes:
        def d(day: str) -> str:
            return day.replace("-", "")

        def amount(cents: int) -> str:
            return f"{cents // 100},{cents % 100:02d}"

        def clean(text: str) -> str:
            return " ".join(str(text or "").replace("\t", " ").split())

        # ValidDate : la date de validation de l'écriture ; chez nous la
        # clôture de la saison (§8.7), sinon la date de l'écriture.
        closing = self.closing(db, member.org_id, season.id)
        valid = closing.closed_at.strftime("%Y%m%d") if closing is not None else None
        rows = ["\t".join(FEC_COLUMNS)]
        for e in self.fec_entries(db, member, season):
            journal = e["journal"]
            for l in e["lines"]:
                rows.append("\t".join([
                    journal, JOURNALS.get(journal[:2], journal), str(e["number"]), d(e["date"]), l["account"], clean(l["accountLabel"]),
                    "", "", clean(l["piece"]) or str(e["number"]), d(e["date"]), clean(l["label"]) or JOURNALS.get(journal[:2], journal),
                    amount(l["debit"]), amount(l["credit"]), l["letter"], d(l["letterDate"]), valid or d(e["date"]), "", "",
                ]))
        return ("\r\n".join(rows) + "\r\n").encode("iso8859_15", errors="replace")

    def fec_check(self, db: Session, member: Member, season: Season) -> dict:
        """Ce qui empêche le FEC d'être juste (spec §8.6) : rien à corriger
        quand problems est vide ; notes = ce qu'il faut savoir sans être faux."""
        entries = self.fec_entries(db, member, season)
        lines = [(e, l) for e in entries for l in e["lines"]]
        problems, notes = [], []
        unbalanced = [e["number"] for e in entries if sum(l["debit"] - l["credit"] for l in e["lines"])]
        if unbalanced:
            problems.append(f"{len(unbalanced)} écriture(s) déséquilibrée(s) : n° {', '.join(map(str, unbalanced[:10]))}.")
        total = sum(l["debit"] - l["credit"] for _, l in lines)
        if total:
            problems.append(f"Débit et crédit diffèrent de {_eur(abs(total) / 100)}.")
        unclassified = [l for _, l in lines if l["account"] in {n for n, _ in UNCLASSIFIED.values()}]
        if unclassified:
            amount = sum(l["debit"] + l["credit"] for l in unclassified)
            problems.append(f"{len(unclassified)} ligne(s) à classer ({_eur(amount / 100)}) : Comptes › À catégoriser.")
        outside = [e["number"] for e in entries if not season.start_date <= e["date"] <= season.end_date]
        if outside:
            problems.append(f"{len(outside)} écriture(s) hors de la saison.")
        bad = sorted({l["account"] for _, l in lines if len(l["account"]) < 3 or l["account"][0] not in "1234567"})
        if bad:
            problems.append(f"Numéros de compte hors plan : {', '.join(bad)}.")
        nameless = sorted({l["account"] for _, l in lines if not l["accountLabel"].strip()})
        if nameless:
            problems.append(f"Comptes sans libellé : {', '.join(nameless)}.")
        open_letters: dict[tuple[str, str], int] = defaultdict(int)
        for _, l in lines:
            if l["letter"]:
                open_letters[(l["account"], l["letter"])] += l["debit"] - l["credit"]
        wrong = sorted(f"{a} {letter}" for (a, letter), rest in open_letters.items() if rest)
        if wrong:
            problems.append(f"Lettrage qui ne s'équilibre pas : {', '.join(wrong[:10])}.")
        if self.accounting.level(db, member.org_id) != FULL:
            notes.append("Trésorerie (recettes-dépenses) : sans fournisseurs ni lettrage.")
        if not any(e["journal"] == "AN" for e in entries):
            notes.append("Pas d'à-nouveaux : aucun solde de départ connu pour la saison.")
        return {"ok": not problems, "entries": len(entries), "lines": len(lines), "problems": problems, "notes": notes}

    # ----- production et rangement -----

    def _build(self, db: Session, member: Member, season: Season, kind: str) -> tuple[bytes, str, str]:
        if kind not in KINDS:
            raise ValueError("Document inconnu")
        title, extension, _ = KINDS[kind]
        org_name = self.ports.org_name(db, member.org_id) if self.ports.org_name else ""
        if kind == "synthese":
            synthese = self.synthese(db, member, season)
            synthese["season"] += self._mention(db, member.org_id, season)
            content = self.synthese_xlsx(synthese, org_name)
        elif kind == "balance":
            content = self.balance_pdf(db, member, season, org_name)
        elif kind == "grand-livre":
            content = self.grand_livre_pdf(db, member, season, org_name)
        elif kind == "bilan":
            content = self.bilan_pdf(db, member, season, org_name)
        elif kind == "fec":
            content = self.fec(db, member, season)
        elif kind == "budget":
            budget = self.budget(db, member, season)
            content = self.budget_xlsx(budget, org_name)
            return content, f"{title} {budget['nextName']}.{extension}", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            content = self.fees_xlsx(db, member, season, org_name)
        name = f"{title} {season.name}.{extension}"
        media = {"pdf": "application/pdf", "txt": "text/plain; charset=iso-8859-15"}.get(
            extension, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        return content, name, media

    def produce(self, db: Session, member: Member, season: Season, kind: str) -> tuple[bytes, str, str]:
        """(contenu, nom de fichier, type) d'un document ; rangé dans Docs ›
        Financier › AG si l'appli le permet."""
        content, name, media = self._build(db, member, season, kind)
        store_file(self.ports.store, db, member, name, content)
        return content, name, media

    def in_docs(self, db: Session, member: Member, season: Season, kind: str) -> int | None:
        """Produit le document, le range dans Docs › Financier › AG et rend
        l'id du fichier (pour l'ouvrir depuis Docs)."""
        content, name, _ = self._build(db, member, season, kind)
        return store_file(self.ports.store, db, member, name, content)

    @staticmethod
    def kinds(level: str) -> list[dict]:
        """Les documents du niveau (Simple : Synthèse ; Complet : tous)."""
        return [
            {"id": key, "title": title, "format": extension, "level": needed}
            for key, (title, extension, needed) in KINDS.items()
            if (level == "complet" or needed == "simple") and key != "budget"  # le budget se remplit à l'étape 6
        ]


def _third_party(accounts: list, piece: dict | None):
    """Le compte de tiers d'une pièce (401 pour un achat, 467x pour des
    honoraires ou une note de frais, celui qui porte le nom de la personne
    s'il existe), ou None sans pièce ou sans compte de ce genre."""
    if not piece or piece.get("nature") not in THIRD_PARTY_PREFIX:
        return None
    candidates = [a for a in accounts if a.number.startswith(THIRD_PARTY_PREFIX[piece["nature"]])]
    if not candidates:
        return None
    named = [a for a in candidates if _named(a, piece.get("person"))]
    return named[0] if named else min(candidates, key=lambda a: (len(a.number), a.number))


def _named(account, person) -> bool:
    """Le libellé du compte porte un mot du nom de la personne."""
    words = [w.lower() for w in str(person or "").split() if len(w) > 2]
    return any(w in account.label.lower() for w in words)


def _letter(n: int) -> str:
    """Lettre de lettrage : AAA, AAB, … (n à partir de 1)."""
    n -= 1
    return chr(65 + n // 676 % 26) + chr(65 + n // 26 % 26) + chr(65 + n % 26)


def _nature_of(number: str, db: Session, accounting: Accounting, org_id: int) -> str:
    if number.startswith(BANK_BASE):
        return "banque"
    if number == CASH:
        return "caisse"
    if number == CARRY_FORWARD:
        return "report"
    account = next((a for a in accounting.accounts(db, org_id) if a.number == number), None)
    return account.nature if account is not None else THIRD_PARTY


def store_file(store, db: Session, member: Member, name: str, content: bytes) -> int | None:
    """Range un fichier produit dans Docs › Financier › AG ; rend son id."""
    if store is None:
        return None
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(content)
        ids = store(db, member, ["AG"], [(name, path)])
    return ids[0] if ids else None


def _c(cents: int) -> str:
    return "" if not cents else _eur(cents / 100)


def _signed(cents: int) -> str:
    return _eur(cents / 100) if cents else ""


def _year_before(day: str) -> str:
    """Le même jour un an plus tôt (le 29 février devient le 28)."""
    d = date.fromisoformat(day)
    return (d.replace(year=d.year - 1) if not (d.month == 2 and d.day == 29) else d.replace(year=d.year - 1, day=28)).isoformat()
