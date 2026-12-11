"""Comptabilité du module finances (spec/modules/financier.md §8) : plan
comptable par défaut, proposition d'un compte (mots-clés puis historique),
confirmation et ventilation, caisse, réglage Simple / Complet, pièce sur la
ligne, étanchéité entre organisations."""

import pytest
from test_finances import AUTRE_ECOLE, COURANT, TRESORIER, make_statement

from finances import Accounting, AccountingError, Finances, Member
from finances.chart import label_key, propose
from finances.models import FinChartAccount


def statements():
    return [
        (
            "c1.pdf",
            make_statement(
                COURANT,
                ("31/08/2025", 100000),
                [
                    ("03/09/2025", "CB 0309 AMAZON 0010 CB*9481", -3990, ["Tapis"]),
                    ("05/09/2025", "VIR FACT PESENTI", -185000, []),
                    ("18/09/2025", "VIR HELLOASSO", 259800, []),
                    ("20/09/2025", "PRLV MYSTERE", -1200, []),
                ],
                "30/09/2025",
            ),
        ),
        (
            "c2.pdf",
            make_statement(
                COURANT,
                ("30/09/2025", 369610),
                [("03/10/2025", "CB 0310 AMAZON 0011 CB*9481", -1500, [])],
                "31/10/2025",
            ),
        ),
    ]


@pytest.fixture
def accounting():
    return Accounting(pieces=lambda db, org_id: {2: {"id": 7, "title": "Pesenti", "kind": "Honoraires"}})


@pytest.fixture
def finances(accounting, db_session):
    finances = Finances(accounting=accounting)
    finances.import_files(db_session, TRESORIER, statements())
    return finances


def test_label_key_drops_what_changes():
    assert label_key("CARTE 26/09/26 DECATHLON 0010 CB*9481") == "CARTE DECATHLON CB"
    assert label_key("12345") == ""


def test_default_chart_and_keyword_proposal(accounting, finances, db_session):
    chart = accounting.chart(db_session, TRESORIER)
    assert chart["level"] == "simple"
    numbers = {a["number"] for a in chart["accounts"]}
    assert {"606", "627", "756", "401", "471"} <= numbers

    ledger = finances.get_ledger(db_session, TRESORIER)
    by_label = {row["label"]: row for row in ledger["rows"]}
    # Un mot-clé du compte est sûr : le compte est posé à l'import, marqué auto (Seb, 20/11).
    amazon = by_label["CB 0309 AMAZON 0010 CB*9481"]
    assert amazon["account"]["number"] == "606" and amazon["account"]["auto"] is True
    # Une recette ne va jamais dans un compte de dépense.
    assert by_label["VIR HELLOASSO"]["account"]["number"] == "706"
    assert by_label["PRLV MYSTERE"]["account"] is None and by_label["PRLV MYSTERE"]["proposal"] is None
    # La pièce vient du port (l'opération 2 = Pesenti) : c'est elle qui donnera le compte, rien n'est posé.
    pesenti = by_label["VIR FACT PESENTI"]
    assert pesenti["piece"]["title"] == "Pesenti" and pesenti["account"] is None
    assert ledger["counts"] == {"withoutAccount": 2, "withoutPiece": 3}
    # Retiré, le compte auto redevient une proposition avec sa raison.
    accounting.set_lines(db_session, TRESORIER, amazon["id"], [])
    amazon = next(r for r in finances.get_ledger(db_session, TRESORIER)["rows"] if r["id"] == amazon["id"])
    assert amazon["account"] is None and amazon["proposal"]["number"] == "606"
    assert "Amazon" in amazon["proposal"]["reason"]


