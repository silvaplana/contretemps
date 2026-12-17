"""Importation automatique de pièces, étape 2 (spec/modules/import-auto-pieces.md) : éteint
par défaut, un import dont la source est un dossier de Docs crée une pièce
À valider par nouveau fichier, reliée au fichier sans le déplacer ; « Voir »,
la poubelle qui garde les pièces, les écoles étanches."""

import io
from datetime import datetime, timezone

import pytest
from conftest import entetes_session

from app import main
from comptes import Comptes, roles
from documents.ports import Member
from ecoles import Ecoles
from registry import activation

pytestmark = pytest.mark.rbac_reel


@pytest.fixture()
def asc(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(main.notes_frais_client.stockage, "root", tmp_path / "notes")
    monkeypatch.setattr(main.documents_client.storage, "root", tmp_path / "docs")
    ecole = Ecoles().create(db_session, nom="ASC La Ciotat", code_postal="13600")
    activation.set_enabled(db_session, ecole.id, main.MODULES, "auto_import", True)
    tresorier = Comptes().create(db_session, ecole_id=ecole.id, role="admin", nom="Dho", prenom="Julia", email="julia@test.fr")
    Comptes().ajouter_role(db_session, tresorier, roles.TRESORIER)
    qui = Member(person_id=tresorier.id, org_id=ecole.id, display_name="Julia", is_admin=True,
                 groups=frozenset({"role:admin", "role:tresorier"}))
    dossier = main.documents_client.create_folder(db_session, qui, "private", None, "FACTURES")
    main.documents_client.upload(db_session, qui, "private", dossier["id"], "Facture Wix.pdf", io.BytesIO(b"%PDF-1.4 wix"))
    main.documents_client.upload(db_session, qui, "private", dossier["id"], "notes.txt", io.BytesIO(b"pas une piece"))
    return {"ecole": ecole, "tresorier": tresorier, "dossier": dossier["id"], "qui": qui}


def test_eteint_par_defaut(client, db_session):
    ecole = Ecoles().create(db_session, nom="Contretemps", code_postal="83330")
    assert "auto_import" in activation.disabled(db_session, ecole.id)
    tresorier = Comptes().create(db_session, ecole_id=ecole.id, role="admin", nom="A", prenom="B", email="b@test.fr")
    Comptes().ajouter_role(db_session, tresorier, roles.TRESORIER)
    assert client.get("/auto-import", headers=entetes_session(tresorier)).status_code == 404


def test_un_import_depuis_docs(client, db_session, asc):
    """Seb, 16/12 : A TRAITER est le dossier de dépôt, lu avec ses sous-dossiers.
    La pièce est proposée À valider, le fichier attend dans la source ; à la
    validation il est rangé à sa place et quitte la source (déplacé)."""
    from documents.models import DocNode
    from notes_frais.models import ENVOYEE, NoteFrais, PieceJustificative

    h = entetes_session(asc["tresorier"])
    sous = main.documents_client.create_folder(db_session, asc["qui"], "private", asc["dossier"], "JUIN")
    main.documents_client.upload(db_session, asc["qui"], "private", sous["id"], "Ticket.jpg", io.BytesIO(b"jpg"))
    regle = client.post("/auto-import", headers=h).json()
    regle = client.put(f"/auto-import/{regle['id']}", headers=h, json={
        **{k: regle[k] for k in ("name", "active", "season_id", "frequency", "at_time")},
        "name": "Factures", "nature": "achat", "source_kind": "docs", "source_ref": asc["dossier"],
        "source_path": "FACTURES",
    }).json()

    # La ligne « 2 nouveaux fichiers dans Docs › FACTURES » : listés, rien de lu ni de créé.
    assert client.get("/auto-import-pending", headers=h).json() == [
        {"rule_id": regle["id"], "name": "Factures", "place": "Docs › FACTURES", "count": 2}]
    assert db_session.query(NoteFrais).count() == 0

    assert client.post("/auto-import-pending/import", headers=h).json() == {"created": 2}
    assert client.get("/auto-import-pending", headers=h).json() == []
    note = db_session.query(NoteFrais).order_by(NoteFrais.id).first()
    piece = db_session.query(PieceJustificative).filter_by(nom="Facture Wix.pdf").one()
    assert note.statut == ENVOYEE and note.nature == "achat"
    assert (piece.linked, piece.doc_node_id) == (False, None)  # une copie de travail, rien de rangé
    wix = db_session.query(DocNode).filter_by(parent_id=asc["dossier"], name="Facture Wix.pdf").one()

    # À valider : le nom et le dossier proposés.
    ligne = next(n for n in client.get("/notes-frais/tresorerie?filtre=achat", headers=h).json()["notes"] if n["id"] == piece.depense.note_id)
    assert ligne["nom_propose"].endswith("Facture Achat 0,00.pdf") and ligne["rangement"]

    # Un second passage ne recrée rien, le fichier attend toujours dans la source.
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 0
    assert db_session.get(DocNode, wix.id).deleted_at is None

    # Validée : rangée et renommée, puis retirée de la source.
    note_id = piece.depense.note_id
    assert client.patch(f"/notes-frais/notes/{note_id}", headers=h, json={"fournisseur": "Wix", "montant_centimes": 1990,
                                                                        "date": "2026-11-02"}).status_code == 200
    assert client.post(f"/notes-frais/notes/{note_id}/valider", headers=h).status_code == 200
    db_session.expire_all()
    piece = db_session.get(PieceJustificative, piece.id)
    rangee = db_session.get(DocNode, piece.doc_node_id)
    assert rangee.name == "2026-11-02 Facture Wix 19,90.pdf" and rangee.parent_id != asc["dossier"]
    assert db_session.get(DocNode, wix.id).deleted_at is not None
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 0

    liste = client.get("/auto-import", headers=h).json()
    assert [(r["name"], r["pieces"]) for r in liste["rules"]] == [("Factures", 2)]

    # La poubelle efface l'import, jamais la pièce.
    assert client.delete(f"/auto-import/{regle['id']}", headers=h).status_code == 204
    assert client.get("/auto-import", headers=h).json()["rules"] == []
    assert db_session.query(NoteFrais).count() == 2


def test_source_dossier_sans_destination_et_boite_mail_avec(client, db_session, asc):
    """Seb, 21/11 : une source dossier n'a pas de destination (rangée à la
    validation) ; seules HelloAsso et la boîte mail en ont une."""
    h = entetes_session(asc["tresorier"])
    archive = main.documents_client.create_folder(db_session, asc["qui"], "private", None, "ARCHIVES")
    regle = client.post("/auto-import", headers=h, json={
        "name": "Copie", "source_kind": "docs", "source_ref": asc["dossier"], "target_kind": "docs",
        "target_ref": archive["id"],
    }).json()
    assert (regle["target_kind"], regle["target_ref"]) == ("none", None)
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 1
    from documents.models import DocNode

    assert db_session.query(DocNode).filter_by(parent_id=archive["id"]).count() == 0
    refus = client.put(f"/auto-import/{regle['id']}", headers=h, json={"source_kind": "mail", "target_kind": "none"})
    assert refus.status_code == 422


def test_une_vente_depuis_docs(client, db_session, asc):
    """Les ventes existent dans Pièces (financier.md §8.12) : plus d'attente."""
    from notes_frais.models import NoteFrais

    h = entetes_session(asc["tresorier"])
    regle = client.post("/auto-import", headers=h, json={"nature": "vente", "source_ref": asc["dossier"]}).json()
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 1
    assert db_session.query(NoteFrais).one().nature == "vente"


def test_heure_du_passage():
    from auto_import.models import AutoImportRule
    from auto_import.service import due

    regle = AutoImportRule(active=True, frequency="daily", at_time="07:00", last_run_at=None)
    matin = datetime(2026, 11, 20, 5, 30, tzinfo=timezone.utc)  # 6 h 30 à Paris
    assert not due(regle, matin)
    assert due(regle, datetime(2026, 11, 20, 6, 5, tzinfo=timezone.utc))
    regle.last_run_at = datetime(2026, 11, 20, 6, 5)
    assert not due(regle, datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc))
    assert due(regle, datetime(2026, 11, 21, 6, 5, tzinfo=timezone.utc))
    regle.frequency = "hourly"
    assert due(regle, datetime(2026, 11, 20, 7, 5, tzinfo=timezone.utc))


