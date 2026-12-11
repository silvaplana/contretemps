"""Tables du sous-module Comptes du module finances (spec/modules/
financier.md §3) : comptes bancaires, relevés importés, opérations.

Comme les autres modules : aucune clé étrangère vers l'appli hôte, `org_id`
est un simple entier fourni par le port (voir ports.py). Pas de `saison_id`,
un historique bancaire traverse les saisons.

Montants en centimes entiers (un relevé doit tomber juste au centime).
"""

from __future__ import annotations

import datetime as dt
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Origine d'une opération : un relevé importé, ou la connexion bancaire
# (bank.py), dont les opérations sont provisoires jusqu'au relevé.
SOURCE_STATEMENT = "releve"
SOURCE_BANK = "banque"


class FinAccount(Base):
    __tablename__ = "fin_accounts"
    __table_args__ = (UniqueConstraint("org_id", "number", name="uq_fin_accounts_org_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    number: Mapped[str] = mapped_column(String(34), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    # "checking" (compte courant) ou "savings" (livret).
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # Connexion bancaire (bank.py) : identifiant du compte chez Enable
    # Banking, et dernier solde lu à la banque (centimes) avec sa date. Ce
    # solde sert de point de départ tant que le compte n'a aucun relevé.
    bank_uid: Mapped[str | None] = mapped_column(String(100), nullable=True)
    bank_balance: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bank_balance_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    # Numéro du compte au Grand livre (512x), choisi par le trésorier pour
    # coller à son ancien logiciel ; None = 512 + rang du compte.
    ledger_number: Mapped[str | None] = mapped_column(String(10), nullable=True)


class FinBankConnection(Base):
    """La connexion bancaire d'une organisation (une seule par organisation) :
    banque choisie, session Enable Banking (chiffrée), comptes que la banque
    a autorisés et ceux qu'on suit, expiration du consentement (180 jours au
    plus), dernière lecture. `state` : la connexion en cours, le temps que la
    personne passe par sa banque."""

    __tablename__ = "fin_bank_connections"
    __table_args__ = (UniqueConstraint("org_id", name="uq_fin_bank_connections_org"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    bank: Mapped[str] = mapped_column(String(120), nullable=False)
    country: Mapped[str] = mapped_column(String(2), nullable=False, default="FR")
    # "personal" ou "business" (espace particuliers ou professionnels).
    psu_type: Mapped[str] = mapped_column(String(20), nullable=False, default="personal")
    session_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # [{"uid", "iban", "name", "product", "followed"}] : comptes autorisés.
    accounts: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    state: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    state_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # La banque demandée pendant la connexion en cours : {"bank", "psu_type",
    # "country"}, appliquée au retour (l'ancienne connexion vaut jusque-là).
    pending: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    connected_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Le rappel « l'accès expire bientôt » envoyé pour l'accès en cours (§3.5).
    expiry_reminded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FinStatement(Base):
    __tablename__ = "fin_statements"
    __table_args__ = (UniqueConstraint("account_id", "start_date", "end_date", name="uq_fin_statements_period"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("fin_accounts.id"), nullable=False, index=True)
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    start_balance: Mapped[int] = mapped_column(Integer, nullable=False)
    end_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    end_balance: Mapped[int] = mapped_column(Integer, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinOperation(Base):
    __tablename__ = "fin_operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("fin_accounts.id"), nullable=False, index=True)
    statement_id: Mapped[int | None] = mapped_column(ForeignKey("fin_statements.id", ondelete="CASCADE"), nullable=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default=SOURCE_STATEMENT)
    # Rang dans le relevé : l'ordre de la banque pour un même jour.
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    value_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False, default="")
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    # Opération jumelle d'un virement entre deux comptes de l'organisation.
    transfer_id: Mapped[int | None] = mapped_column(ForeignKey("fin_operations.id", ondelete="SET NULL"), nullable=True)


# États d'un bilan (un seul officiel par saison).
DRAFT = "brouillon"
VALIDATED = "valide"
OFFICIAL = "officiel"
STATES = {DRAFT: "Brouillon", VALIDATED: "Validé", OFFICIAL: "Officiel"}


class FinReport(Base):
    """Bilan financier d'une saison (sous-module Bilan, spec §4) : un calcul
    enregistré, avec son nom, son état, les consignes et le modèle du
    dernier calcul, son coût cumulé et son résultat (JSON : tableau +
    analyse). `season_id` est l'id d'une saison fournie par le port
    `seasons` (pas de clé étrangère : le module ne connaît pas la table)."""

    __tablename__ = "fin_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default=DRAFT)
    prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(String(40), nullable=False)
    # Coût cumulé des appels à l'IA, en dollars (affiché en euros, comme
    # l'assistant).
    ai_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "idle", "running" (calcul en cours depuis run_started_at) ou "error".
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="idle")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinAssembly(Base):
    """Assemblée générale d'une saison (sous-module Assemblée générale, spec
    §5) : la base du PowerPoint de l'AG, préparée à partir du bilan de la
    saison. Mêmes champs qu'un bilan (`FinReport`) ; ses PowerPoint sont dans
    `fin_assembly_files`, les fichiers sur le disque (voir assemblies.py)."""

    __tablename__ = "fin_assemblies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default=DRAFT)
    prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(String(40), nullable=False)
    ai_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Résultat du dernier calcul (JSON : bilan et modèle utilisés, diapos
    # écrites, résumé, montants à vérifier).
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="idle")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinAssemblyFile(Base):
    """Un PowerPoint d'une AG : `origin` "modele" (l'exemple dont on reprend
    la mise en page), "genere" (produit par le calcul) ou "envoye" (retouché
    par le trésorier et renvoyé). Un nouveau fichier remplace celui de la
    même origine ; `number` numérote les fichiers de l'AG (v<n>.pptx sur le
    disque). `source` : d'où vient le fichier, en clair."""

    __tablename__ = "fin_assembly_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assembly_id: Mapped[int] = mapped_column(ForeignKey("fin_assemblies.id", ondelete="CASCADE"), nullable=False, index=True)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[str] = mapped_column(String(10), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinForecast(Base):
    """Prévisionnel d'une saison (sous-module Prévisionnel, spec §6) : mêmes
    champs qu'un bilan (`FinReport`), plus la date de départ du calcul (vide :
    dernier jour connu des comptes) et la dernière position des curseurs
    (`params`, JSON). Le résultat (JSON) garde la formule, ses paramètres, ses
    données et la courbe (voir forecasts.py)."""

    __tablename__ = "fin_forecasts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default=DRAFT)
    start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(String(40), nullable=False)
    ai_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    params: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="idle")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


# ----- Comptabilité (spec §8) : plan comptable, compte sur chaque ligne,
# caisse, réglage Simple / Complet -----

# Natures d'un compte du plan.
EXPENSE = "depense"
INCOME = "recette"
THIRD_PARTY = "tiers"
SUSPENSE = "attente"
NATURES = (EXPENSE, INCOME, THIRD_PARTY, SUSPENSE)

# Niveaux du réglage (spec §8.1).
SIMPLE = "simple"
FULL = "complet"
LEVELS = (SIMPLE, FULL)


class FinSettings(Base):
    """Réglage du Financier par organisation : niveau Simple (trésorerie) ou
    Complet (partie double). Pas de ligne = Simple."""

    __tablename__ = "fin_settings"

    org_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[str] = mapped_column(String(10), nullable=False, default=SIMPLE)
    # Plan de départ choisi (« associatif » ou « general », Seb 11/12) ; vide :
    # pas encore choisi, le plan associatif par défaut.
    chart_base: Mapped[str | None] = mapped_column(String(12), nullable=True)


class FinChartSnapshot(Base):
    """Une copie mémorisée du plan comptable (§8.7, « Mémoriser le plan
    comptable », Seb 10/11) : la liste des comptes, la date, un commentaire
    (pré-rempli avec ce qui a changé depuis la copie précédente). Le journal
    de ces copies se lit dans Plan comptable ; « Repartir à zéro » en remet une."""

    __tablename__ = "fin_chart_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    comment: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    accounts: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class FinChartAccount(Base):
    """Un compte du plan comptable de l'organisation (spec §8.2) : numéro du
    plan associatif, libellé de l'organisation, nature, événement (« gala »)
    pour le bloc de la Synthèse, mots-clés de proposition. Un compte utilisé
    ne se supprime pas : il passe inactif."""

    __tablename__ = "fin_chart_accounts"
    __table_args__ = (UniqueConstraint("org_id", "number", name="uq_fin_chart_accounts_org_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    number: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    nature: Mapped[str] = mapped_column(String(10), nullable=False)
    # Nature libre (Seb, 10/11) : le nom affiché (« Immobilisations »…) ; le
    # calcul suit `nature` (dépense, recette, ou attente = hors résultat).
    nature_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    event: Mapped[str | None] = mapped_column(String(40), nullable=True)
    keywords: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class FinOperationAccount(Base):
    """Ventilation d'une opération bancaire sur les comptes du plan (spec
    §8.4) : une ligne par compte, les montants (centimes, signés comme
    l'opération) font le total de l'opération. Confirmée par le trésorier,
    ou posée par la catégorisation automatique (`auto`, Seb 20/11) quand la
    proposition est sûre : modifiable, à valider dans Bilan › Préparer."""

    __tablename__ = "fin_operation_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    operation_id: Mapped[int] = mapped_column(ForeignKey("fin_operations.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("fin_chart_accounts.id"), nullable=False, index=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    confirmed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    auto: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")


class FinCashLine(Base):
    """Une ligne de la caisse (spec §8.5), le seul compte saisi à la main :
    date, libellé, montant (centimes, négatif = sortie), compte du plan,
    pièce dans Docs. Un retrait au distributeur entre ici comme virement
    interne depuis l'opération bancaire `transfer_operation_id`."""

    __tablename__ = "fin_cash_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("fin_chart_accounts.id"), nullable=True)
    transfer_operation_id: Mapped[int | None] = mapped_column(ForeignKey("fin_operations.id", ondelete="SET NULL"), nullable=True)
    doc_node_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinWrittenReport(Base):
    """Rapport financier rédigé pour un bilan (spec §8.6, written_report.py) :
    le texte final (JSON : introduction, recettes, dépenses, points,
    conclusion, alertes), les consignes et le modèle, le coût. Une ligne par
    rédaction ; la dernière fait foi."""

    __tablename__ = "fin_written_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("fin_reports.id", ondelete="CASCADE"), nullable=False, index=True)
    prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(String(40), nullable=False)
    served_by: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinDocumentTemplate(Base):
    """« Comme l'an dernier » avec la présentation de l'an dernier (spec §8.10,
    étape 6, Seb 20/11) : pour un fichier Excel de la saison précédente
    (node_id, le fichier de Docs), le repérage fait une fois par le modèle
    (JSON : [{cell, label, keys}], quelles clés de l'appli chaque case
    additionne) et ce qui restait à vérifier à la dernière production. Pas de
    clé étrangère vers Docs : le module ne connaît que le numéro du fichier."""

    __tablename__ = "fin_document_templates"
    __table_args__ = (UniqueConstraint("org_id", "node_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    node_id: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    mapping: Mapped[str] = mapped_column(Text, nullable=False)
    warnings: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinOpeningBalance(Base):
    """Soldes de départ d'une saison (spec §8.7), saisis par le trésorier
    pour la première saison dans l'appli : un solde signé (centimes, positif
    = débiteur) par compte du bilan (512x, 530, 401, 467x, 471, 110)."""

    __tablename__ = "fin_opening_balances"
    __table_args__ = (UniqueConstraint("org_id", "season_id", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    balance: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinClosing(Base):
    """Clôture d'une saison (spec §8.7) : résultat, soldes reportés sur la
    saison suivante (JSON [{number, label, balance}], résultat déjà dans
    110), saison verrouillée tant que reopened_at est vide (trace gardée)."""

    __tablename__ = "fin_closings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False)
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    end_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    result: Mapped[int] = mapped_column(Integer, nullable=False)
    balances: Mapped[list] = mapped_column(JSON, nullable=False)
    closed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    reopened_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FinSeasonNote(Base):
    """Explication de la trésorière sur un compte de la saison (spec §8.10,
    étape 6) : un écart de plus de 30 % avec la saison précédente est marqué
    « ? » jusqu'à ce qu'elle l'explique en une ligne ; le Rapport financier
    reprend ces lignes. Une note vide efface la ligne."""

    __tablename__ = "fin_season_notes"
    __table_args__ = (UniqueConstraint("org_id", "season_id", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[str] = mapped_column(String(10), nullable=False)
    note: Mapped[str] = mapped_column(String(300), nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinBudgetLine(Base):
    """Budget prévisionnel de la saison suivante (Seb, 20/11 ; Bilan ›
    Préparer, étape 6) : le montant prévu par compte de charges ou de
    produits, tapé par le trésorier (centimes, positif). Rattaché à la saison
    qu'on clôture ; l'appli n'écrit aucun chiffre d'elle-même, sauf sur
    « Reprendre le réalisé »."""

    __tablename__ = "fin_budget_lines"
    __table_args__ = (UniqueConstraint("org_id", "season_id", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[str] = mapped_column(String(10), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinManualEntry(Base):
    """Écriture saisie à la main (spec §8.10, étape 4 « Hors banque » ; journal
    OD, niveau Complet) : ce qui n'est ni sur les relevés ni dans la caisse ni
    porté par une pièce, comme une cotisation due (411) ou la régularisation
    du compte d'attente (471). Une date, un libellé, un compte débité, un
    compte crédité, un montant (centimes, positif) ; la saison qui la porte."""

    __tablename__ = "fin_manual_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    debit_account_id: Mapped[int] = mapped_column(ForeignKey("fin_chart_accounts.id"), nullable=False)
    credit_account_id: Mapped[int] = mapped_column(ForeignKey("fin_chart_accounts.id"), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinYearEndEntry(Base):
    """Un choix de fin d'année validé par la trésorière (spec §8.14, Seb 20/11 ;
    Engagement) : une charge ou un produit d'avance, une facture pas encore
    reçue, un amortissement, proposés par l'appli (`key` : d'où vient la
    proposition). `keep` : comptée dans l'autre saison (ou étalée) ; sinon
    laissée telle quelle. `amount` (centimes) : le montant de l'écriture, ou le
    prix d'achat pour un amortissement (`date` : l'achat, `years` : la durée).
    `account_id` : le compte de charge ou de produit. Les écritures ne sont pas
    stockées : le grand livre les recalcule depuis ces lignes."""

    __tablename__ = "fin_year_end_entries"
    __table_args__ = (UniqueConstraint("org_id", "season_id", "key", name="uq_fin_year_end_entries_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    text: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    reason: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    account_id: Mapped[int] = mapped_column(ForeignKey("fin_chart_accounts.id"), nullable=False)
    keep: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)


class FinDocumentChoice(Base):
    """Les documents du bilan d'une saison (spec §8.10, étape 6, Seb 10/11) :
    pour chaque fichier du Bilan financier de la saison précédente (node_id,
    nom), la nature reconnue ou corrigée (balance, grand-livre…, « autre » =
    à faire à la main) et s'il est refait ; node_id vide = document ajouté
    sans modèle de l'an dernier."""

    __tablename__ = "fin_document_choices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