def test_three_states_to_classify_receipt_missing_justified(finances, db_session):
    """Seb, 20/11 : À catégoriser (pas de compte), Justificatif manquant (un
    compte, pas de pièce), Justifiée (pièce rattachée ou justifiée sans facture)."""
    rows = {r["label"]: r for r in finances.get_ledger(db_session, TRESORIER)["rows"]}
    amazon, mystere = rows["CB 0309 AMAZON 0010 CB*9481"], rows["PRLV MYSTERE"]
    accounting = Accounting(pieces=lambda db, org_id: {}, justified=lambda db, org_id: {mystere["id"]})
    accounts = {a["number"]: a for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    for row in (amazon, mystere):
        accounting.set_lines(db_session, TRESORIER, row["id"], [{"accountId": accounts["627"]["id"]}])
    annotated = {r["id"]: r for r in accounting.annotate(db_session, 1, [dict(amazon), dict(mystere)])}
    assert annotated[mystere["id"]]["justified"] and not annotated[amazon["id"]]["justified"]
    # Amazon : un compte, pas de pièce → Justificatif manquant ; Mystère, justifiée sans facture : non.
    assert accounting.counts(db_session, 1, list(annotated.values())) == {"withoutAccount": 0, "withoutPiece": 1}

    # 300 € payés, 200 € de pièces rattachées : pas Justifiée, il reste 100 € à justifier.
    partial = Accounting(pieces=lambda db, org_id: {mystere["id"]: {"id": 1, "title": "Deux factures", "kind": "Achat", "amount": -mystere["amount"] * 2 / 3}})
    row = partial.annotate(db_session, 1, [dict(mystere)])[0]
    assert row["toJustify"] == round(abs(mystere["amount"]) / 3, 2)
    assert partial.counts(db_session, 1, [row]) == {"withoutAccount": 0, "withoutPiece": 1}


def test_confirm_then_history_proposes_same_account(accounting, finances, db_session):
    ledger = finances.get_ledger(db_session, TRESORIER)
    first_amazon = next(r for r in ledger["rows"] if r["label"].startswith("CB 0309 AMAZON"))
    account_607 = accounting.create_account(
        db_session, TRESORIER, {"number": "607", "label": "Tissus", "nature": "depense", "keywords": []}
    )
    sheet = accounting.set_lines(db_session, TRESORIER, first_amazon["id"], [{"accountId": account_607["id"]}])
    assert [(line["number"], line["amount"]) for line in sheet["lines"]] == [("607", -39.9)]

    ledger = finances.get_ledger(db_session, TRESORIER)
    by_label = {row["label"]: row for row in ledger["rows"]}
    assert by_label["CB 0309 AMAZON 0010 CB*9481"]["account"]["number"] == "607"
    # L'autre ligne Amazon avait reçu 606 automatiquement : on le retire pour voir la proposition.
    accounting.set_lines(db_session, TRESORIER, by_label["CB 0310 AMAZON 0011 CB*9481"]["id"], [])
    by_label = {row["label"]: row for row in finances.get_ledger(db_session, TRESORIER)["rows"]}
    # L'autre ligne Amazon (numéros différents) suit l'historique, pas le mot-clé.
    other = by_label["CB 0310 AMAZON 0011 CB*9481"]["proposal"]
    assert other["number"] == "607" and "1 fois" in other["reason"]
    assert accounting.chart(db_session, TRESORIER)["accounts"][-1]["used"] == 0
    used = next(a for a in accounting.chart(db_session, TRESORIER)["accounts"] if a["number"] == "607")
    assert used["used"] == 1


def test_split_must_add_up(accounting, finances, db_session):
    ledger = finances.get_ledger(db_session, TRESORIER)
    helloasso = next(r for r in ledger["rows"] if r["label"] == "VIR HELLOASSO")
    accounts = {a["number"]: a["id"] for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    with pytest.raises(AccountingError, match="montant de la banque"):
        accounting.set_lines(
            db_session, TRESORIER, helloasso["id"],
            [{"accountId": accounts["706"], "amount": 2000}, {"accountId": accounts["756"], "amount": 500}],
        )
    sheet = accounting.set_lines(
        db_session, TRESORIER, helloasso["id"],
        [{"accountId": accounts["706"], "amount": 2298}, {"accountId": accounts["756"], "amount": 300}],
    )
    assert sorted(line["amount"] for line in sheet["lines"]) == [300.0, 2298.0]
    row = next(r for r in finances.get_ledger(db_session, TRESORIER)["rows"] if r["label"] == "VIR HELLOASSO")
    assert row["account"]["split"] is True
    # Compte retiré : la ligne redevient à classer.
    assert accounting.set_lines(db_session, TRESORIER, helloasso["id"], [])["lines"] == []


def test_chart_edits_and_deletion(accounting, finances, db_session):
    accounts = {a["number"]: a for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    with pytest.raises(AccountingError, match="existe déjà"):
        accounting.create_account(db_session, TRESORIER, {"number": "606", "label": "Doublon", "nature": "depense"})
    with pytest.raises(AccountingError, match="chiffres"):
        accounting.create_account(db_session, TRESORIER, {"number": "6a", "label": "X", "nature": "depense"})
    renamed = accounting.update_account(
        db_session, TRESORIER, accounts["613"]["id"], {"number": "613", "label": "Location Galli", "event": "gala", "keywords": ["GALLI"]}
    )
    assert (renamed["label"], renamed["event"], renamed["keywords"]) == ("Location Galli", "gala", ["GALLI"])
    # Jamais utilisé : supprimé ; utilisé : inactif.
    accounting.delete_account(db_session, TRESORIER, accounts["658"]["id"])
    ledger = finances.get_ledger(db_session, TRESORIER)
    mystery = next(r for r in ledger["rows"] if r["label"] == "PRLV MYSTERE")
    accounting.set_lines(db_session, TRESORIER, mystery["id"], [{"accountId": accounts["627"]["id"]}])
    accounting.delete_account(db_session, TRESORIER, accounts["627"]["id"])
    chart = {a["number"]: a for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    assert "658" not in chart and chart["627"]["active"] is False
    # Un compte de tiers sert par les pièces, pas par les lignes : jamais supprimé, son numéro reste pris (Seb, 10/11).
    galli = accounting.create_account(db_session, TRESORIER, {"number": "4671", "label": "Honoraires Galli", "nature": "tiers"})
    accounting.delete_account(db_session, TRESORIER, galli["id"])
    chart = {a["number"]: a for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    assert chart["4671"]["active"] is False
    with pytest.raises(AccountingError, match="existe déjà"):
        accounting.create_account(db_session, TRESORIER, {"number": "4671", "label": "Honoraires Boyer", "nature": "tiers"})


def test_level_simple_to_full_only(accounting, db_session):
    assert accounting.set_level(db_session, TRESORIER, "complet") == "complet"
    with pytest.raises(AccountingError):
        accounting.set_level(db_session, TRESORIER, "simple")
    assert accounting.level(db_session, AUTRE_ECOLE.org_id) == "simple"


def test_cash_lines_and_withdrawal(accounting, finances, db_session):
    accounts = {a["number"]: a["id"] for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    cash = accounting.add_cash_line(
        db_session, TRESORIER, {"date": "2025-10-05", "label": "Entrées en espèces", "amount": 150, "accountId": accounts["707"]}
    )
    assert cash["balance"] == 150.0 and cash["lines"][0]["account"]["number"] == "707"
    ledger = finances.get_ledger(db_session, TRESORIER)
    amazon = next(r for r in ledger["rows"] if r["label"].startswith("CB 0310"))
    with pytest.raises(AccountingError, match="montant"):
        accounting.add_cash_line(
            db_session, TRESORIER, {"date": "2025-10-06", "label": "Retrait", "amount": 20, "transferOperationId": amazon["id"]}
        )
    cash = accounting.add_cash_line(
        db_session, TRESORIER, {"date": "2025-10-06", "label": "Retrait", "amount": 15, "transferOperationId": amazon["id"]}
    )
    assert cash["balance"] == 165.0 and cash["lines"][0]["account"] is None
    cash = accounting.delete_cash_line(db_session, TRESORIER, cash["lines"][0]["id"])
    assert cash["balance"] == 150.0


def test_organisations_are_sealed(accounting, finances, db_session):
    ledger = finances.get_ledger(db_session, TRESORIER)
    operation = ledger["rows"][0]
    accounts = accounting.chart(db_session, TRESORIER)["accounts"]
    with pytest.raises(LookupError):
        accounting.operation(db_session, AUTRE_ECOLE, operation["id"])
    with pytest.raises(LookupError):
        accounting.update_account(db_session, AUTRE_ECOLE, accounts[0]["id"], {"number": "999", "label": "X"})
    with pytest.raises(PermissionError):
        accounting.chart(db_session, Member(person_id=3, org_id=1, name="Membre"))


def test_propose_prefers_longest_keyword():
    a = FinChartAccount(id=1, org_id=1, number="627", label="Banque", nature="depense", keywords=["FACT SGT"])
    b = FinChartAccount(id=2, org_id=1, number="622", label="Honoraires", nature="depense", keywords=["FACT"])
    assert propose([a, b], "FACT SGT TENUE DE COMPTE", "", -500).account_id == 1
    assert propose([a, b], "VIR FACT PESENTI", "", -500).account_id == 2
    assert propose([a, b], "VIR FACT PESENTI", "", 500) is None


def test_routes(client, db_session, monkeypatch):
    """Les routes répondent avec le membre fourni par l'appli hôte."""
    from app.main import app
    from finances_contretemps.adapter import membre_appelant

    app.dependency_overrides[membre_appelant] = lambda: TRESORIER
    try:
        chart = client.get("/finances/chart").json()
        assert chart["level"] == "simple" and len(chart["accounts"]) > 10
        created = client.post("/finances/chart", json={"number": "6226", "label": "Honoraires profs", "nature": "depense"})
        assert created.status_code == 201
        assert client.put("/finances/chart/level", json={"level": "complet"}).json() == {"level": "complet"}
        assert client.get("/finances/cash").json()["balance"] == 0
        assert client.get("/finances/operations/999").status_code == 404
    finally:
        app.dependency_overrides.pop(membre_appelant, None)


def test_piece_category_proposes_its_account(db_session):
    """Seb, 30/10 : la catégorie d'une pièce est un compte de charges du plan ;
    rattachée à une sortie d'argent, elle fait proposer ce compte."""
    pieces = {}
    accounting = Accounting(pieces=lambda db, org_id: pieces)
    finances = Finances(accounting=accounting)
    finances.import_files(db_session, TRESORIER, statements())
    rows = {r["label"]: r for r in finances.get_ledger(db_session, TRESORIER)["rows"]}
    mystere = rows["PRLV MYSTERE"]
    assert mystere["proposal"] is None
    pieces[mystere["id"]] = {"id": 3, "title": "Castorama", "account": "606"}
    rows = {r["label"]: r for r in finances.get_ledger(db_session, TRESORIER)["rows"]}
    assert rows["PRLV MYSTERE"]["proposal"]["number"] == "606" and "Castorama" in rows["PRLV MYSTERE"]["proposal"]["reason"]
    assert accounting.operation(db_session, TRESORIER, mystere["id"])["proposal"]["number"] == "606"


def test_free_nature_is_a_name_the_calculation_follows_nature(accounting, db_session):
    """Nature libre (Seb, 10/11) : un nom au choix, gardé, remis à vide avec
    "" ; le calcul suit `nature` ; la copie du plan la garde."""
    created = accounting.create_account(
        db_session, TRESORIER, {"number": "2154", "label": "Matériel de son", "nature": "attente", "natureLabel": "  Immobilisations "}
    )
    assert created["natureLabel"] == "Immobilisations" and created["nature"] == "attente"
    renamed = accounting.update_account(db_session, TRESORIER, created["id"], {"number": "2154", "label": "Matériel de son"})
    assert renamed["natureLabel"] == "Immobilisations"
    accounting.memorize_chart(db_session, TRESORIER, "avec nature libre")
    cleared = accounting.update_account(db_session, TRESORIER, created["id"], {"number": "2154", "label": "Matériel de son", "natureLabel": ""})
    assert cleared["natureLabel"] is None
    accounting.restore_chart(db_session, TRESORIER)
    restored = next(a for a in accounting.chart(db_session, TRESORIER)["accounts"] if a["number"] == "2154")
    assert restored["natureLabel"] == "Immobilisations"


def test_official_natures_are_offered_with_their_calculation(accounting, db_session):
    """Le menu Nature propose les rubriques du plan des associations (Seb, 10/11) :
    6 dépense, 7 recette, le reste hors résultat."""
    official = {n["prefix"]: n for n in accounting.chart(db_session, TRESORIER)["officialNatures"]}
    assert official["21"] == {"prefix": "21", "label": "21 Immobilisations corporelles", "nature": "attente"}
    assert official["61"]["nature"] == "depense" and official["75"]["nature"] == "recette"
    assert official["87"]["nature"] == "attente"
    classes = {c["id"]: c["label"] for c in accounting.chart(db_session, TRESORIER)["classes"]}
    assert classes["2"] == "Immobilisations" and classes["6"] == "Charges" and len(classes) == 8


def _amazon_ids(finances, db_session):
    return [r["id"] for r in finances.get_ledger(db_session, TRESORIER)["rows"] if "AMAZON" in r["label"]]


def test_auto_classify_habit_needs_two_and_no_disagreement(accounting, finances, db_session):
    """Seb, 20/11 : une habitude est sûre à partir de 2 fois le même compte,
    jamais un autre ; ce que l'appli a posé elle-même ne compte pas."""
    from finances.models import FinOperation, FinOperationAccount
    from sqlalchemy import select

    accounts = {a["number"]: a["id"] for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    # Mystère, sans mot-clé, confirmé deux fois en 627 (deux transactions au même libellé).
    mystere = db_session.scalar(select(FinOperation).where(FinOperation.label == "PRLV MYSTERE"))
    clones = [
        FinOperation(account_id=mystere.account_id, source=mystere.source, position=90 + i, date=mystere.date,
                     value_date=mystere.value_date, label="PRLV MYSTERE", details="", amount=-1200)
        for i in range(3)
    ]
    db_session.add_all(clones)
    db_session.commit()
    accounting.set_lines(db_session, TRESORIER, mystere.id, [{"accountId": accounts["627"]}])
    assert accounting.auto_classify(db_session, 1) == 0  # une seule fois : pas sûr
    # La deuxième fois, l'habitude est sûre : les transactions déjà là sont catégorisées aussitôt (Seb, 4/12).
    assert accounting.set_lines(db_session, TRESORIER, clones[0].id, [{"accountId": accounts["627"]}])["autoDone"] == 2
    assert accounting.auto_classify(db_session, 1) == 0
    lines = {l.operation_id: l for l in db_session.scalars(select(FinOperationAccount))}
    assert lines[clones[1].id].auto and lines[clones[1].id].account_id == accounts["627"]
    assert lines[clones[1].id].confirmed_by is None
    # Les lignes auto ne font pas d'habitude.
    assert accounting._history(db_session, 1)["PRLV MYSTERE"] == {accounts["627"]: 2}

    # Un désaccord (une fois ailleurs) : plus rien n'est posé.
    accounting.set_lines(db_session, TRESORIER, clones[1].id, [{"accountId": accounts["606"]}])
    accounting.set_lines(db_session, TRESORIER, clones[2].id, [])
    assert accounting.auto_classify(db_session, 1) == 0


def test_one_account_set_offers_the_other_transactions_with_the_same_label(accounting, finances, db_session):
    """Seb, 4/12 : après une catégorisation dans Comptes, l'appli propose de
    mettre dans le même compte les autres transactions au même libellé ; on
    peut annuler."""
    from finances.models import FinOperation, FinOperationAccount
    from sqlalchemy import select

    accounts = {a["number"]: a["id"] for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    mystere = db_session.scalar(select(FinOperation).where(FinOperation.label == "PRLV MYSTERE"))
    clones = [
        FinOperation(account_id=mystere.account_id, source=mystere.source, position=90 + i, date=mystere.date,
                     value_date=mystere.value_date, label=f"PRLV MYSTERE {i}1/10", details="", amount=amount)
        for i, amount in enumerate((-1200, -1300, 500))
    ]
    db_session.add_all(clones)
    db_session.commit()
    result = accounting.set_lines(db_session, TRESORIER, mystere.id, [{"accountId": accounts["627"]}])
    # Même libellé sans les chiffres, même sens : le crédit n'en est pas.
    assert result["similar"] == {"operationIds": [clones[0].id, clones[1].id], "name": "Prlv Mystere"}
    assert accounting.confirm_many(db_session, TRESORIER, result["similar"]["operationIds"], accounts["627"]) == 2
    lines = {l.operation_id: l for l in db_session.scalars(select(FinOperationAccount))}
    assert not lines[clones[0].id].auto and lines[clones[0].id].confirmed_by == TRESORIER.person_id
    # Annuler : le compte est retiré, et rien n'est reposé tout seul derrière.
    assert accounting.unconfirm_many(db_session, TRESORIER, result["similar"]["operationIds"]) == 2
    assert {clones[0].id, clones[1].id}.isdisjoint(accounting._lines(db_session, 1))
    # Retirer un compte ou ventiler ne propose rien.
    assert "similar" not in accounting.set_lines(db_session, TRESORIER, mystere.id, [])


def test_auto_lines_validated_in_bulk(accounting, finances, db_session):
    from finances.models import FinOperationAccount
    from sqlalchemy import select

    ids = _amazon_ids(finances, db_session)
    accounts = {a["number"]: a["id"] for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    # Valider en lot (Bilan › Préparer) : la marque auto disparaît, le trésorier signe.
    assert accounting.confirm_many(db_session, TRESORIER, ids, accounts["606"]) == 2
    for line in db_session.scalars(select(FinOperationAccount).where(FinOperationAccount.operation_id.in_(ids))):
        assert not line.auto and line.confirmed_by == TRESORIER.person_id
    # Un compte confirmé n'est plus jamais touché par la catégorisation automatique.
    assert accounting.auto_classify(db_session, 1) == 0


def test_accounts_are_proposed_from_recurring_names_then_created_and_undone(accounting, db_session):
    """Seb, 20/11 (maquette https://claude.ai/artifact/1i4V8WhNst2j8mQup5SvSH) :
    « Proposer des comptes » : un nom qui revient au moins trois fois dans un
    compte, sans être tout le compte, fait un sous-compte ; rien n'est créé
    avant de valider ; « Annuler » remet tout en place."""
    finances = Finances(accounting=accounting)
    lines = [(f"0{d}/09/2025", "VIR SEPA MAIRIE LA CIOTAT", -12000, []) for d in (2, 3, 4)] + [("05/09/2025", "CB 0509 DECATHLON", -4000, [])]
    finances.import_files(db_session, TRESORIER, [("c1.pdf", make_statement(COURANT, ("31/08/2025", 100000), lines, "30/09/2025"))])
    chart = {a["number"]: a for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    from finances.models import FinOperation, FinOperationAccount

    ids = [o.id for o in db_session.query(FinOperation).order_by(FinOperation.id)]
    assert accounting.confirm_many(db_session, TRESORIER, ids, chart["613"]["id"]) == 4

    proposals = accounting.propose_accounts(db_session, TRESORIER)
    assert [(p["number"], p["label"], p["parent"].split()[0], p["count"], p["sameAmount"]) for p in proposals] == [("6131", "Mairie La Ciotat", "613", 3, 120.0)]
    assert "6131" not in {a["number"] for a in accounting.chart(db_session, TRESORIER)["accounts"]}  # rien n'est créé

    result = accounting.create_proposed(db_session, TRESORIER, [{"parentId": proposals[0]["parentId"], "key": proposals[0]["key"], "label": "Location de salle"}])
    assert result["moved"] == 3
    new = next(a for a in accounting.chart(db_session, TRESORIER)["accounts"] if a["number"] == "6131")
    assert new["label"] == "Location de salle" and new["keywords"] == ["MAIRIE LA CIOTAT"] and new["nature"] == "depense"
    assert db_session.query(FinOperationAccount).filter_by(account_id=new["id"]).count() == 3
    assert accounting.propose_accounts(db_session, TRESORIER) == []  # déjà fait

    accounting.undo_proposed(db_session, TRESORIER, result["created"])
    assert "6131" not in {a["number"] for a in accounting.chart(db_session, TRESORIER)["accounts"]}
    assert db_session.query(FinOperationAccount).filter_by(account_id=chart["613"]["id"]).count() == 4
    with pytest.raises(AccountingError):
        accounting.create_proposed(db_session, TRESORIER, [{"parentId": 0, "key": "RIEN"}])


def test_starting_chart_is_chosen_once_general_or_associative(accounting, db_session):
    """Plan de départ (Seb, 11/12) : la question se pose à une nouvelle
    organisation ; au plan général, pas de 756 Cotisations ni de 754 Dons."""
    chart = accounting.chart(db_session, TRESORIER)
    assert chart["baseToChoose"] is True and chart["base"] == "associatif"
    accounting.choose_base(db_session, TRESORIER, "general")
    chart = accounting.chart(db_session, TRESORIER)
    assert chart["baseToChoose"] is False and chart["base"] == "general"
    by_number = {a["number"]: a for a in chart["accounts"]}
    assert "756" not in by_number and "754" not in by_number
    assert by_number["706"]["label"] == "Prestations de services" and "COTISATION" in by_number["706"]["keywords"]
    assert by_number["411"]["label"] == "Clients" and {"615", "661", "708"} <= set(by_number)
    with pytest.raises(AccountingError):
        accounting.choose_base(db_session, TRESORIER, "autre")
    with pytest.raises(PermissionError):
        accounting.choose_base(db_session, Member(person_id=3, org_id=1, name="Léa", is_treasurer=False), "general")


def test_associative_choice_keeps_the_default_chart(accounting, db_session):
    assert accounting.choose_base(db_session, TRESORIER, "associatif") == []
    chart = accounting.chart(db_session, TRESORIER)
    assert chart["base"] == "associatif" and chart["baseToChoose"] is False
    assert {"754", "756"} <= {a["number"] for a in chart["accounts"]}


def test_switch_to_general_moves_subscriptions_and_leaves_closed_seasons(accounting, finances, db_session):
    """Une organisation qui a déjà classé (ASC) : 756 → 706 et 7561 → 7061
    avec leurs lignes ; un libellé renommé reste ; une saison clôturée ne
    bouge pas, son compte devient inactif ; l'essai n'écrit rien."""
    import datetime as dt

    from finances.models import FinClosing

    org = TRESORIER.org_id
    accounts = {a.number: a for a in accounting.accounts(db_session, org)}
    accounts["613"].label = "Location du dojo"
    sub = accounting.create_account(db_session, TRESORIER, {"number": "7561", "label": "Stages", "nature": "recette", "keywords": ["STAGE"]})
    rows = {r["label"]: r for r in finances.get_ledger(db_session, TRESORIER)["rows"]}
    hello, mystere, amazon2 = rows["VIR HELLOASSO"], rows["PRLV MYSTERE"], rows["CB 0310 AMAZON 0011 CB*9481"]
    accounting.set_lines(db_session, TRESORIER, hello["id"], [{"accountId": accounts["756"].id, "amount": 259800}], follow=False)
    accounting.set_lines(db_session, TRESORIER, mystere["id"], [{"accountId": accounts["754"].id, "amount": -1200}], follow=False)
    accounting.set_lines(db_session, TRESORIER, amazon2["id"], [{"accountId": sub["id"], "amount": -1500}], follow=False)
    # Jusqu'au 19/09/2025 c'est clôturé : la ligne HelloAsso (18/09) y reste en 756.
    db_session.add(FinClosing(org_id=org, season_id=1, start_date=dt.date(2025, 9, 1), end_date=dt.date(2025, 9, 19), result=0, balances=[]))
    db_session.commit()

    dry = accounting.apply_base(db_session, org, "general", dry_run=True)
    assert any(line.startswith("756 ") for line in dry)
    assert accounting.base(db_session, org) is None and "756" in {a.number for a in accounting.accounts(db_session, org, active_only=True)}

    changes = accounting.apply_base(db_session, org, "general")
    assert changes == dry
    by_number = {a.number: a for a in accounting.accounts(db_session, org)}
    assert by_number["756"].active is False and "754" not in by_number and "7561" not in by_number
    assert by_number["7061"].label == "Stages" and by_number["7061"].keywords == ["STAGE"]
    assert by_number["613"].label == "Location du dojo" and by_number["616"].label == "Primes d'assurance"
    rows = {r["label"]: r for r in finances.get_ledger(db_session, TRESORIER)["rows"]}
    assert rows["VIR HELLOASSO"]["account"]["number"] == "756"
    assert rows["CB 0310 AMAZON 0011 CB*9481"]["account"]["number"] == "7061"
    assert accounting.base(db_session, org) == "general"


def test_switch_to_general_can_take_closed_seasons_too(accounting, finances, db_session):
    """Seb, 11/12, pour ASC : toutes les saisons au même plan ; la ligne d'une
    saison clôturée passe aussi et 756 disparaît."""
    import datetime as dt

    from finances.models import FinClosing

    org = TRESORIER.org_id
    accounts = {a.number: a for a in accounting.accounts(db_session, org)}
    hello = next(r for r in finances.get_ledger(db_session, TRESORIER)["rows"] if r["label"] == "VIR HELLOASSO")
    accounting.set_lines(db_session, TRESORIER, hello["id"], [{"accountId": accounts["756"].id, "amount": 259800}], follow=False)
    db_session.add(FinClosing(org_id=org, season_id=1, start_date=dt.date(2025, 9, 1), end_date=dt.date(2025, 9, 30), result=0, balances=[]))
    db_session.commit()
    accounting.apply_base(db_session, org, "general", closed_too=True)
    assert "756" not in {a.number for a in accounting.accounts(db_session, org)}
    hello = next(r for r in finances.get_ledger(db_session, TRESORIER)["rows"] if r["label"] == "VIR HELLOASSO")
    assert hello["account"]["number"] == "706"