def test_ecoles_etanches(client, db_session, asc):
    autre = Ecoles().create(db_session, nom="Le Beausset", code_postal="83330")
    activation.set_enabled(db_session, autre.id, main.MODULES, "auto_import", True)
    voisin = Comptes().create(db_session, ecole_id=autre.id, role="admin", nom="X", prenom="Y", email="y@test.fr")
    Comptes().ajouter_role(db_session, voisin, roles.TRESORIER)
    regle = client.post("/auto-import", headers=entetes_session(asc["tresorier"])).json()
    h = entetes_session(voisin)
    assert client.get("/auto-import", headers=h).json()["rules"] == []
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).status_code == 404


class FauxKDrive:
    """Un kDrive en mémoire, partagé par tous les clients du test."""

    fichiers: dict = {}

    def __init__(self, provider, address, secret, drive_ref):
        pass

    def check(self):
        pass

    def list(self, path=""):
        from drives.providers import Entry

        fichiers = [Entry(name=p.rsplit("/", 1)[-1], path=p, is_dir=False) for p in sorted(self.fichiers)
                    if p.rsplit("/", 1)[0] == path]
        dossiers = sorted({p[len(path) + 1:].split("/")[0] for p in self.fichiers
                           if p.startswith(path + "/") and p[len(path) + 1:].count("/")})
        return [Entry(name=d, path=f"{path}/{d}", is_dir=True) for d in dossiers] + fichiers

    def read(self, path):
        return self.fichiers[path]

    def write(self, folder, name, content, mime="application/octet-stream"):
        self.fichiers[f"{folder}/{name}"] = content
        return f"{folder}/{name}"

    def trash(self, path):
        self.fichiers.pop(path)

    def rename(self, path, name):
        nouveau = f"{path.rsplit('/', 1)[0]}/{name}"
        self.fichiers[nouveau] = self.fichiers.pop(path)
        return nouveau


def test_un_drive_en_source(client, db_session, asc, monkeypatch):
    """Un dossier de kDrive en source, sous-dossiers compris : la pièce attend
    À valider, le fichier reste dans la source ; validée, elle est rangée puis
    le fichier part à la corbeille du drive (Seb, 16/12)."""
    from drives import DriveAccount
    from notes_frais.models import PieceJustificative

    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/Orange.pdf": b"%PDF-1.4 orange", "A TRAITER/lisez.txt": b"x",
                                                 "A TRAITER/JUIN/Free.pdf": b"%PDF-1.4 free"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])

    lu = client.post("/auto-import", headers=h, json={
        "name": "kDrive", "source_kind": "drive", "source_ref": drive.id, "source_path": "A TRAITER"}).json()
    nouveaux = client.get("/auto-import-pending", headers=h).json()
    assert [(n["place"], n["count"]) for n in nouveaux] == [(f"{drive.name} › A TRAITER", 2)]
    assert client.post(f"/auto-import/{lu['id']}/run", headers=h).json()["created"] == 2
    piece = db_session.query(PieceJustificative).filter_by(nom="Orange.pdf").one()
    assert (piece.linked, piece.drive_id, piece.doc_node_id) == (False, None, None)
    assert "A TRAITER/Orange.pdf" in FauxKDrive.fichiers  # attend dans la source
    contenu = client.get(f"/notes-frais/pieces/{piece.id}", headers=h)
    assert contenu.status_code == 200 and contenu.content == b"%PDF-1.4 orange"
    assert client.post(f"/auto-import/{lu['id']}/run", headers=h).json()["created"] == 0

    note_id = piece.depense.note_id
    assert client.patch(f"/notes-frais/notes/{note_id}", headers=h, json={"fournisseur": "Orange", "montant_centimes": 3999,
                                                                        "date": "2026-11-03"}).status_code == 200
    assert client.post(f"/notes-frais/notes/{note_id}/valider", headers=h).status_code == 200
    assert sorted(FauxKDrive.fichiers) == ["A TRAITER/JUIN/Free.pdf", "A TRAITER/lisez.txt"]  # déplacé, pas copié
    db_session.expire_all()
    assert db_session.get(PieceJustificative, piece.id).doc_node_id is not None

    # Un drive déconnecté : l'import attend avec un message.
    db_session.delete(db_session.get(DriveAccount, drive.id))
    db_session.commit()
    assert "drive" in client.post(f"/auto-import/{lu['id']}/run", headers=h).json()["message"]


class FausseBoite:
    """Une boîte de réception en mémoire : un mail par entrée."""

    def __init__(self, mails):
        self.mails = mails
        self.lus = []

    def list(self, folder="inbox", before=None, query=""):
        return {"messages": [{k: m[k] for k in ("uid", "subject", "from", "date", "snippet", "hasAttachments")}
                             for m in self.mails], "hasMore": False}

    def peek(self, folder, uid):
        m = next(m for m in self.mails if m["uid"] == uid)
        return {"messageId": f"<{uid}@test>", "attachments": [
            {"index": i, "filename": n, "contentType": t, "size": len(c)} for i, (n, t, c) in enumerate(m["pj"])]}

    def attachment(self, folder, uid, index):
        n, t, c = next(m for m in self.mails if m["uid"] == uid)["pj"][index]
        return c, n, t


def test_une_boite_mail_en_source(client, db_session, asc, monkeypatch):
    """Étape 5 (§4.1) : sans pièce jointe, ignoré ; avec, une pièce si
    l'objet ou l'expéditeur répond ; jamais sans destination ; un prof de
    l'école donne Honoraires."""
    from comptes.models import EmailCompte
    from notes_frais.models import NoteFrais

    prof = Comptes().create(db_session, ecole_id=asc["ecole"].id, role="professeur", nom="Boyer", prenom="Léa", email="lea@test.fr")
    assert db_session.query(EmailCompte).filter_by(compte_id=prof.id).count() == 1
    pdf = ("Facture.pdf", "application/pdf", b"%PDF-1.4 a")
    mail = lambda uid, sujet, de, pj: {"uid": uid, "subject": sujet, "from": [{"name": "", "address": de}],  # noqa: E731
                                       "date": "2026-11-18T09:00:00+00:00", "snippet": "", "hasAttachments": bool(pj), "pj": pj}
    boite = FausseBoite([
        mail(1, "Votre facture Wix", "billing@wix.com", [pdf, ("logo.txt", "text/plain", b"x")]),
        mail(2, "Bonjour", "ami@test.fr", [("photo.pdf", "application/pdf", b"%PDF-1.4 b")]),
        mail(3, "Facture sans pièce jointe", "billing@wix.com", []),
        mail(4, "Mes cours d'octobre", "lea@test.fr", [("Octobre.pdf", "application/pdf", b"%PDF-1.4 c")]),
    ])
    monkeypatch.setattr(main.core.mail_connection, "client", lambda db, org, box=None: boite)
    h = entetes_session(asc["tresorier"])
    regle = client.post("/auto-import", headers=h, json={
        "name": "Boîte", "source_kind": "mail", "source_ref": 1, "target_kind": "docs", "target_ref": asc["dossier"],
        "mail_need_amount": False}).json()

    run = client.post(f"/auto-import/{regle['id']}/run", headers=h).json()
    assert run["created"] == 2
    notes = {n.nature for n in db_session.query(NoteFrais)}
    assert notes == {"achat", "honoraires"}
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 0


def test_versements_helloasso(client, db_session, asc, monkeypatch):
    """Étape 6 (§4.2) : un versement = les paiements versés le même jour ;
    une vente À valider par versement, une ligne par compte d'après la
    formule ; une adhésion en 3 fois compte dans chaque versement qui a versé
    une échéance ; le PDF reconstitué n'est déposé qu'avec une destination."""
    from documents.models import DocNode
    from helloasso.models import HelloAssoRegistration
    from notes_frais.models import Depense, NoteFrais

    def paiement(montant, jour, versement, echeance=None, etat="CashedOut"):
        return {"amount": montant, "date": jour, "state": "Authorized", "means": "Card", "installment": echeance,
                "cash_out_state": etat, "cash_out_date": versement}

    def inscrit(item, nom, formule, paiements):
        db_session.add(HelloAssoRegistration(
            org_id=asc["ecole"].id, season_id=1, item_id=item, order_id=item, first_name=nom, last_name="X",
            tier_name=formule, amount=sum(p["amount"] for p in paiements), state="Processed", payments=paiements))

    inscrit("1", "Ali", "Adhésion adulte", [paiement(10600, "2026-09-20", "2026-10-10")])
    inscrit("2", "Bea", "Adhésion en 3 fois", [
        paiement(10000, "2026-09-21", "2026-10-10", 1), paiement(10000, "2026-10-21", "2026-11-10", 2),
        paiement(10000, "2026-11-21", None, 3, etat="MoneyIn")])
    inscrit("3", "Cid", "Stage", [paiement(2000, "2026-10-25", "2026-11-10")])
    db_session.commit()

    # Seb, 20 novembre : « Regarder maintenant » finissait en 502 ; chaque PDF
    # reconstitué partait à la lecture payante (lente). Jamais pour HelloAsso.
    from notes_frais.service import NotesDeFrais

    monkeypatch.setattr(NotesDeFrais, "lecture_disponible", property(lambda self: True))

    def jamais(*args, **kwargs):
        raise AssertionError("une pièce reconstituée ne se lit pas")

    monkeypatch.setattr(main.notes_frais_client, "lire_ticket", jamais)
    h = entetes_session(asc["tresorier"])
    client.get("/finances/chart", headers=h)  # le plan comptable de l'école
    infos = client.get("/auto-import-helloasso", headers=h).json()
    assert infos["formulas"] == ["Adhésion adulte", "Adhésion en 3 fois", "Stage"]
    comptes = infos["accounts"]
    cotisations = next(c["id"] for c in comptes if c["code"] == "756")
    autre = next(c["id"] for c in comptes if c["code"] == "758")
    regle = client.post("/auto-import", headers=h, json={
        "name": "HelloAsso", "nature": "vente", "source_kind": "helloasso", "target_kind": "docs",
        "target_ref": asc["dossier"],
        "helloasso_accounts": {"Adhésion adulte": cotisations, "Adhésion en 3 fois": cotisations, "Stage": autre}}).json()

    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 2
    ventes = db_session.query(NoteFrais).order_by(NoteFrais.id).all()
    assert [v.nature for v in ventes] == ["vente", "vente"]
    lignes = [sorted((d.categorie_id, d.montant_centimes) for d in db_session.query(Depense).filter_by(note_id=v.id))
              for v in ventes]
    assert lignes == [[(cotisations, 20600)], sorted([(cotisations, 10000), (autre, 2000)])]
    noms = {n.name for n in db_session.query(DocNode).filter_by(parent_id=asc["dossier"])}
    assert "Versement HelloAsso 2026-10-10 (reconstituée par l'appli).pdf" in noms
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 0

    # Sans destination : la vente, sans fichier inventé.
    sans = client.post("/auto-import", headers=h, json={"name": "Sans", "nature": "vente", "source_kind": "helloasso"}).json()
    avant = db_session.query(DocNode).count()
    assert client.post(f"/auto-import/{sans['id']}/run", headers=h).json()["created"] == 2
    assert db_session.query(DocNode).count() == avant


def test_pdf_versement_affiche_les_euros_et_son_nom():
    """Le PDF reconstitué montre « € » (pas « · ») et porte un titre lisible
    (sinon la visionneuse affiche un identifiant)."""
    import pymupdf
    from datetime import date

    from auto_import.helloasso_source import Payment, pdf

    data = pdf(date(2026, 2, 9), [Payment("Jules Martin", "Cotisation", 10000, 1, "2025-11-09", date(2026, 2, 9))])
    doc = pymupdf.open(stream=data, filetype="pdf")
    texte = doc[0].get_text()
    assert "100,00 €" in texte and "Jules Martin — Cotisation" in texte
    assert doc.metadata["title"] == "Versement HelloAsso du 09/02/2026 (reconstituée par l'appli)"


def test_versements_helloasso_licences_et_remboursements(client, db_session, asc):
    """Seb, 20 novembre (§4.2) : la part licence de la formule, prise sur le
    premier paiement, va au compte des licences à reverser (ajouté au plan
    s'il manque) ; un paiement remboursé après versement compte dans son
    versement, et son remboursement vient en moins dans le versement suivant."""
    from finances.models import FinChartAccount
    from helloasso.models import HelloAssoRegistration
    from notes_frais.models import Depense, NoteFrais

    def paiement(montant, jour, versement, echeance=None, etat="Authorized", rembourse=None):
        return {"amount": montant, "date": jour, "state": etat, "means": "Card", "installment": echeance,
                "cash_out_state": "CashedOut", "cash_out_date": versement, "refunded_on": rembourse}

    def inscrit(item, nom, formule, paiements):
        db_session.add(HelloAssoRegistration(
            org_id=asc["ecole"].id, season_id=1, item_id=item, order_id=item, first_name=nom, last_name="X",
            tier_name=formule, amount=sum(p["amount"] for p in paiements), state="Processed", payments=paiements))

    inscrit("1", "Ali", "Adhésion", [paiement(10000, "2026-09-20", "2026-10-10")])
    inscrit("2", "Bea", "Adhésion", [paiement(4000, "2026-09-21", "2026-10-10", 1), paiement(15000, "2026-10-21", "2026-11-10", 2)])
    inscrit("3", "Cid", "Adhésion", [paiement(10000, "2026-09-22", "2026-10-10", etat="Refunded", rembourse="2026-10-15")])
    db_session.commit()

    h = entetes_session(asc["tresorier"])
    client.get("/finances/chart", headers=h)
    infos = client.get("/auto-import-helloasso", headers=h).json()
    assert infos["licence_account"] is None
    licence = client.post("/auto-import-helloasso/licence-account", headers=h).json()
    assert licence["libelle"] == "Licences FFST à reverser" and licence["code"].startswith("467")
    assert db_session.query(FinChartAccount).filter_by(org_id=asc["ecole"].id, number=licence["code"], active=True).one()
    assert client.get("/auto-import-helloasso", headers=h).json()["licence_account"] == licence
    cotisations = next(c["id"] for c in infos["accounts"] if c["code"] == "756")
    regle = client.post("/auto-import", headers=h, json={
        "name": "HelloAsso", "nature": "vente", "source_kind": "helloasso",
        "helloasso_accounts": {"Adhésion": cotisations}, "helloasso_licences": {"Adhésion": 2400}}).json()

    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 2
    ventes = db_session.query(NoteFrais).order_by(NoteFrais.id).all()
    lignes = [sorted((d.categorie_id, d.montant_centimes) for d in db_session.query(Depense).filter_by(note_id=v.id))
              for v in ventes]
    # 10/10 : Ali 100 + Bea 40 (1re échéance) + Cid 100 ; 3 licences de 24.
    # 10/11 : Bea 150 (2e échéance, sans licence), Cid remboursé 100 dont 24 de licence.
    assert lignes[0] == sorted([(cotisations, 24000 - 7200), (licence["id"], 7200)])
    assert lignes[1] == sorted([(cotisations, 15000 - 7600), (licence["id"], -2400)])
    assert sum(m for _, m in lignes[1]) == 5000  # ce que HelloAsso a viré


def test_choisir_sur_un_drive(client, db_session, asc, monkeypatch):
    """« + › Choisir sur un drive » (Seb, 16/12) : parcourir Docs ou un drive,
    cocher des fichiers ; chacun devient une pièce À valider ; un fichier déjà
    pris est grisé ; validée, la pièce est rangée et le fichier quitte le drive."""
    from notes_frais.models import ENVOYEE, NoteFrais

    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"COMPTA/Orange.pdf": b"%PDF-1.4 orange", "COMPTA/lisez.txt": b"x",
                                                 "COMPTA/2025/Free.pdf": b"%PDF-1.4 free"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])

    racine = client.get("/auto-import-browse", headers=h, params={"drive_id": drive.id, "folder": "COMPTA"}).json()
    assert racine == {"folders": [{"ref": "COMPTA/2025", "name": "2025"}],
                      "files": [{"key": f"drive:{drive.id}:COMPTA/Orange.pdf", "name": "Orange.pdf", "done": False}]}
    cle = racine["files"][0]["key"]
    cree = client.post("/auto-import-browse/pick", headers=h, json={"keys": [cle]}).json()
    [note] = cree["notes"]
    assert note["statut"] == ENVOYEE and note["nom_propose"]
    assert client.get("/auto-import-browse", headers=h, params={"drive_id": drive.id, "folder": "COMPTA"}).json()["files"][0]["done"]
    assert client.post("/auto-import-browse/pick", headers=h, json={"keys": [cle]}).json()["notes"] == []
    assert client.get("/auto-import", headers=h).json()["rules"] == []  # l'import caché ne se montre pas

    assert client.patch(f"/notes-frais/notes/{note['id']}", headers=h, json={"fournisseur": "Orange", "montant_centimes": 3999,
                                                                           "date": "2026-11-03"}).status_code == 200
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=h).status_code == 200
    assert "COMPTA/Orange.pdf" not in FauxKDrive.fichiers

    # Docs : la racine montre ses dossiers, un dossier ses fichiers.
    docs = client.get("/auto-import-browse", headers=h).json()
    assert {"ref": str(asc["dossier"]), "name": "FACTURES"} in docs["folders"]
    factures = client.get("/auto-import-browse", headers=h, params={"folder": str(asc["dossier"])}).json()
    assert [f["name"] for f in factures["files"]] == ["Facture Wix.pdf"]
    assert len(client.post("/auto-import-browse/pick", headers=h, json={"keys": [factures["files"][0]["key"]]}).json()["notes"]) == 1
    assert db_session.query(NoteFrais).count() == 2


def test_a_traiter_puis_a_valider(client, db_session, asc, monkeypatch):
    """Puces À traiter et À valider (Seb, 17/12) : un seul dossier d'entrée pour
    toutes les saisons, Docs ou un drive ; À traiter liste ses fichiers sans rien
    lire ; « Traiter » en fait des pièces À valider ; un fichier traité quitte
    À traiter ; l'import d'un dossier ne le reprend pas."""
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/Orange.pdf": b"%PDF-1.4 orange", "A TRAITER/lisez.txt": b"x",
                                                 "A TRAITER/JUIN/Free.pdf": b"%PDF-1.4 free"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])

    vide = client.get("/auto-import-inbox", headers=h).json()
    assert vide["place"] is None and vide["files"] == []
    assert client.put("/auto-import-inbox", headers=h, json={"drive_id": 999, "path": "A TRAITER"}).status_code == 404
    etat = client.put("/auto-import-inbox", headers=h, json={"drive_id": drive.id, "path": "A TRAITER"}).json()
    assert etat["place"].endswith("› A TRAITER") and etat["drive_id"] == drive.id
    assert sorted(f["name"] for f in etat["files"]) == ["Free.pdf", "Orange.pdf"]
    assert client.get("/auto-import", headers=h).json()["rules"] == []  # le dossier d'entrée n'est pas un import

    ouvert = client.get("/auto-import-browse/file", headers=h, params={"key": etat["files"][0]["key"]})
    assert ouvert.status_code == 200 and ouvert.content.startswith(b"%PDF")

    # Un import du même dossier ne reprend pas un fichier déjà traité.
    orange = next(f["key"] for f in etat["files"] if f["name"] == "Orange.pdf")
    [note] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [orange]}).json()["notes"]
    assert [f["name"] for f in client.get("/auto-import-inbox", headers=h).json()["files"]] == ["Free.pdf"]
    a_valider = client.get("/notes-frais/tresorerie?filtre=a_valider", headers=h).json()["notes"]
    assert [n["id"] for n in a_valider] == [note["id"]]
    regle = client.post("/auto-import", headers=h).json()
    client.put(f"/auto-import/{regle['id']}", headers=h, json={
        **{k: regle[k] for k in ("name", "active", "season_id", "frequency", "at_time")},
        "source_kind": "drive", "source_ref": drive.id, "source_path": "A TRAITER"})
    assert client.post(f"/auto-import/{regle['id']}/run", headers=h).json()["created"] == 1  # Free seulement

    # Docs aussi, et une pièce mise « plus tard » n'est plus À valider (elle est À trancher).
    docs = client.put("/auto-import-inbox", headers=h, json={"folder_id": asc["dossier"], "path": "FACTURES"}).json()
    assert docs["place"] == "Docs › FACTURES" and [f["name"] for f in docs["files"] if f["place"] == "Docs › FACTURES"] == ["Facture Wix.pdf"]
    assert client.post(f"/notes-frais/notes/{note['id']}/plus-tard", headers=h).status_code == 200
    plus_tard = {n["id"]: n["plus_tard"] for n in client.get("/notes-frais/tresorerie?filtre=a_valider", headers=h).json()["notes"]}
    assert plus_tard[note["id"]]  # l'écran la laisse à À trancher
    assert client.get("/notes-frais/tresorerie/compteurs", headers=h).json()["a_valider"] == 1  # Free


def test_le_rangement_propose_donne_le_dossier_a_traiter(client, db_session, asc, monkeypatch):
    """Bug Seb 17/12 : un bulletin déposé dans le A TRAITER créé par « Rangement
    des pièces » n'apparaissait pas dans À traiter, qui n'avait pas de dossier
    d'entrée. Le rangement proposé le règle (s'il n'y en a pas déjà un)."""
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"ASC La Ciotat/A TRAITER/Bulletin.pdf": b"%PDF-1.4 paie"})
    monkeypatch.setattr(main.notes_frais_client.ports, "creer_dossiers", lambda *args: None)
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])

    assert client.post("/notes-frais/rangement", headers=h, json={"drive_id": drive.id, "base": "ASC La Ciotat"}).status_code == 200
    etat = client.get("/auto-import-inbox", headers=h).json()
    assert etat["drive_id"] == drive.id and etat["place"].endswith("ASC La Ciotat › A TRAITER")
    assert [f["name"] for f in etat["files"]] == ["Bulletin.pdf"]

    # Un dossier d'entrée déjà choisi n'est pas remplacé.
    client.put("/auto-import-inbox", headers=h, json={"folder_id": asc["dossier"], "path": "FACTURES"})
    client.post("/notes-frais/rangement", headers=h, json={"drive_id": drive.id, "base": "ASC La Ciotat"})
    assert client.get("/auto-import-inbox", headers=h).json()["place"] == "Docs › FACTURES"


def test_une_piece_annulee_revient_dans_a_traiter(client, db_session, asc, monkeypatch):
    """Seb, 17/12 : un bulletin traité puis « Annuler cette pièce » doit
    revenir dans À traiter pour être traité de nouveau."""
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/Bulletin.pdf": b"%PDF-1.4 paie"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])
    [fichier] = client.put("/auto-import-inbox", headers=h, json={"drive_id": drive.id, "path": "A TRAITER"}).json()["files"]
    [note] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [fichier["key"]]}).json()["notes"]
    assert client.get("/auto-import-inbox", headers=h).json()["files"] == []
    assert client.delete(f"/notes-frais/notes/{note['id']}", headers=h).status_code in (200, 204)
    assert [f["name"] for f in client.get("/auto-import-inbox", headers=h).json()["files"]] == ["Bulletin.pdf"]
    assert len(client.post("/auto-import-browse/pick", headers=h, json={"keys": [fichier["key"]]}).json()["notes"]) == 1


def test_relire_une_piece_non_lue(client, db_session, asc, monkeypatch):
    """Seb, 17/12 : un bulletin déposé revient en Achat, « Montant ? », sans
    que l'écran dise pourquoi. « Relire le fichier » donne la raison de
    l'échec ; quand la lecture marche, la pièce est refaite d'après elle et le
    fichier reste traité (pas de retour dans À traiter)."""
    from notes_frais.ports import LectureImpossible, TicketLu

    class Lecteur:
        actif = True
        lu = None

        def lire(self, db, org_id, contenu, type_mime, categories, nom=""):
            if self.lu is None:
                raise LectureImpossible("Le plafond mensuel de l'assistant est atteint : remplissez à la main.")
            return TicketLu(**self.lu)

    lecteur = Lecteur()
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/Bulletin.pdf": b"%PDF-1.4 paie"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])
    [fichier] = client.put("/auto-import-inbox", headers=h, json={"drive_id": drive.id, "path": "A TRAITER"}).json()["files"]
    [note] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [fichier["key"]]}).json()["notes"]
    lue = client.get("/notes-frais/tresorerie?filtre=a_valider", headers=h).json()["notes"][0]
    assert lue["id"] == note["id"] and lue["depenses"][0]["lue_par_ia"] is False

    echec = client.post(f"/notes-frais/notes/{note['id']}/relire", headers=h)
    assert echec.status_code == 422 and "plafond" in echec.json()["detail"]

    lecteur.lu = dict(date="2026-11-30", montant_centimes=57946, commercant="Urssaf", description="Bulletin de novembre")
    refaite = client.post(f"/notes-frais/notes/{note['id']}/relire", headers=h)
    assert refaite.status_code == 200, refaite.text
    assert refaite.json()["total_centimes"] == 57946 and refaite.json()["id"] != note["id"]
    ids = [n["id"] for n in client.get("/notes-frais/tresorerie?filtre=a_valider", headers=h).json()["notes"]]
    assert ids == [refaite.json()["id"]]
    assert client.get("/auto-import-inbox", headers=h).json()["files"] == []
    # Seb, 17/12 : après « Relire », la pièce disait « Même fichier que la pièce n° 8 », l'ancienne, défaite.
    assert refaite.json()["doublon_de"] is None
    assert client.get("/notes-frais/tresorerie?filtre=a_valider", headers=h).json()["notes"][0]["doublon_de"] is None


def test_un_fichier_du_drive_qui_n_est_pas_un_pdf_le_dit(client, db_session, asc, monkeypatch):
    """Seb, 17/12 : le bulletin lisible revient non lu. Si le drive rend
    autre chose que le PDF, « Relire le fichier » le dit."""
    from notes_frais.ports import TicketLu

    class Lecteur:
        actif = True

        def lire(self, db, org_id, contenu, type_mime, categories, nom=""):
            return TicketLu(date="2026-11-30", montant_centimes=100, commercant="X", categorie=None, description="d")

    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", Lecteur())
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/Bulletin.pdf": b'{"result":"success"}'})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])
    [fichier] = client.put("/auto-import-inbox", headers=h, json={"drive_id": drive.id, "path": "A TRAITER"}).json()["files"]
    [note] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [fichier["key"]]}).json()["notes"]
    echec = client.post(f"/notes-frais/notes/{note['id']}/relire", headers=h)
    assert echec.status_code == 422 and "pas un vrai PDF" in echec.json()["detail"]


def test_le_trombone_ne_montre_jamais_le_fichier_d_une_piece_annulee(client, db_session, asc, monkeypatch):
    """Seb, 17/12 : le trombone de la facture de pizza ouvrait le bulletin
    annulé juste avant. La base redonne le même numéro de justificatif après
    une annulation : le navigateur ne doit pas resservir l'ancien fichier
    de sa mémoire, il redemande toujours au serveur."""
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/bulletin.pdf": b"%PDF-1.4 BULLETIN", "A TRAITER/pizza.pdf": b"%PDF-1.4 PIZZA"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])
    cles = {f["name"]: f["key"] for f in client.put("/auto-import-inbox", headers=h, json={"drive_id": drive.id, "path": "A TRAITER"}).json()["files"]}
    [bulletin] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [cles["bulletin.pdf"]]}).json()["notes"]
    client.delete(f"/notes-frais/notes/{bulletin['id']}", headers=h)
    [pizza] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [cles["pizza.pdf"]]}).json()["notes"]
    reponse = client.get(f"/notes-frais/pieces/{pizza['depenses'][0]['pieces'][0]['id']}", headers=h)
    assert reponse.content == b"%PDF-1.4 PIZZA"
    assert "no-cache" in reponse.headers["cache-control"] and "max-age=3600" not in reponse.headers["cache-control"]


def test_un_fichier_annule_revient_meme_si_son_numero_de_piece_est_repris(client, db_session, asc, monkeypatch):
    """Seb, 17/12 : le bulletin annulé n'apparaissait plus dans À traiter. La
    pizza traitée ensuite avait repris le numéro de la pièce annulée, et
    l'appli croyait le bulletin encore traité."""
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/bulletin.pdf": b"%PDF-1.4 BULLETIN", "A TRAITER/pizza.pdf": b"%PDF-1.4 PIZZA"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])
    cles = {f["name"]: f["key"] for f in client.put("/auto-import-inbox", headers=h, json={"drive_id": drive.id, "path": "A TRAITER"}).json()["files"]}
    [bulletin] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [cles["bulletin.pdf"]]}).json()["notes"]
    client.delete(f"/notes-frais/notes/{bulletin['id']}", headers=h)
    [pizza] = client.post("/auto-import-browse/pick", headers=h, json={"keys": [cles["pizza.pdf"]]}).json()["notes"]
    assert pizza["id"] == bulletin["id"]  # le numéro est repris : c'est ce qui trompait l'appli
    assert [f["name"] for f in client.get("/auto-import-inbox", headers=h).json()["files"]] == ["bulletin.pdf"]


def test_le_meme_fichier_n_est_pas_traite_deux_fois(client, db_session, asc, monkeypatch):
    """Seb, 17/12 : le même document deux fois dans A TRAITER, même renommé
    (même contenu octet par octet), est repéré avant toute lecture : grisé
    « Déjà traité », ou copie d'un autre fichier de la liste ; « Traiter » ne
    le lit pas."""
    lectures = []

    class Lecteur:
        actif = True

        def lire(self, db, org_id, contenu, type_mime, categories, nom=""):
            from notes_frais.ports import TicketLu

            lectures.append(nom)
            return TicketLu(date="2026-11-12", montant_centimes=25900, commercant="Pizzeria", description="Pizzas")

    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", Lecteur())
    monkeypatch.setattr(main.core.drives, "factory", FauxKDrive)
    monkeypatch.setattr(FauxKDrive, "fichiers", {"A TRAITER/Pizza.pdf": b"%PDF-1.4 pizza"})
    drive = main.core.drives.connect(db_session, asc["ecole"].id, "kdrive", "club@ik.me", "code", "812345")
    h = entetes_session(asc["tresorier"])
    [fichier] = client.put("/auto-import-inbox", headers=h, json={"drive_id": drive.id, "path": "A TRAITER"}).json()["files"]
    assert fichier["already"] is None and fichier["copy_of"] is None
    assert len(client.post("/auto-import-browse/pick", headers=h, json={"keys": [fichier["key"]]}).json()["notes"]) == 1

    FauxKDrive.fichiers.update({"A TRAITER/Pizza renommee.pdf": b"%PDF-1.4 pizza",
                                "A TRAITER/Scan 1.pdf": b"%PDF-1.4 scan", "A TRAITER/Scan 2.pdf": b"%PDF-1.4 scan"})
    files = {f["name"]: f for f in client.get("/auto-import-inbox", headers=h).json()["files"]}
    assert files["Pizza renommee.pdf"]["already"]["title"]
    assert files["Scan 1.pdf"]["copy_of"] is None and files["Scan 2.pdf"]["copy_of"] == "Scan 1.pdf"
    lectures.clear()
    cles = [f["key"] for f in files.values()]
    assert len(client.post("/auto-import-browse/pick", headers=h, json={"keys": cles}).json()["notes"]) == 1
    assert lectures == ["Scan 1.pdf"]
