"""Module notes de frais (spec/modules/notes-de-frais.md) : saisie, envoi,
reprise, traitement par les trésoriers, alertes, droits — avec les vraies
vérifications de session (`rbac_reel`)."""

import io
from datetime import date, timedelta

import pytest
from conftest import entetes_session

from app import main
from comptes import Comptes, roles
from ecoles import Ecoles
from notes_frais.ports import TicketLu

pytestmark = pytest.mark.rbac_reel

IBAN = "FR7630006000011234567890189"


class Espion:
    """Remplace mails et notifications : on regarde ce qui serait parti."""

    def __init__(self):
        self.mails = []
        self.notifications = []

    def envoyer(self, db, org_id, a, sujet, texte, html, repondre_a):
        self.mails.append({"a": list(a), "sujet": sujet, "texte": texte, "repondre_a": repondre_a})

    def notifier(self, db, notification_id, titre, corps):
        self.notifications.append((notification_id, titre))


@pytest.fixture()
def espion(monkeypatch, tmp_path):
    espion = Espion()
    ports = main.notes_frais_client.ports
    monkeypatch.setattr(ports, "messager", espion)
    monkeypatch.setattr(ports, "notifieur", espion)
    monkeypatch.setattr(main.notes_frais_client.stockage, "root", tmp_path / "notes")
    monkeypatch.setattr(main.documents_client.storage, "root", tmp_path / "docs")
    return espion


@pytest.fixture()
def ecole(db_session, espion):
    comptes = Comptes()
    ecole = Ecoles().create(db_session, nom="Contretemps", code_postal="83330")
    tresorier = comptes.create(db_session, ecole_id=ecole.id, role="admin", nom="Dho", prenom="Julia", email="julia@test.fr")
    comptes.ajouter_role(db_session, tresorier, roles.TRESORIER)
    admin = comptes.create(db_session, ecole_id=ecole.id, role="admin", nom="Roux", prenom="Ana", email="ana@test.fr")
    eleve = comptes.create(db_session, ecole_id=ecole.id, role="eleve", nom="Perrin", prenom="Margot", email="margot@test.fr")
    return {"ecole": ecole, "tresorier": tresorier, "admin": admin, "eleve": eleve}


def _depense(client, qui, montant=4890, **extra):
    corps = {"date": "2026-10-12", "montant_centimes": montant, "description": "Tissu costumes", **extra}
    reponse = client.post("/notes-frais/depenses", json=corps, headers=entetes_session(qui))
    assert reponse.status_code == 201, reponse.text
    return reponse.json()


def _envoyer(client, qui, ids, **extra):
    corps = {"depense_ids": ids, "titre": "Costumes gala", "rib": {"iban": IBAN}, **extra}
    return client.post("/notes-frais/notes", json=corps, headers=entetes_session(qui))


def test_parcours_complet(client, ecole, espion):
    eleve, tresorier = ecole["eleve"], ecole["tresorier"]
    d1 = _depense(client, eleve)
    d2 = _depense(client, eleve, montant=1250, description="Paillettes")
    espace = client.get("/notes-frais/moi", headers=entetes_session(eleve)).json()
    assert [d["id"] for d in espace["a_envoyer"]] == [d2["id"], d1["id"]]
    assert espace["a_envoyer"][0]["sans_justificatif"] is True
    assert "Costumes" in [c["libelle"] for c in espace["categories"]]

    reponse = _envoyer(client, eleve, [d1["id"], d2["id"]])
    assert reponse.status_code == 201, reponse.text
    note = reponse.json()
    assert note["total_centimes"] == 6140 and note["statut"] == "envoyee"
    # Mail au trésorier (pas d'adresse de trésorerie : son email), réponse à Margot.
    assert espion.mails[-1]["a"] == ["julia@test.fr"]
    assert espion.mails[-1]["repondre_a"] == "margot@test.fr"
    assert (tresorier.id, "Nouvelle note de frais") in espion.notifications

    a_valider = client.get("/notes-frais/tresorerie", headers=entetes_session(tresorier)).json()
    assert [n["id"] for n in a_valider["notes"]] == [note["id"]]
    assert a_valider["notes"][0]["personne"]["nom"] == "Margot Perrin"
    assert a_valider["notes"][0]["rib"]["iban"] == IBAN

    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(tresorier)).status_code == 200
    assert espion.mails[-1]["a"] == ["margot@test.fr"]
    assert espion.mails[-1]["repondre_a"] == "julia@test.fr"
    # Validée : plus de reprise possible.
    assert client.post(f"/notes-frais/notes/{note['id']}/reprendre", headers=entetes_session(eleve)).status_code == 400

    reponse = client.post("/notes-frais/remboursements", json={"note_ids": [note["id"]]}, headers=entetes_session(tresorier))
    assert reponse.status_code == 200
    terminees = client.get("/notes-frais/tresorerie?filtre=terminees", headers=entetes_session(tresorier)).json()
    assert terminees["notes"][0]["statut"] == "remboursee"
    assert "remboursée" in espion.mails[-1]["sujet"]

    export = client.get("/notes-frais/export.xlsx", headers=entetes_session(tresorier))
    assert export.status_code == 200 and export.content[:2] == b"PK"


def test_reprendre_remet_les_depenses_a_envoyer(client, ecole):
    eleve = ecole["eleve"]
    d = _depense(client, eleve)
    note = _envoyer(client, eleve, [d["id"]]).json()
    # Une dépense envoyée ne se modifie plus.
    assert client.delete(f"/notes-frais/depenses/{d['id']}", headers=entetes_session(eleve)).status_code == 400
    assert client.post(f"/notes-frais/notes/{note['id']}/reprendre", headers=entetes_session(eleve)).status_code == 204
    espace = client.get("/notes-frais/moi", headers=entetes_session(eleve)).json()
    assert [x["id"] for x in espace["a_envoyer"]] == [d["id"]] and espace["notes"] == []


def test_refus_avec_motif_obligatoire(client, ecole, espion):
    eleve, tresorier = ecole["eleve"], ecole["tresorier"]
    note = _envoyer(client, eleve, [_depense(client, eleve)["id"]]).json()
    url = f"/notes-frais/notes/{note['id']}/refuser"
    assert client.post(url, json={"motif": "  "}, headers=entetes_session(tresorier)).status_code == 400
    assert client.post(url, json={"motif": "Ticket illisible"}, headers=entetes_session(tresorier)).status_code == 200
    assert "Ticket illisible" in espion.mails[-1]["texte"]


def test_rib_obligatoire_sauf_don(client, ecole):
    eleve = ecole["eleve"]
    d = _depense(client, eleve)
    sans_rib = client.post("/notes-frais/notes", json={"depense_ids": [d["id"]]}, headers=entetes_session(eleve))
    assert sans_rib.status_code == 400
    don = client.post("/notes-frais/notes", json={"depense_ids": [d["id"]], "don": True}, headers=entetes_session(eleve))
    assert don.status_code == 201 and don.json()["rib"] is None


def test_iban_verifie(client, ecole):
    reponse = client.put("/notes-frais/rib", json={"iban": "FR76 3000 6000 0112 3456 7890 188"}, headers=entetes_session(ecole["eleve"]))
    assert reponse.status_code == 400


def test_seuls_les_tresoriers_traitent(client, ecole):
    eleve, admin = ecole["eleve"], ecole["admin"]
    note = _envoyer(client, eleve, [_depense(client, eleve)["id"]]).json()
    for qui in (eleve, admin):
        assert client.get("/notes-frais/tresorerie", headers=entetes_session(qui)).status_code == 403
        assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(qui)).status_code == 403


def test_le_super_user_fait_une_note_dans_l_ecole_choisie(client, db_session, ecole, espion):
    """Le Super User n'a pas de fiche dans l'école : sa note est à son nom
    (son compte), dans l'école où il intervient (en-tête X-Ecole-Id)."""
    su = Comptes().enregistrer_superuser(
        db_session, nom="Richard", prenom="Sébastien", email="su@test.fr", mot_de_passe_hache=None
    )
    sans_ecole = entetes_session(su)
    assert client.get("/notes-frais/moi", headers=sans_ecole).status_code == 403
    entetes = {**sans_ecole, "X-Ecole-Id": str(ecole["ecole"].id)}
    d = client.post(
        "/notes-frais/depenses",
        json={"date": "2026-10-12", "montant_centimes": 2000, "description": "Gaffer"},
        headers=entetes,
    )
    assert d.status_code == 201, d.text
    reponse = client.post(
        "/notes-frais/notes", json={"depense_ids": [d.json()["id"]], "titre": "Gala", "rib": {"iban": IBAN}}, headers=entetes
    )
    assert reponse.status_code == 201, reponse.text
    assert espion.mails[-1]["a"] == ["julia@test.fr"]
    notes = client.get("/notes-frais/tresorerie", headers=entetes_session(ecole["tresorier"])).json()["notes"]
    assert notes[0]["personne"]["nom"] == "Sébastien Richard"
    # Il traite aussi les notes, comme un trésorier.
    assert client.get("/notes-frais/tresorerie", headers=entetes).status_code == 200
    # Une école qui n'existe pas est refusée.
    assert client.get("/notes-frais/moi", headers={**sans_ecole, "X-Ecole-Id": "999"}).status_code == 403


def test_le_tresorier_saisit_et_envoie_pour_quelqu_un(client, ecole, espion):
    """Financier › ⋯ « pour quelqu'un » (décision de Seb, 19 octobre) : la
    dépense et la note sont au nom de la personne choisie."""
    eleve, tresorier, admin = ecole["eleve"], ecole["tresorier"], ecole["admin"]
    personnes = client.get("/notes-frais/personnes", headers=entetes_session(tresorier)).json()
    assert "Margot Perrin" in [p["nom"] for p in personnes]
    margot = next(p["person_id"] for p in personnes if p["nom"] == "Margot Perrin")
    pour = {**entetes_session(tresorier), "X-Pour-Personne": str(margot)}
    d = client.post(
        "/notes-frais/depenses", json={"date": "2026-10-12", "montant_centimes": 1500, "description": "Facture"}, headers=pour
    )
    assert d.status_code == 201, d.text
    reponse = client.post(
        "/notes-frais/notes", json={"depense_ids": [d.json()["id"]], "titre": "Factures", "rib": {"iban": IBAN}}, headers=pour
    )
    assert reponse.status_code == 201, reponse.text
    # Margot la retrouve dans « Mes notes de frais », avec le RIB saisi.
    espace = client.get("/notes-frais/moi", headers=entetes_session(eleve)).json()
    assert [n["titre"] for n in espace["notes"]] == ["Factures"]
    assert espace["rib"]["iban"] == IBAN
    # Rien chez le trésorier lui-même.
    assert client.get("/notes-frais/moi", headers=entetes_session(tresorier)).json()["notes"] == []
    # Réservé aux trésoriers ; la personne doit être de l'école.
    assert client.get("/notes-frais/personnes", headers=entetes_session(admin)).status_code == 403
    assert client.get("/notes-frais/moi", headers={**entetes_session(admin), "X-Pour-Personne": str(margot)}).status_code == 403
    assert client.get("/notes-frais/moi", headers={**entetes_session(tresorier), "X-Pour-Personne": "99999"}).status_code == 404


def test_on_ne_voit_pas_les_depenses_des_autres(client, ecole):
    d = _depense(client, ecole["eleve"])
    assert client.delete(f"/notes-frais/depenses/{d['id']}", headers=entetes_session(ecole["admin"])).status_code == 404


def test_justificatif_visible_de_l_auteur_et_du_tresorier(client, ecole):
    eleve = ecole["eleve"]
    d = _depense(client, eleve)
    fichiers = {"fichier": ("ticket.png", io.BytesIO(b"\x89PNG faux"), "image/png")}
    piece = client.post(f"/notes-frais/depenses/{d['id']}/pieces", files=fichiers, headers=entetes_session(eleve)).json()
    assert client.get(f"/notes-frais/pieces/{piece['id']}", headers=entetes_session(eleve)).content == b"\x89PNG faux"
    assert client.get(f"/notes-frais/pieces/{piece['id']}", headers=entetes_session(ecole["tresorier"])).status_code == 200
    assert client.get(f"/notes-frais/pieces/{piece['id']}", headers=entetes_session(ecole["admin"])).status_code == 404


def test_adresse_de_tresorerie(client, db_session, ecole, espion):
    ecole["ecole"].email_tresorier = "tresorerie@asso.fr"
    db_session.commit()
    eleve = ecole["eleve"]
    _envoyer(client, eleve, [_depense(client, eleve)["id"]])
    assert espion.mails[-1]["a"] == ["tresorerie@asso.fr"]


def test_le_tresorier_qui_a_l_adresse_de_tresorerie_ne_se_previent_pas(client, db_session, ecole, espion):
    """Seb, 16 octobre : sa propre note part aux AUTRES trésoriers."""
    comptes = Comptes()
    ecole["ecole"].email_tresorier = "julia@test.fr"
    db_session.commit()
    comptes.ajouter_role(db_session, ecole["admin"], roles.TRESORIER)
    julia = ecole["tresorier"]
    note = _envoyer(client, julia, [_depense(client, julia)["id"]]).json()
    assert espion.mails[-1]["a"] == ["ana@test.fr"]
    # Un autre trésorier existe : Julia ne valide pas sa propre note.
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(julia)).status_code == 403
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(ecole["admin"])).status_code == 200


def test_seul_tresorier_valide_sa_propre_note(client, ecole, espion):
    julia = ecole["tresorier"]
    nb_mails = len(espion.mails)
    note = _envoyer(client, julia, [_depense(client, julia)["id"]]).json()
    assert len(espion.mails) == nb_mails  # personne d'autre à prévenir
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(julia)).status_code == 200


def test_lecture_du_ticket(client, ecole, monkeypatch):
    class Lecteur:
        actif = True

        def lire(self, db, org_id, contenu, type_mime, categories, nom=""):
            assert "Costumes" in categories
            return TicketLu(date="2026-10-12", montant_centimes=4890, commercant="Mondial Tissus",
                            categorie="costumes", description="Tissu pour costumes")

    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", Lecteur())
    fichiers = {"fichier": ("ticket.jpg", io.BytesIO(b"jpeg"), "image/jpeg")}
    lu = client.post("/notes-frais/lecture", files=fichiers, headers=entetes_session(ecole["eleve"])).json()
    assert lu["date"] == "2026-10-12" and lu["montant_centimes"] == 4890
    assert lu["categorie_id"] is not None
    assert lu["description"] == "Tissu pour costumes (Mondial Tissus)"


def test_categories_gerees_par_les_tresoriers(client, ecole):
    corps = {"libelles": ["Costumes", "Essence", "Costumes"]}
    assert client.put("/notes-frais/categories", json=corps, headers=entetes_session(ecole["eleve"])).status_code == 403
    reponse = client.put("/notes-frais/categories", json=corps, headers=entetes_session(ecole["tresorier"]))
    assert [c["libelle"] for c in reponse.json()] == ["Costumes", "Essence"]


def test_date_future_refusee(client, ecole):
    corps = {"date": date(2099, 1, 1).isoformat(), "montant_centimes": 100}
    assert client.post("/notes-frais/depenses", json=corps, headers=entetes_session(ecole["eleve"])).status_code == 400


def _photo(client, qui, depense_id, contenu=b"jpeg", nom="IMG_001.jpg", mime="image/jpeg"):
    fichiers = {"fichier": (nom, io.BytesIO(contenu), mime)}
    reponse = client.post(f"/notes-frais/depenses/{depense_id}/pieces", files=fichiers, headers=entetes_session(qui))
    assert reponse.status_code == 201, reponse.text
    return reponse.json()


def test_tickets_sur_le_disque_puis_dans_docs(client, ecole, tmp_path):
    """Seb, 29 octobre : un seul endroit, Docs. Un ticket attend sur le disque
    jusqu'à la validation (Seb, 16/12) ; une note reprise le garde avec ses
    dépenses."""
    eleve = ecole["eleve"]
    d = _depense(client, eleve)
    _photo(client, eleve, d["id"])
    org = tmp_path / "notes" / str(ecole["ecole"].id)
    (personne,) = org.iterdir()
    assert personne.name == f"{eleve.id} Margot Perrin"
    assert [f.name for f in (personne / "depenses").iterdir()] == [f"2026-10-12 Tissu costumes {d['id']}-1.jpg"]

    note = _envoyer(client, eleve, [d["id"]]).json()
    # À valider : le ticket attend sur le disque, rangé à la validation (Seb, 16/12).
    assert list((personne / "depenses").iterdir())
    piece_id = note["depenses"][0]["pieces"][0]["id"]
    assert client.get(f"/notes-frais/pieces/{piece_id}", headers=entetes_session(eleve)).content == b"jpeg"
    assert client.get(f"/notes-frais/pieces/{piece_id}", headers=entetes_session(ecole["tresorier"])).content == b"jpeg"

    assert client.post(f"/notes-frais/notes/{note['id']}/reprendre", headers=entetes_session(eleve)).status_code == 204
    assert [f.name for f in (personne / "depenses").iterdir()] == [f"2026-10-12 Tissu costumes {d['id']}-1.jpg"]
    assert client.get(f"/notes-frais/pieces/{piece_id}", headers=entetes_session(eleve)).content == b"jpeg"


def test_telecharger_les_justificatifs_d_une_note(client, ecole):
    import zipfile

    eleve = ecole["eleve"]
    d1, d2 = _depense(client, eleve), _depense(client, eleve, description="Péage")
    fichiers = {"fichier": ("ticket.png", io.BytesIO(b"\x89PNG faux"), "image/png")}
    client.post(f"/notes-frais/depenses/{d1['id']}/pieces", files=fichiers, headers=entetes_session(eleve))
    note = _envoyer(client, eleve, [d1["id"], d2["id"]]).json()
    url = f"/notes-frais/notes/{note['id']}/justificatifs.zip"
    reponse = client.get(url, headers=entetes_session(ecole["tresorier"]))
    assert reponse.status_code == 200
    assert "Costumes%20gala" in reponse.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(reponse.content))
    assert archive.namelist()[0] == "Note de frais.pdf"
    assert archive.read(archive.namelist()[0]).startswith(b"%PDF")
    assert [archive.read(n) for n in archive.namelist()[1:]] == [b"\x89PNG faux"]
    assert client.get(url, headers=entetes_session(eleve)).status_code == 200
    assert client.get(url, headers=entetes_session(ecole["admin"])).status_code == 404


def _parcourir(client, org, qui, dossier=None):
    url = f"/documents/orgs/{org}/spaces/private" + (f"?folder={dossier}" if dossier else "")
    return client.get(url, headers=entetes_session(qui))


def _enfant(client, org, qui, dossier, nom):
    items = _parcourir(client, org, qui, dossier).json()["items"]
    return next((i for i in items if i["name"].startswith(nom)), None)


def test_note_rangee_dans_financier_reserve_aux_tresoriers(client, db_session, ecole):
    eleve, tresorier, admin = ecole["eleve"], ecole["tresorier"], ecole["admin"]
    org = ecole["ecole"].id
    d = _depense(client, eleve)
    _photo(client, eleve, d["id"], b"\x89PNG faux", "ticket.png", "image/png")
    note = _envoyer(client, eleve, [d["id"]]).json()
    # Rangée à la validation (Seb, 16/12).
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(tresorier)).status_code == 200

    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    assert financier["system_kind"] == "reserved"
    notes = _enfant(client, org, tresorier, financier["id"], "Notes de frais")
    # Rangée, sans badge : l'état ne se lit que dans l'appli.
    [personne] = _parcourir(client, org, tresorier, notes["id"]).json()["items"]
    assert "Perrin" in personne["name"] and personne["name"].split()[0].isdigit()
    dossier_note = _enfant(client, org, tresorier, personne["id"], "2026")
    assert "Costumes gala" in dossier_note["name"] and dossier_note["status"] is None
    [ticket] = _parcourir(client, org, tresorier, dossier_note["id"]).json()["items"]
    assert ticket["name"] == "2026-10-12 Ticket Margot Perrin 48,90.png"
    # Payé : rien ne bouge, et l'appli n'invente aucun fichier (Seb, 10/11 : pas de « Note de frais.pdf »).
    assert client.post("/notes-frais/remboursements", json={"note_ids": [note["id"]]}, headers=entetes_session(tresorier)).status_code == 200
    [apres] = _parcourir(client, org, tresorier, personne["id"]).json()["items"]
    assert apres["id"] == dossier_note["id"] and apres["status"] is None
    noms = sorted(i["name"] for i in _parcourir(client, org, tresorier, dossier_note["id"]).json()["items"])
    assert noms == [ticket["name"]]

    # Le Super User, qui a tous les droits (spec/core.md §6.1), y entre.
    su = Comptes().enregistrer_superuser(
        db_session, nom="Richard", prenom="Sébastien", email="su@test.fr", mot_de_passe_hache=None
    )
    assert _enfant(client, org, su, saison["id"], "Financier")["id"] == financier["id"]
    assert _parcourir(client, org, su, financier["id"]).status_code == 200

    # Un autre admin ne voit ni n'ouvre le dossier Financier.
    assert _enfant(client, org, admin, saison["id"], "Financier") is None
    assert _parcourir(client, org, admin, financier["id"]).status_code == 404
    assert client.get(f"/documents/orgs/{org}/spaces/private/search?q=Costumes", headers=entetes_session(admin)).json() == []
    # Ses accès suivent le rôle : on ne les change pas à la main.
    acces = client.put(
        f"/documents/orgs/{org}/nodes/{financier['id']}/access",
        json={"restricted": False, "entries": []},
        headers=entetes_session(tresorier),
    )
    assert acces.status_code == 409


def test_note_refusee_puis_reprise_retiree_des_docs(client, ecole):
    eleve, tresorier = ecole["eleve"], ecole["tresorier"]
    org = ecole["ecole"].id
    d = _depense(client, eleve)
    _photo(client, eleve, d["id"])
    note = _envoyer(client, eleve, [d["id"]]).json()
    refus = client.post(f"/notes-frais/notes/{note['id']}/refuser", json={"motif": "Ticket illisible"}, headers=entetes_session(tresorier))
    assert refus.status_code == 200

    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    notes = _enfant(client, org, tresorier, financier["id"], "Notes de frais")
    [personne] = _parcourir(client, org, tresorier, notes["id"]).json()["items"]
    [dossier_note] = _parcourir(client, org, tresorier, personne["id"]).json()["items"]
    assert dossier_note["status"] is None
    assert client.post(f"/notes-frais/notes/{note['id']}/reprendre", headers=entetes_session(eleve)).status_code == 204
    assert _parcourir(client, org, tresorier, personne["id"]).json()["items"] == []


def test_vider_les_notes_de_frais_d_une_ecole(client, db_session, ecole, tmp_path):
    """Commande serveur app/vider_notes_frais.py : notes, dépenses,
    justificatifs et dossier Docs effacés ; catégories gardées."""
    from app.vider_notes_frais import _compter, _dossiers_docs, vider

    eleve, tresorier = ecole["eleve"], ecole["tresorier"]
    org = ecole["ecole"].id
    d = _depense(client, eleve)
    fichiers = {"fichier": ("ticket.png", io.BytesIO(b"\x89PNG faux"), "image/png")}
    client.post(f"/notes-frais/depenses/{d['id']}/pieces", files=fichiers, headers=entetes_session(eleve))
    note = _envoyer(client, eleve, [d["id"]]).json()
    client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(tresorier))
    _depense(client, eleve, montant=100)
    assert _compter(db_session, org) == (1, 2, 1)
    assert _dossiers_docs(db_session, org)
    categories = client.get("/notes-frais/categories", headers=entetes_session(tresorier)).json()

    vider(db_session, org)

    assert _compter(db_session, org) == (0, 0, 0)
    assert _dossiers_docs(db_session, org) == []
    assert client.get("/notes-frais/moi", headers=entetes_session(eleve)).status_code == 200
    assert client.get("/notes-frais/categories", headers=entetes_session(tresorier)).json() == categories


def test_vider_sans_clavier_exige_le_nom_exact(client, db_session, ecole):
    """Action GitHub « Maintenance » (DEPLOY.md §6) : --ecole et --nom."""
    from app.vider_notes_frais import _compter, _effacer

    org = ecole["ecole"]
    _depense(client, ecole["eleve"])
    with pytest.raises(SystemExit):
        _effacer(db_session, [org], str(org.id), "contretemps")
    with pytest.raises(SystemExit):
        _effacer(db_session, [org], "999", org.nom)
    assert _compter(db_session, org.id)[1] == 1
    _effacer(db_session, [org], str(org.id), org.nom)
    assert _compter(db_session, org.id) == (0, 0, 0)


# --- Financier › Pièces : une seule structure « dépense » (financier.md §8.3 bis) ---


class LecteurFacture:
    """Lecture simulée : ce que la photo dirait."""

    actif = True

    def __init__(self, **lu):
        self.lu = lu

    def lire(self, db, org_id, contenu, type_mime, categories, nom=""):
        return TicketLu(**self.lu)


def _etablir(client, qui, nature, contenu=b"jpeg", **champs):
    fichiers = {"fichier": ("IMG_100.jpg", io.BytesIO(contenu), "image/jpeg")} if contenu else None
    reponse = client.post(
        "/notes-frais/etablir", data={**({"nature": nature} if nature else {}), **champs}, files=fichiers,
        headers=entetes_session(qui),
    )
    assert reponse.status_code == 201, reponse.text
    return reponse.json()


def test_rafale_d_achats_lue_rangee_dans_achats(client, ecole, monkeypatch):
    """Une photo = une dépense créée À valider, lue, rangée dans Docs ›
    Achats sous son nom ; « Encore une page » ajoute une page ; on valide."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2025-02-09", montant_centimes=3990, commercant="Amazon", description="Câbles"),
    )
    note = _etablir(client, tresorier, "achat")
    assert note["nature"] == "achat" and note["statut"] == "envoyee"
    assert note["fournisseur"] == "Amazon" and note["titre"] == "Amazon" and note["total_centimes"] == 3990
    page = client.post(
        f"/notes-frais/notes/{note['id']}/pages",
        files={"fichier": ("IMG_101.jpg", io.BytesIO(b"page 2"), "image/jpeg")},
        headers=entetes_session(tresorier),
    )
    assert page.status_code == 200 and len(page.json()["depenses"][0]["pieces"]) == 2

    # À valider : rien dans Docs, le nom et le dossier sont proposés (Seb, 16/12).
    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    assert _enfant(client, org, tresorier, financier["id"], "ACHATS") is None

    puce = client.get("/notes-frais/tresorerie?filtre=achat", headers=entetes_session(tresorier)).json()
    assert [n["id"] for n in puce["notes"]] == [note["id"]]
    assert puce["compteurs"] == {"frais": 0, "honoraires": 0, "achat": 1, "vente": 0, "salaire": 0, "virements": 0, "a_trancher": 0, "rapprocher": 0, "a_valider": 1}
    # Rien des achats dans la puce Notes de frais.
    assert client.get("/notes-frais/tresorerie?filtre=frais", headers=entetes_session(tresorier)).json()["notes"] == []

    corrige = client.patch(
        f"/notes-frais/notes/{note['id']}", json={"montant_centimes": 3999, "fournisseur": "Amazon EU"},
        headers=entetes_session(tresorier),
    )
    assert corrige.status_code == 200 and corrige.json()["total_centimes"] == 3999
    assert corrige.json()["titre"] == "Amazon EU"
    valide = client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(tresorier))
    assert valide.status_code == 200 and valide.json()["statut"] == "validee"
    achats = _enfant(client, org, tresorier, financier["id"], "ACHATS")
    mois = _enfant(client, org, tresorier, achats["id"], "02.2025")
    noms = sorted(i["name"] for i in _parcourir(client, org, tresorier, mois["id"]).json()["items"])
    assert noms == ["2025-02-09 Facture Amazon EU 39,99 (2).jpg", "2025-02-09 Facture Amazon EU 39,99.jpg"]


def _valider(client, qui, note):
    """Le fichier d'une pièce n'est rangé qu'à la validation (Seb, 16/12)."""
    reponse = client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(qui))
    assert reponse.status_code == 200, reponse.text
    return reponse.json()


def _achats_de_la_saison(client, org, qui, saison):
    dossier = _enfant(client, org, qui, None, f"Saison {saison}")
    financier = dossier and _enfant(client, org, qui, dossier["id"], "Financier")
    achats = financier and _enfant(client, org, qui, financier["id"], "ACHATS")
    if not achats:
        return []
    # Un dossier par mois de la pièce (« 03.2026 », Seb 30/10).
    mois = _parcourir(client, org, qui, achats["id"]).json()["items"]
    assert all(m["name"][2] == "." and len(m["name"]) == 7 for m in mois), mois
    return sorted(i["name"] for m in mois for i in _parcourir(client, org, qui, m["id"]).json()["items"])


def test_un_dossier_deja_la_est_reutilise_quelle_que_soit_sa_casse(client, ecole, monkeypatch):
    """Seb, 1er/11 : « Achats » existe déjà dans Financier (ancien nom, ou
    créé à la main) et l'appli créait « ACHATS (2) » à côté. On écrit dans
    le dossier existant, sans en créer un autre."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2026-10-09", montant_centimes=3990, commercant="Amazon", description="Câbles"),
    )
    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    cree = client.post(
        f"/documents/orgs/{org}/folders", json={"space": "private", "parent_id": financier["id"], "name": "Achats"},
        headers=entetes_session(tresorier),
    )
    assert cree.status_code in (200, 201), cree.text

    _valider(client, tresorier, _etablir(client, tresorier, "achat"))
    dossiers = sorted(i["name"] for i in _parcourir(client, org, tresorier, financier["id"]).json()["items"] if not i["system_kind"])
    assert dossiers == ["Achats"]
    mois = _enfant(client, org, tresorier, cree.json()["id"], "10.2026")
    assert [i["name"] for i in _parcourir(client, org, tresorier, mois["id"]).json()["items"]] == ["2026-10-09 Facture Amazon 39,90.jpg"]


def test_vieille_piece_rangee_dans_la_saison_de_sa_date(client, db_session, ecole, monkeypatch):
    """Une pièce de l'an dernier va dans le Financier de sa saison tant que
    cette saison n'est pas clôturée au Financier, sans rien rouvrir dans
    Admin › Saisons (Seb, 1er/11) ; clôturée : dans la saison en cours, et
    la fiche le dit ; si on corrige sa date, elle suit."""
    from finances.models import FinClosing
    from saisons.models import Saison

    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    passee = Saison(ecole_id=org, nom="2025-2026", date_debut=date(2025, 9, 1), date_fin=date(2026, 8, 31))
    db_session.add(passee)
    db_session.commit()
    lecteur = LecteurFacture(date="2026-03-10", montant_centimes=2500, commercant="Leroy Merlin", description="Peinture")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    # Saison terminée mais pas clôturée : dans sa saison, sans la rouvrir.
    note = _etablir(client, tresorier, "achat")
    _valider(client, tresorier, note)
    courante = next(
        i["name"].removeprefix("Saison ") for i in _parcourir(client, org, tresorier).json()["items"]
        if i["system_kind"] == "period" and i["name"] != "Saison 2025-2026"
    )
    assert _achats_de_la_saison(client, org, tresorier, "2025-2026") == ["2026-03-10 Facture Leroy Merlin 25,00.jpg"]
    assert _achats_de_la_saison(client, org, tresorier, courante) == []
    assert note["saison_cloturee"] is False
    client.delete(f"/notes-frais/notes/{note['id']}", headers=entetes_session(tresorier))

    # Clôturée au Financier : dans la saison en cours, et la fiche le dit.
    cloture = FinClosing(org_id=org, season_id=passee.id, start_date=date(2025, 9, 1), end_date=date(2026, 8, 31), result=0, balances=[])
    db_session.add(cloture)
    db_session.commit()
    fermee = _etablir(client, tresorier, "achat")
    _valider(client, tresorier, fermee)
    assert _achats_de_la_saison(client, org, tresorier, "2025-2026") == []
    assert _achats_de_la_saison(client, org, tresorier, courante) == ["2026-03-10 Facture Leroy Merlin 25,00.jpg"]
    assert fermee["saison_cloturee"] is True
    client.delete(f"/notes-frais/notes/{fermee['id']}", headers=entetes_session(tresorier))
    db_session.delete(cloture)
    db_session.commit()

    note = _etablir(client, tresorier, "achat")
    _valider(client, tresorier, note)
    assert _achats_de_la_saison(client, org, tresorier, "2025-2026") == ["2026-03-10 Facture Leroy Merlin 25,00.jpg"]
    corrige = client.patch(
        f"/notes-frais/notes/{note['id']}", json={"date": "2026-10-02"}, headers=entetes_session(tresorier)
    )
    assert corrige.status_code == 200
    assert _achats_de_la_saison(client, org, tresorier, "2025-2026") == []
    assert _achats_de_la_saison(client, org, tresorier, courante) == ["2026-10-02 Facture Leroy Merlin 25,00.jpg"]
    # Le justificatif s'ouvre toujours.
    piece = corrige.json()["depenses"][0]["pieces"][0]
    assert client.get(f"/notes-frais/pieces/{piece['id']}", headers=entetes_session(tresorier)).status_code == 200


def test_le_prof_est_reconnu_dans_la_saison_de_la_facture(client, db_session, ecole, monkeypatch):
    """Seb, 31/10 : des factures de 2025-2026 importées alors que 2026-2027 est
    la saison en cours partaient en notes de frais. Le prof se cherche dans
    les fiches de la saison de la facture (sa date), pas seulement dans la
    saison en cours ; et un prof qui est aussi admin reste un prof."""
    from saisons.models import Saison

    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    passee = Saison(ecole_id=org, nom="2025-2026", date_debut=date(2025, 9, 1), date_fin=date(2026, 8, 31))
    db_session.add(passee)
    db_session.commit()
    comptes = Comptes()
    boyer = comptes.create(db_session, ecole_id=org, role="professeur", nom="Boyer", prenom="Sophie", email="sb@test.fr")
    boyer.saison_id = passee.id  # prof l'an dernier seulement
    thomas = comptes.create(db_session, ecole_id=org, role="admin", nom="Thomas", prenom="Marie", email="mt@test.fr")
    comptes.ajouter_role(db_session, thomas, roles.PROFESSEUR)
    db_session.commit()
    lecteur = LecteurFacture(date="2026-03-10", montant_centimes=94800, commercant="Sophie BOYER", description="Cours de février")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)

    note = _etablir(client, tresorier, None)
    assert note["nature"] == "honoraires" and note["personne"]["nom"] == "Sophie Boyer"

    lecteur.lu = {"date": "2026-10-15", "montant_centimes": 39600, "commercant": "Marie THOMAS", "description": "Cours"}
    note = _etablir(client, tresorier, None)
    assert note["nature"] == "honoraires" and note["personne"]["person_id"] == thomas.id

    # Date illisible (Seb, 1er/11 : Boyer importée « Frais novembre 2026 · ? ») :
    # on cherche dans les fiches de toutes les saisons, pas seulement la courante.
    lecteur.lu = {"montant_centimes": 31025, "commercant": "Sophie BOYER", "description": "Cours de février"}
    note = _etablir(client, tresorier, None)
    assert note["nature"] == "honoraires" and note["personne"]["nom"] == "Sophie Boyer"

    # Un mois seul lu (« Février 2026 » sur la facture), rien dans le nom du fichier :
    # son dernier jour, et la pièce signale que la date est approximative (Seb, 1er/11).
    lecteur.lu = {"date": "2026-02", "montant_centimes": 31025, "commercant": "Sophie BOYER", "description": "Cours de février"}
    note = _etablir(client, tresorier, None)
    assert note["depenses"][0]["date"] == "2026-02-28" and note["titre"] == "Honoraires février 2026"
    assert note["depenses"][0]["date_approximative"] is True
    # Le trésorier corrige la date : le signal tombe.
    reponse = client.patch(f"/notes-frais/notes/{note['id']}", json={"date": "2026-02-27"}, headers=entetes_session(tresorier))
    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["depenses"][0]["date"] == "2026-02-27" and reponse.json()["depenses"][0]["date_approximative"] is False

    # Le nom du fichier porte la date (« 2026.02.28 Boyer 02.pdf ») : elle vaut quand la lecture n'en donne pas
    # ou n'en donne qu'un mois, sans signal.
    for lu in ({"montant_centimes": 31025}, {"date": "2026-02", "montant_centimes": 31025}):
        lecteur.lu = {**lu, "commercant": "Sophie BOYER", "description": "Cours de février"}
        reponse = client.post(
            "/notes-frais/etablir", files={"fichier": ("2026.02.28 Boyer 02.pdf", io.BytesIO(b"pdf"), "application/pdf")},
            headers=entetes_session(tresorier),
        )
        assert reponse.status_code == 201, reponse.text
        assert reponse.json()["depenses"][0]["date"] == "2026-02-28" and reponse.json()["titre"] == "Honoraires février 2026"
        assert reponse.json()["depenses"][0]["date_approximative"] is False


def test_rafale_d_honoraires_reconnait_le_prof(client, db_session, ecole, monkeypatch):
    tresorier = ecole["tresorier"]
    prof = Comptes().create(
        db_session, ecole_id=ecole["ecole"].id, role="professeur", nom="Revelles", prenom="Élodie", email="elodie@test.fr"
    )
    client.put("/notes-frais/rib", json={"iban": IBAN, "titulaire": "E REVELLES"}, headers=entetes_session(prof))
    lecteur = LecteurFacture(date="2026-10-15", montant_centimes=48000, commercant="Elodie REVELLES", description="Cours d'octobre")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    note = _etablir(client, tresorier, "honoraires")
    assert note["personne"]["nom"] == "Élodie Revelles"
    assert note["titre"] == "Honoraires octobre 2026"
    assert note["rib"]["iban"] == IBAN

    # Nom illisible : « Pour qui ? », pas de validation avant d'avoir choisi.
    lecteur.lu = {"montant_centimes": 30000}
    inconnu = _etablir(client, tresorier, "honoraires")
    assert inconnu["personne"] is None
    assert client.post(f"/notes-frais/notes/{inconnu['id']}/valider", headers=entetes_session(tresorier)).status_code == 400
    choisi = client.patch(
        f"/notes-frais/notes/{inconnu['id']}", json={"person_id": prof.id}, headers=entetes_session(tresorier)
    )
    assert choisi.json()["personne"]["nom"] == "Élodie Revelles" and choisi.json()["rib"]["iban"] == IBAN
    assert client.post(f"/notes-frais/notes/{inconnu['id']}/valider", headers=entetes_session(tresorier)).status_code == 200
    # La première attend toujours d'être validée (compteur du Profil).
    assert client.get("/notes-frais/compteurs", headers=entetes_session(tresorier)).json()["a_valider"] == 1
    _valider(client, tresorier, note)
    # Dans Docs › HONORAIRES › ELODIE REVELLES › la note : « date Facture Prénom Nom ».
    org = ecole["ecole"].id
    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    honoraires = _enfant(client, org, tresorier, _enfant(client, org, tresorier, saison["id"], "Financier")["id"], "HONORAIRES")
    dossier_prof = _enfant(client, org, tresorier, honoraires["id"], "ELODIE REVELLES")
    dossier_note = next(i for i in _parcourir(client, org, tresorier, dossier_prof["id"]).json()["items"] if "octobre" in i["name"])
    noms = [i["name"] for i in _parcourir(client, org, tresorier, dossier_note["id"]).json()["items"]]
    assert noms == ["2026-10-15 Facture Hono Élodie Revelles.jpg"]


def test_saisir_une_depense_propose_la_nature(client, db_session, ecole, espion, monkeypatch):
    """« + » sans nature (§7 quinquies) : un prof lu sur la pièce = honoraires,
    une autre personne = note de frais (établie, corrigeable par le
    trésorier), personne = achat ; la nature proposée se change tant que
    c'est à valider, et le fichier suit dans Docs ; déjà payée = Payé sans
    bruit."""
    tresorier, membre = ecole["tresorier"], ecole["eleve"]
    org = ecole["ecole"].id
    prof = Comptes().create(db_session, ecole_id=org, role="professeur", nom="Revelles", prenom="Élodie", email="elodie@test.fr")
    lecteur = LecteurFacture(date="2026-10-15", montant_centimes=48000, commercant="Elodie REVELLES", description="Cours")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)

    honoraires = _etablir(client, tresorier, None)
    assert honoraires["nature"] == "honoraires" and honoraires["personne"]["person_id"] == prof.id and honoraires["etablie"]

    lecteur.lu = {"date": "2026-10-14", "montant_centimes": 740, "commercant": "Vinci Autoroutes", "description": "Péage Margot Perrin"}
    frais = _etablir(client, tresorier, None)
    assert frais["nature"] == "frais" and frais["personne"]["nom"] == "Margot Perrin" and frais["titre"] == "Frais octobre 2026"
    # Établie par le trésorier : il la valide lui-même, et elle est à son nom pour elle.
    assert client.post(f"/notes-frais/notes/{frais['id']}/valider", headers=entetes_session(tresorier)).status_code == 200
    assert [n["id"] for n in client.get("/notes-frais/moi", headers=entetes_session(membre)).json()["notes"]] == [frais["id"]]

    lecteur.lu = {"date": "2026-10-12", "montant_centimes": 3990, "commercant": "Amazon", "description": "Câbles"}
    achat = _etablir(client, tresorier, None)
    assert achat["nature"] == "achat" and achat["fournisseur"] == "Amazon"
    # À valider : rien dans Docs, le nom proposé (Seb, 16/12).
    assert _achats_de_la_saison(client, org, tresorier, "2026-2027") == []
    assert achat["nom_propose"] == "2026-10-12 Facture Amazon 39,90.jpg"

    # La proposition était fausse : c'est un ticket de Margot ; le fichier va dans son dossier.
    corrige = client.patch(
        f"/notes-frais/notes/{achat['id']}", json={"nature": "frais", "person_id": membre.id}, headers=entetes_session(tresorier)
    )
    assert corrige.status_code == 200, corrige.text
    assert corrige.json()["nature"] == "frais" and corrige.json()["personne"]["nom"] == "Margot Perrin"
    assert corrige.json()["titre"] == "Frais octobre 2026" and corrige.json()["fournisseur"] is None
    # Le nom et le dossier proposés suivent.
    assert corrige.json()["nom_propose"] == "2026-10-12 Ticket Margot Perrin 39,90.jpg"
    assert "Notes de frais" in corrige.json()["rangement"] and f"Frais octobre 2026 ({achat['id']})" in corrige.json()["rangement"]
    # Pas de nature sans personne : « Pour qui ? » avant de valider.
    sans = client.patch(f"/notes-frais/notes/{achat['id']}", json={"nature": "honoraires"}, headers=entetes_session(tresorier))
    assert sans.json()["personne"] is None
    assert client.post(f"/notes-frais/notes/{achat['id']}/valider", headers=entetes_session(tresorier)).status_code == 400
    # Déjà payée avant d'être dans l'appli : « C'est payé » depuis À valider, sans mail au prof.
    client.patch(f"/notes-frais/notes/{achat['id']}", json={"person_id": prof.id}, headers=entetes_session(tresorier))
    virement = _operation(db_session, org, -3990, "2026-10-20", "VIR SEPA REVELLES")
    avant = len(espion.mails)
    paye = client.post(f"/notes-frais/notes/{achat['id']}/payee", json={"operation_id": virement.id}, headers=entetes_session(tresorier))
    assert paye.status_code == 200 and paye.json()["statut"] == "remboursee"
    assert len(espion.mails) == avant

    # Une note envoyée par la personne elle-même ne change pas de nature.
    envoyee = _envoyer(client, membre, [_depense(client, membre)["id"]]).json()
    refuse = client.patch(f"/notes-frais/notes/{envoyee['id']}", json={"nature": "achat"}, headers=entetes_session(tresorier))
    assert refuse.status_code == 400 and not envoyee["etablie"]
    # Validée : la nature ne bouge plus.
    assert client.patch(
        f"/notes-frais/notes/{frais['id']}", json={"nature": "achat"}, headers=entetes_session(tresorier)
    ).status_code == 400


def test_saisir_une_depense_factures_et_preuves_de_virement(client, db_session, ecole, monkeypatch):
    """Dossier de factures 2025-2026 de Seb (étude du 31/10) : une facture
    faite par une personne = honoraires (membre ou extérieur) ; une facture
    de société adressée à un membre = sa note de frais, à l'association =
    achat ; la preuve d'un virement n'est pas une dépense : elle paie une
    pièce, et son IBAN remplit le RIB qui manquait."""
    tresorier, membre = ecole["tresorier"], ecole["eleve"]
    org = ecole["ecole"].id
    boyer = Comptes().create(db_session, ecole_id=org, role="professeur", nom="Boyer", prenom="Sophie", email="sb@test.fr")
    lecteur = LecteurFacture(date="2025-11-30", montant_centimes=94800, commercant="SOPHIE BOYER", emetteur_personne=True,
                             client="Ecole de danse contretemps", description="Cours de danse Novembre 2025")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    honoraires = _etablir(client, tresorier, None)
    assert honoraires["nature"] == "honoraires" and honoraires["personne"]["person_id"] == boyer.id
    assert honoraires["rib"] is None

    # Intervenant extérieur (Seb : note de frais, pas honoraires), inconnu : son nom prêt pour « Pour qui ? ».
    lecteur.lu = dict(date="2025-10-31", montant_centimes=5600, commercant="Thibault Taniou", emetteur_personne=True,
                      client="Contre Temps Danse", description="Prestation de danse classique")
    taniou = _etablir(client, tresorier, None)
    assert taniou["nature"] == "frais" and taniou["personne"] is None and taniou["fournisseur"] == "Thibault Taniou"

    # Société, facturée à un membre : c'est lui qui a payé.
    lecteur.lu = dict(date="2026-08-10", montant_centimes=14090, commercant="Onlineprinters", emetteur_personne=False,
                      client="Ecole de danse Contretemps, Madame Margot PERRIN", description="Flyers et affiches")
    flyers = _etablir(client, tresorier, None)
    assert flyers["nature"] == "frais" and flyers["personne"]["nom"] == "Margot Perrin"
    # Société, facturée à l'association : achat.
    lecteur.lu = dict(date="2026-01-01", montant_centimes=41760, commercant="MAIF", emetteur_personne=False,
                      client="CONTRETEMPS", description="Assurance 2026")
    assert _etablir(client, tresorier, None)["nature"] == "achat"

    # Preuve du virement à Sophie : page de plus sur sa facture, RIB rempli.
    lecteur.lu = dict(sorte="virement", date="2025-12-05", montant_centimes=94800, beneficiaire="BOYER SOPHIE",
                      iban=IBAN, motif="FACT1125-SOPHIE/CONTRETEMPS")
    preuve = _etablir(client, tresorier, None)
    assert preuve["id"] == honoraires["id"] and preuve["sorte"] == "virement"
    assert preuve["preuve"]["beneficiaire"] == "BOYER SOPHIE" and preuve["preuve"]["interne"] is False
    assert len(preuve["depenses"][0]["pieces"]) == 2 and preuve["rib"]["iban"] == IBAN
    assert client.get("/notes-frais/moi", headers=entetes_session(boyer)).json()["rib"]["iban"] == IBAN
    # Payée avant l'appli : on valide et « J'ai fait le virement » date de la preuve, pas de RIB à demander.
    assert client.post(f"/notes-frais/notes/{honoraires['id']}/valider", headers=entetes_session(tresorier)).status_code == 200
    assert client.post(f"/notes-frais/notes/{honoraires['id']}/virement", headers=entetes_session(tresorier)).json()["statut"] == "viree"

    # Virement vers un compte de l'association, ou sans pièce : rien n'est créé.
    lecteur.lu = dict(sorte="virement", date="2026-08-05", montant_centimes=500000, beneficiaire="ASSOCIATION CONTRETEMPS DU BEAUSSET")
    interne = _etablir(client, tresorier, None)
    assert interne["id"] is None and interne["preuve"]["interne"] is True
    lecteur.lu = dict(sorte="virement", date="2026-02-11", montant_centimes=41765, beneficiaire="AMIF")
    seule = _etablir(client, tresorier, None)
    assert seule["id"] is None and seule["preuve"]["interne"] is False
    puce = client.get("/notes-frais/tresorerie?filtre=achat", headers=entetes_session(tresorier)).json()
    assert [n["fournisseur"] for n in puce["notes"]] == ["MAIF"]


def test_la_banque_decide(client, db_session, ecole, espion):
    """Seb, 31/10 : une ligne du compte du même montant et au même nom est
    rattachée toute seule (photo ou preuve de virement), la pièce reste À
    valider et passe Payé quand un trésorier la valide ; le montant seul
    reste proposé ; une preuve sans pièce montre la ligne ; rattachée à
    tort, « Pas cette ligne » tant que ce n'est pas validé, puis Détacher
    tant que la saison n'est pas clôturée."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    boyer = Comptes().create(db_session, ecole_id=org, role="professeur", nom="Boyer", prenom="Sophie", email="sb@test.fr")
    novembre = _operation(db_session, org, -94800, "2025-12-05", "VIR INST FACT1125-SOPHIE BOYER")
    janvier = _operation(db_session, org, -94800, "2026-02-09", "VIR INST FACT0226BOYER/CONTRETE")
    _operation(db_session, org, -41760, "2026-02-11", "VIR INST MAIF")
    _operation(db_session, org, -36400, "2026-08-12", "PRLV CARTE 364")  # montant seul, pas de nom
    entetes = entetes_session(tresorier)

    lecteur = LecteurFacture(date="2025-11-30", montant_centimes=94800, commercant="SOPHIE BOYER", emetteur_personne=True,
                             client="Contretemps", description="Cours de danse Novembre 2025")
    main.notes_frais_client.ports.lecteur = lecteur
    try:
        # Montant + nom : la ligne la plus proche de la facture est rattachée, la pièce reste À valider.
        boyer_11 = _etablir(client, tresorier, None)
        assert boyer_11["statut"] == "envoyee" and boyer_11["operation_id"] == novembre.id and boyer_11["detachable"]
        assert boyer_11["operation"]["libelle"] == "VIR INST FACT1125-SOPHIE BOYER" and boyer_11["paiement_propose"] is None
        # La validation du trésorier la passe Payé, sans prévenir la prof (c'était déjà réglé).
        validee = client.post(f"/notes-frais/notes/{boyer_11['id']}/valider", headers=entetes).json()
        assert validee["statut"] == "remboursee" and validee["operation_id"] == novembre.id
        assert not [n for n in espion.notifications if n[0] == boyer.id]
        lecteur.lu = dict(date="2026-01-31", montant_centimes=94800, commercant="SOPHIE BOYER", emetteur_personne=True,
                          client="Contretemps", description="Cours de danse Janvier 2026")
        boyer_01 = _etablir(client, tresorier, None)
        assert boyer_01["statut"] == "envoyee" and boyer_01["operation_id"] == janvier.id
        # Société : le nom du fournisseur suffit.
        lecteur.lu = dict(date="2026-01-01", montant_centimes=41760, commercant="MAIF", emetteur_personne=False, client="CONTRETEMPS")
        assert _etablir(client, tresorier, None)["operation_id"] is not None
        # Montant seul : proposé, pas rattaché.
        lecteur.lu = dict(date="2026-07-22", montant_centimes=36400, commercant="Picture Impact Production", emetteur_personne=False,
                          client="Contretemps")
        dvd = _etablir(client, tresorier, None)
        assert dvd["operation_id"] is None and dvd["paiement_propose"]["libelle"] == "PRLV CARTE 364"
        # Personne inconnue : la ligne est rattachée quand même, Valider demandera « Pour qui ? ».
        _operation(db_session, org, -5600, "2025-11-10", "VIR TANIOU THIBAULT")
        lecteur.lu = dict(date="2025-10-31", montant_centimes=5600, commercant="Thibault Taniou", emetteur_personne=True, client="Contretemps")
        taniou = _etablir(client, tresorier, None)
        assert taniou["statut"] == "envoyee" and taniou["personne"] is None and taniou["operation_id"] is not None
        assert client.post(f"/notes-frais/notes/{taniou['id']}/valider", headers=entetes).status_code == 400

        # Deux fois 948 € Boyer : la preuve du 09/02 va à la facture de janvier, pas à celle de novembre.
        lecteur.lu = dict(sorte="virement", date="2026-02-09", montant_centimes=94800, beneficiaire="BOYER SOPHIE", motif="FACT0226BOYER")
        assert _etablir(client, tresorier, None)["id"] == boyer_01["id"]
        lecteur.lu = dict(sorte="virement", date="2025-12-05", montant_centimes=94800, beneficiaire="BOYER SOPHIE", motif="FACT1125-SOPHIE")
        assert _etablir(client, tresorier, None)["id"] == boyer_11["id"]
        # Preuve de virement : sa pièce est là, la ligne du compte aussi → rattachée, à valider.
        ligne_dvd = _operation(db_session, org, -36400, "2026-08-12", "VIR INST FACT2026014 PICTURE IMPACT")
        lecteur.lu = dict(sorte="virement", date="2026-08-12", montant_centimes=36400, beneficiaire="PICTURE IMPACT PRODUCTION",
                          motif="VIR INST FACT2026014 CONTRETEMP")
        preuve = _etablir(client, tresorier, None)
        assert preuve["id"] == dvd["id"] and preuve["statut"] == "envoyee" and preuve["operation_id"] == ligne_dvd.id
        # Preuve sans pièce : la ligne du compte est montrée, rien n'est créé.
        revelles = _operation(db_session, org, -72575, "2025-12-05", "VIR INST FACT1125-STELLINA REVELLES")
        lecteur.lu = dict(sorte="virement", date="2025-12-05", montant_centimes=72575, beneficiaire="REVELLES STELLINA", motif="FACT1125-STELLINA")
        seule = _etablir(client, tresorier, None)
        assert seule["id"] is None and seule["preuve"]["operation"]["id"] == revelles.id
    finally:
        main.notes_frais_client.ports.lecteur = None

    # « Pas cette ligne » avant validation : la pièce reste À valider, la ligne est libre et proposée à nouveau.
    url = f"/notes-frais/notes/{boyer_01['id']}"
    detachee = client.post(f"{url}/detacher", headers=entetes)
    assert detachee.status_code == 200 and detachee.json()["statut"] == "envoyee" and detachee.json()["operation_id"] is None
    assert detachee.json()["paiement_propose"]["id"] == janvier.id
    assert client.post(f"{url}/detacher", headers=entetes).status_code == 400
    # « C'est payé » la reprend ; rattachée à tort une fois payée : Détacher la remet À valider.
    assert client.post(f"{url}/payee", json={"operation_id": janvier.id}, headers=entetes).json()["statut"] == "remboursee"
    assert client.post(f"{url}/detacher", headers=entetes).json()["statut"] == "envoyee"
    assert client.post(f"{url}/payee", json={"operation_id": janvier.id}, headers=entetes).json()["statut"] == "remboursee"
    # Saison clôturée : la banque a décidé, on ne détache plus.
    import datetime as dt

    from finances.models import FinClosing

    db_session.add(FinClosing(org_id=org, season_id=1, start_date=dt.date(2025, 9, 1), end_date=dt.date(2026, 8, 31), result=0, balances=[]))
    db_session.commit()
    assert client.post(f"{url}/detacher", headers=entetes).status_code == 400
    payees = client.get("/notes-frais/tresorerie?filtre=honoraires", headers=entetes).json()["notes"]
    assert all(n["detachable"] is False for n in payees if n["statut"] == "remboursee")
    assert client.post(f"{url}/detacher", headers=entetes_session(ecole["eleve"])).status_code == 403


def test_revenir_en_arriere_et_annuler_une_piece(client, db_session, ecole, espion):
    """Seb, 31/10 : le trésorier (ou Super User) ramène une pièce une étape
    en arrière (Envoyé / Préparé → À payer, À payer → À valider), jamais
    une pièce payée rattachée à la banque sans la détacher ; « Annuler »
    défait tout, quel que soit l'état : une note envoyée par un membre lui
    revient à envoyer, une pièce établie part à la corbeille."""
    tresorier, admin, eleve = ecole["tresorier"], ecole["admin"], ecole["eleve"]
    entetes = entetes_session(tresorier)
    prof, note = _honoraires_a_payer(client, db_session, ecole)
    url = f"/notes-frais/notes/{note['id']}"
    client.put(f"{url}/rib", json={"iban": IBAN, "titulaire": "L MARTIN"}, headers=entetes)
    client.put("/notes-frais/payeurs", json={"person_ids": [admin.id]}, headers=entetes)
    assert client.post(f"{url}/preparer", json={"payeur_id": admin.id}, headers=entetes).json()["statut"] == "preparee"
    # Préparé → À payer (plus de payeur), puis À payer → À valider, puis rien à défaire.
    retour = client.post(f"{url}/revenir", headers=entetes).json()
    assert retour["statut"] == "validee" and retour["payeur"] is None and retour["prepare_le"] is None
    assert client.post(f"{url}/virement", headers=entetes).json()["statut"] == "viree"
    retour = client.post(f"{url}/revenir", headers=entetes).json()
    assert retour["statut"] == "validee" and retour["vire_le"] is None
    assert client.post(f"{url}/revenir", headers=entetes).json()["statut"] == "envoyee"
    assert client.post(f"{url}/revenir", headers=entetes).status_code == 400
    assert client.post(f"{url}/revenir", headers=entetes_session(eleve)).status_code == 403
    # Payée et rattachée à la banque : ni revenir ni annuler sans détacher.
    ligne = _operation(db_session, ecole["ecole"].id, -48000, "2026-10-20", "VIR MARTIN LUCIE")
    assert client.post(f"{url}/payee", json={"operation_id": ligne.id}, headers=entetes).json()["statut"] == "remboursee"
    assert client.post(f"{url}/revenir", headers=entetes).status_code == 400
    assert client.delete(url, headers=entetes).status_code == 400
    assert client.post(f"{url}/detacher", headers=entetes).json()["statut"] == "envoyee"
    # Annuler une pièce établie : partie.
    assert client.delete(url, headers=entetes).status_code == 204
    assert client.post(f"{url}/revenir", headers=entetes).status_code == 404

    # Annuler la note envoyée (et validée) par un membre : ses dépenses lui reviennent, il est prévenu.
    d = _depense(client, eleve)
    envoyee = _envoyer(client, eleve, [d["id"]]).json()
    assert client.post(f"/notes-frais/notes/{envoyee['id']}/valider", headers=entetes).json()["statut"] == "validee"
    assert client.delete(f"/notes-frais/notes/{envoyee['id']}", headers=entetes).status_code == 204
    espace = client.get("/notes-frais/moi", headers=entetes_session(eleve)).json()
    assert [x["id"] for x in espace["a_envoyer"]] == [d["id"]] and espace["notes"] == []
    assert (eleve.id, "Note de frais annulée") in espion.notifications


def test_etablir_reserve_aux_tresoriers_et_supprimer_une_photo_ratee(client, ecole):
    tresorier = ecole["tresorier"]
    reponse = client.post(
        "/notes-frais/etablir", data={"nature": "achat"},
        files={"fichier": ("x.jpg", io.BytesIO(b"x"), "image/jpeg")}, headers=entetes_session(ecole["admin"]),
    )
    assert reponse.status_code == 403
    # Sans lecture : montant à compléter avant de valider.
    note = _etablir(client, tresorier, "achat")
    assert note["total_centimes"] == 0
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(tresorier)).status_code == 400
    assert client.delete(f"/notes-frais/notes/{note['id']}", headers=entetes_session(tresorier)).status_code == 204
    assert client.get("/notes-frais/tresorerie?filtre=achat", headers=entetes_session(tresorier)).json()["notes"] == []
    # Saisie complète sans photo : validée en même temps.
    saisi = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Mondial Tissus", date="2026-10-20",
                     montant_centimes="12000", valider="true")
    assert saisi["statut"] == "validee" and saisi["total_centimes"] == 12000


def test_note_etablie_par_le_tresorier_pour_quelqu_un_est_validee(client, ecole, espion):
    tresorier, eleve = ecole["tresorier"], ecole["eleve"]
    pour = {**entetes_session(tresorier), "X-Pour-Personne": str(eleve.id)}
    d = client.post("/notes-frais/depenses", json={"date": "2026-10-12", "montant_centimes": 1500}, headers=pour).json()
    nb_mails = len(espion.mails)
    note = client.post("/notes-frais/notes", json={"depense_ids": [d["id"]], "rib": {"iban": IBAN}}, headers=pour).json()
    assert note["statut"] == "validee"
    # Pas de « Nouvelle note de frais » aux trésoriers : c'est déjà fait.
    assert len(espion.mails) == nb_mails


def test_commande_range_les_anciennes_enveloppes_dans_docs(client, db_session, ecole, tmp_path):
    """python -m app.ranger_notes_frais : une note envoyée avant le 29 octobre
    a ses photos sur le disque ; la commande les met dans Docs (ou reprend la
    copie qui y est déjà) et vide le disque."""
    from app.ranger_notes_frais import ranger
    from notes_frais.models import Depense, NoteFrais

    eleve = ecole["eleve"]
    d = _depense(client, eleve)
    _photo(client, eleve, d["id"])
    ancienne = NoteFrais(org_id=ecole["ecole"].id, person_id=eleve.id, titre="Avant", statut="validee")
    db_session.add(ancienne)
    db_session.flush()
    db_session.get(Depense, d["id"]).note_id = ancienne.id
    db_session.commit()
    disque = tmp_path / "notes" / str(ecole["ecole"].id) / f"{eleve.id} Margot Perrin" / "depenses"
    assert len(list(disque.iterdir())) == 1

    assert ranger(db_session, essai=True) == (1, 1)
    assert len(list(disque.iterdir())) == 1
    assert ranger(db_session) == (1, 1)
    assert not list(disque.iterdir())
    assert ranger(db_session) == (0, 0)
    piece_id = client.get("/notes-frais/moi", headers=entetes_session(eleve)).json()["notes"][0]["depenses"][0]["pieces"][0]["id"]
    assert client.get(f"/notes-frais/pieces/{piece_id}", headers=entetes_session(eleve)).content == b"jpeg"


# --- Virements (financier.md §8.3 bis) ---


def _honoraires_a_payer(client, db_session, ecole):
    prof = Comptes().create(
        db_session, ecole_id=ecole["ecole"].id, role="professeur", nom="Martin", prenom="Lucie", email="lucie@test.fr"
    )
    note = _etablir(client, ecole["tresorier"], "honoraires", contenu=None, person_id=str(prof.id), date="2026-10-15",
                    montant_centimes="48000", valider="true")
    return prof, note


def _a_faire(client, qui):
    """Badges des puces de Pièces : ce qui attend une action de qui regarde."""
    return client.get("/notes-frais/tresorerie/compteurs", headers=entetes_session(qui)).json()


def test_aide_au_virement_et_faire_payer_par_quelqu_un(client, db_session, ecole, espion):
    tresorier, admin = ecole["tresorier"], ecole["admin"]
    prof, note = _honoraires_a_payer(client, db_session, ecole)
    assert note["statut"] == "validee" and note["rib"] is None
    url = f"/notes-frais/notes/{note['id']}"
    # Pas de RIB : rien à préparer.
    assert client.post(f"{url}/virement", headers=entetes_session(tresorier)).status_code == 400
    rib = client.put(f"{url}/rib", json={"iban": IBAN, "titulaire": "L MARTIN"}, headers=entetes_session(tresorier))
    assert rib.status_code == 200 and rib.json()["rib"]["iban"] == IBAN
    # Gardé aussi sur la fiche du prof.
    assert client.get("/notes-frais/moi", headers=entetes_session(prof)).json()["rib"]["iban"] == IBAN

    liste = client.get("/notes-frais/virements", headers=entetes_session(tresorier)).json()
    [ligne] = liste["virements"]
    assert ligne["beneficiaire"] == "L MARTIN" and ligne["libelle_virement"] == "Contretemps honoraires oct 2026"
    assert [p["nom"] for p in liste["payeurs"]] == ["Julia Dho"]
    assert _a_faire(client, tresorier) == {"frais": 0, "honoraires": 0, "achat": 0, "vente": 0, "salaire": 0, "virements": 1, "a_trancher": 0, "rapprocher": 0, "a_valider": 0}

    # « Qui paie » : Ana, qui a l'appli de la banque.
    reglage = client.put("/notes-frais/payeurs", json={"person_ids": [admin.id]}, headers=entetes_session(tresorier))
    assert [p["nom"] for p in reglage.json()] == ["Ana Roux"]
    assert client.post(f"{url}/preparer", json={"payeur_id": tresorier.id}, headers=entetes_session(tresorier)).status_code == 400
    prepare = client.post(f"{url}/preparer", json={"payeur_id": admin.id}, headers=entetes_session(tresorier))
    assert prepare.status_code == 200 and prepare.json()["statut"] == "preparee"
    assert prepare.json()["payeur"]["nom"] == "Ana Roux" and prepare.json()["prepare_par"]["nom"] == "Julia Dho"
    assert (admin.id, "Virement à faire") in espion.notifications
    # Préparé : à faire pour Ana (trésorière adjointe), plus pour Julia.
    assert _a_faire(client, tresorier)["virements"] == 0
    Comptes().ajouter_role(db_session, admin, roles.TRESORIER)
    assert _a_faire(client, admin)["virements"] == 1

    fait = client.post(f"{url}/virement", headers=entetes_session(tresorier))
    assert fait.status_code == 200 and fait.json()["statut"] == "viree"
    assert client.post(f"{url}/virement", headers=entetes_session(tresorier)).status_code == 400
    # Réservé aux trésoriers.
    assert client.get("/notes-frais/virements", headers=entetes_session(ecole["eleve"])).status_code == 403


# --- Vu sur le compte (financier.md §8.3 bis, rapprochement) ---


def _operation(db_session, org_id, montant, jour, libelle):
    import datetime as dt

    from finances.models import FinAccount, FinOperation

    compte = db_session.query(FinAccount).filter_by(org_id=org_id).first()
    if compte is None:
        compte = FinAccount(org_id=org_id, number="401", name="Compte courant", kind="checking")
        db_session.add(compte)
        db_session.flush()
    jour = dt.date.fromisoformat(jour)
    operation = FinOperation(account_id=compte.id, position=0, date=jour, value_date=jour, label=libelle, amount=montant)
    db_session.add(operation)
    db_session.commit()
    return operation


def test_envoye_puis_vu_sur_le_compte_paye(client, db_session, ecole, espion):
    tresorier, admin = ecole["tresorier"], ecole["admin"]
    prof, note = _honoraires_a_payer(client, db_session, ecole)
    url = f"/notes-frais/notes/{note['id']}"
    client.put(f"{url}/rib", json={"iban": IBAN, "titulaire": "L MARTIN"}, headers=entetes_session(tresorier))
    client.put("/notes-frais/payeurs", json={"person_ids": [admin.id]}, headers=entetes_session(tresorier))
    client.post(f"{url}/preparer", json={"payeur_id": admin.id}, headers=entetes_session(tresorier))
    client.post(f"{url}/virement", headers=entetes_session(tresorier))
    # Envoyé, pas encore vu sur le compte : on attend la banque.
    assert _a_faire(client, tresorier)["virements"] == 0

    org = ecole["ecole"].id
    _operation(db_session, org, -48000, "2026-09-01", "VIR SEPA AUTRE")  # trop tôt
    autre = _operation(db_session, org, -48000, "2026-11-02", "VIR SEPA DUPONT")
    bonne = _operation(db_session, org, -48000, "2026-11-03", "VIR SEPA MARTIN LUCIE")
    [ligne] = client.get("/notes-frais/virements", headers=entetes_session(tresorier)).json()["virements"]
    assert ligne["paiement_propose"]["id"] == bonne.id
    # Envoyé et vu sur le compte : reste « C'est payé ».
    assert _a_faire(client, tresorier)["virements"] == 1

    # Mauvais montant ou opération d'une autre pièce : refusé.
    petite = _operation(db_session, org, -100, "2026-11-03", "VIR")
    assert client.post(f"{url}/payee", json={"operation_id": petite.id}, headers=entetes_session(tresorier)).status_code == 400
    paye = client.post(f"{url}/payee", json={"operation_id": bonne.id}, headers=entetes_session(tresorier))
    assert paye.status_code == 200 and paye.json()["statut"] == "remboursee" and paye.json()["operation_id"] == bonne.id
    # Prévenus : celle qui a préparé (ici Julia elle-même : non), et le prof.
    assert (prof.id, "Honoraires payés") in espion.notifications
    [ligne] = client.get("/notes-frais/virements", headers=entetes_session(tresorier)).json()["virements"]
    assert ligne["statut"] == "remboursee" and ligne["paiement_propose"] is None

    # L'opération prise n'est plus proposée à une autre pièce.
    _, autre_note = _honoraires_a_payer_bis(client, db_session, ecole)
    propose = client.get("/notes-frais/tresorerie?filtre=honoraires", headers=entetes_session(tresorier)).json()["notes"]
    assert next(n for n in propose if n["id"] == autre_note["id"])["paiement_propose"]["id"] == autre.id


def _honoraires_a_payer_bis(client, db_session, ecole):
    prof = Comptes().create(
        db_session, ecole_id=ecole["ecole"].id, role="professeur", nom="Pesenti", prenom="Anna", email="anna@test.fr"
    )
    return prof, _etablir(client, ecole["tresorier"], "honoraires", contenu=None, person_id=str(prof.id),
                          date="2026-10-20", montant_centimes="48000", valider="true")


def test_achat_deja_paye_par_carte(client, db_session, ecole, monkeypatch):
    """« Déjà payé ? » : l'achat lu trouve son débit carte (même montant, sans
    le nom : proposé) ; confirmé, il passe Payé sans passer par Virements."""
    tresorier = ecole["tresorier"]
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2025-02-09", montant_centimes=3990, commercant="Amazon"),
    )
    carte = _operation(db_session, ecole["ecole"].id, -3990, "2025-02-10", "CB 0902 PAIEMENT INTERNET")
    note = _etablir(client, tresorier, "achat")
    assert note["statut"] == "envoyee" and note["paiement_propose"]["id"] == carte.id
    paye = client.post(f"/notes-frais/notes/{note['id']}/payee", json={"operation_id": carte.id}, headers=entetes_session(tresorier))
    assert paye.json()["statut"] == "remboursee"
    assert client.get("/notes-frais/virements", headers=entetes_session(tresorier)).json()["virements"][0]["id"] == note["id"]


def _vue_tresorier(client, qui, note):
    """La pièce telle que la liste du trésorier la montre (propositions comprises)."""
    notes = client.get(f"/notes-frais/tresorerie?filtre={note['nature']}", headers=entetes_session(qui)).json()["notes"]
    return next(n for n in notes if n["id"] == note["id"])


def test_paiement_possible_meme_nom_autre_montant_ou_virement_groupe(client, db_session, ecole):
    """Seb, 1er/11 : aucune ligne du montant exact → l'appli cherche quand
    même. Même nom, autre montant : « paiement possible » avec l'écart, à
    confirmer. Un virement pour deux factures : la ligne fait la somme des
    deux pièces de la personne, un toucher rattache les deux."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    entetes = entetes_session(tresorier)
    thomas = Comptes().create(db_session, ecole_id=org, role="professeur", nom="Thomas", prenom="Marie", email="mt@test.fr")
    une = _etablir(client, tresorier, "honoraires", contenu=None, person_id=str(thomas.id), date="2025-11-30", montant_centimes="19800")
    deux = _etablir(client, tresorier, "honoraires", contenu=None, person_id=str(thomas.id), date="2025-12-31", montant_centimes="19800")
    assert une["paiement_propose"] is None and une["paiements_possibles"] == []

    groupe = _operation(db_session, org, -39600, "2026-01-08", "VIR SEPA MARIE THOMAS")
    une = _vue_tresorier(client, tresorier, une)
    assert une["paiement_propose"] is None
    [possible] = une["paiements_possibles"]
    assert possible["operation"]["id"] == groupe.id and possible["ecart_centimes"] == 19800
    assert [a["id"] for a in possible["aussi"]] == [deux["id"]] and possible["aussi"][0]["titre"] == "Honoraires décembre 2025"

    # Un toucher rattache les deux pièces à la même ligne : Payé toutes les deux.
    paye = client.post(f"/notes-frais/notes/{une['id']}/payee", json={"operation_id": groupe.id, "aussi": [deux["id"]]}, headers=entetes)
    assert paye.status_code == 200, paye.text
    assert paye.json()["statut"] == "remboursee" and paye.json()["operation"]["id"] == groupe.id
    deux = _vue_tresorier(client, tresorier, deux)
    assert deux["statut"] == "remboursee" and deux["operation"]["id"] == groupe.id

    # Même nom, autre montant, rien à grouper : l'écart est dit, le trésorier décide.
    achat = _etablir(client, tresorier, "achat", contenu=None, fournisseur="L'Occitane", date="2026-07-01", montant_centimes="27171")
    ligne = _operation(db_session, org, -76600, "2026-07-03", "CB 0107 L'OCCITANE")
    _operation(db_session, org, -76600, "2026-07-03", "CB 0107 AMAZON")  # pas son nom : pas proposée
    achat = _vue_tresorier(client, tresorier, achat)
    [possible] = achat["paiements_possibles"]
    assert possible["operation"]["id"] == ligne.id and possible["ecart_centimes"] == 49429 and possible["aussi"] == []
    paye = client.post(f"/notes-frais/notes/{achat['id']}/payee", json={"operation_id": ligne.id}, headers=entetes)
    assert paye.status_code == 200 and paye.json()["statut"] == "remboursee"
    # Une ligne qui n'a ni le montant ni le nom reste refusée…
    autre = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Castorama", date="2026-07-01", montant_centimes="1000")
    refus = client.post(f"/notes-frais/notes/{autre['id']}/payee", json={"operation_id": groupe.id}, headers=entetes)
    assert refus.status_code == 400
    # … sauf quand le trésorier la choisit lui-même (lettrage à la main, Seb 10/11) : tout débit libre, l'écart reste.
    libre = _operation(db_session, org, -2500, "2026-07-05", "CB 0507 BRICO DEPOT")
    credit = _operation(db_session, org, 2500, "2026-07-05", "REM CHQ 12")
    assert client.post(f"/notes-frais/notes/{autre['id']}/payee", json={"operation_id": credit.id, "manuel": True}, headers=entetes).status_code == 400
    assert client.post(f"/notes-frais/notes/{autre['id']}/payee", json={"operation_id": ligne.id, "manuel": True}, headers=entetes).status_code == 400  # déjà prise
    main = client.post(f"/notes-frais/notes/{autre['id']}/payee", json={"operation_id": libre.id, "manuel": True}, headers=entetes)
    assert main.status_code == 200, main.text
    assert main.json()["statut"] == "remboursee" and main.json()["operation"]["id"] == libre.id and main.json()["ecart_centimes"] == 1500
    # Numéro de pièce à la validation (financier.md §8.7) : par saison et par journal, jamais repris.
    assert _vue_tresorier(client, tresorier, une)["numero_piece"] == "HO-2025-001"
    assert _vue_tresorier(client, tresorier, deux)["numero_piece"] == "HO-2025-002"
    assert _vue_tresorier(client, tresorier, achat)["numero_piece"] == "AC-2025-001"
    assert _vue_tresorier(client, tresorier, autre)["numero_piece"] == "AC-2025-002"
    # Saison clôturée (financier.md §8.7, cadenas) : ses transactions bancaires sont validées, plus de rattachement.
    import datetime as dt

    from finances.models import FinClosing

    tardive = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Brico Dépôt", date="2026-07-10", montant_centimes="500")
    fermee = _operation(db_session, org, -500, "2026-07-12", "CB 1207 BRICO DEPOT")
    db_session.add(FinClosing(org_id=org, season_id=1, start_date=dt.date(2025, 9, 1), end_date=dt.date(2026, 8, 31), result=0, balances=[]))
    db_session.commit()
    assert _vue_tresorier(client, tresorier, tardive)["operation_id"] is None
    refus = client.post(f"/notes-frais/notes/{tardive['id']}/payee", json={"operation_id": fermee.id, "manuel": True}, headers=entetes)
    assert refus.status_code == 400 and "clôturée" in refus.json()["detail"]


def test_annuler_un_import(client, db_session, ecole, monkeypatch):
    """Seb, 1er/11 : un import (lot de fichiers déposés d'un coup) s'annule
    dans l'appli : ses pièces encore À valider sont défaites, une pièce
    déjà validée ne bouge pas ; « dernier import » dit ce qu'il reste."""
    tresorier = ecole["tresorier"]
    entetes = entetes_session(tresorier)
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2026-10-09", montant_centimes=3990, commercant="Amazon", description="Câbles"),
    )
    assert client.get("/notes-frais/imports/dernier", headers=entetes).json() is None
    lot = "lot-2026-11-01-a"
    premiere = _etablir(client, tresorier, "achat", batch_id=lot)
    deuxieme = _etablir(client, tresorier, "achat", batch_id=lot)
    validee = _etablir(client, tresorier, "achat", batch_id=lot)
    assert client.post(f"/notes-frais/notes/{validee['id']}/valider", headers=entetes).status_code == 200
    seule = _etablir(client, tresorier, "achat")  # saisie une par une : pas dans le lot

    dernier = client.get("/notes-frais/imports/dernier", headers=entetes).json()
    assert dernier["batch_id"] == lot and dernier["a_valider"] == 2 and dernier["total"] == 3

    annule = client.post(f"/notes-frais/imports/{lot}/annuler", headers=entetes)
    assert annule.status_code == 200 and annule.json() == {"annulees": 2}
    restantes = {n["id"] for n in client.get("/notes-frais/tresorerie?filtre=achat", headers=entetes).json()["notes"]}
    assert premiere["id"] not in restantes and deuxieme["id"] not in restantes
    assert validee["id"] in restantes and seule["id"] in restantes
    assert client.get("/notes-frais/imports/dernier", headers=entetes).json() is None
    assert client.get("/notes-frais/imports/dernier", headers=entetes_session(ecole["eleve"])).status_code == 403


def test_categories_sont_les_comptes_de_charges_du_plan(client, db_session, ecole):
    """Seb, 30/10 : une fois le plan comptable là, les catégories en sont les
    comptes de charges ; une pièce garde sa catégorie (son compte)."""
    tresorier = entetes_session(ecole["tresorier"])
    plan = client.get("/finances/chart", headers=tresorier).json()["accounts"]
    charges = sorted((a["number"], a["label"]) for a in plan if a["nature"] == "depense" and a["active"])
    categories = client.get("/notes-frais/categories", headers=tresorier).json()
    assert [(c["code"], c["libelle"]) for c in categories] == charges
    # Le crayon mène au plan : plus de liste libre.
    assert client.put("/notes-frais/categories", json={"libelles": ["Costumes"]}, headers=tresorier).status_code == 400
    fournitures = next(c for c in categories if c["code"] == "606")
    achat = client.post("/notes-frais/etablir", data={"nature": "achat", "fournisseur": "Castorama", "date": "2026-10-01",
                                                    "montant_centimes": "4500", "categorie_id": str(fournitures["id"])}, headers=tresorier)
    assert achat.status_code == 201, achat.text
    assert achat.json()["depenses"][0]["categorie"]["id"] == fournitures["id"]



# --- Ventes (financier.md §8.12, Seb 19/11) ---


def test_vente_a_plusieurs_lignes_rangee_dans_ventes_au_nom_du_compte(client, db_session, ecole, monkeypatch):
    """Une vente : de qui, date, une ou plusieurs lignes (compte de produits,
    montant) ; ses comptes ne sont jamais des catégories de dépense ; son
    fichier va dans VENTES › le nom du compte de la première ligne ; validée,
    elle est À encaisser (numéro VE), jamais dans Virements ni à payer."""
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    org = ecole["ecole"].id
    plan = client.get("/finances/chart", headers=t).json()["accounts"]
    produits = sorted((a["number"], a["label"]) for a in plan if a["nature"] == "recette" and a["active"])
    ventes = client.get("/notes-frais/categories?ventes=true", headers=t).json()
    assert [(c["code"], c["libelle"]) for c in ventes] == produits
    depenses = client.get("/notes-frais/categories", headers=t).json()
    assert not {c["code"] for c in depenses} & {c["code"] for c in ventes}
    cotisations = next(c for c in ventes if c["code"] == "756")
    autres = next(c for c in ventes if c["code"] == "758")

    import json
    lignes = [{"categorie_id": cotisations["id"], "montant_centimes": 96000}, {"categorie_id": autres["id"], "montant_centimes": 28000}]
    vente = _etablir(client, tresorier, "vente", fournisseur="Gala du 14 juin", date="2026-10-16", lignes=json.dumps(lignes))
    assert vente["nature"] == "vente" and vente["fournisseur"] == "Gala du 14 juin" and vente["titre"] == "Gala du 14 juin"
    assert vente["total_centimes"] == 124000 and [d["montant_centimes"] for d in vente["depenses"]] == [96000, 28000]
    assert vente["paiement_propose"] is None and vente["paiements_possibles"] == []


    puce = client.get("/notes-frais/tresorerie?filtre=vente", headers=t).json()
    assert [n["id"] for n in puce["notes"]] == [vente["id"]] and puce["compteurs"]["vente"] == 1
    # Une seule ligne maintenant : celle qui porte le fichier reste.
    corrige = client.patch(f"/notes-frais/notes/{vente['id']}", json={"lignes": [{"categorie_id": cotisations["id"], "montant_centimes": 124000}]}, headers=t)
    assert corrige.status_code == 200, corrige.text
    assert [d["montant_centimes"] for d in corrige.json()["depenses"]] == [124000]
    assert corrige.json()["depenses"][0]["pieces"]

    valide = client.post(f"/notes-frais/notes/{vente['id']}/valider", headers=t)
    assert valide.status_code == 200 and valide.json()["statut"] == "validee"
    assert valide.json()["numero_piece"] == "VE-2026-001"
    saison = _enfant(client, org, tresorier, None, "Saison 2026-2027")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    dossier = _enfant(client, org, tresorier, _enfant(client, org, tresorier, financier["id"], "VENTES")["id"], "COTISATIONS")
    noms = [i["name"] for i in _parcourir(client, org, tresorier, dossier["id"]).json()["items"]]
    assert noms == ["2026-10-16 Vente Gala du 14 juin 1240,00.jpg"]
    assert client.get("/notes-frais/virements", headers=t).json()["virements"] == []
    assert client.get("/notes-frais/tresorerie/compteurs", headers=t).json()["virements"] == 0
    # Pas un fournisseur à payer, et pas dans « Mes notes de frais » du trésorier.
    from finances_contretemps.adapter import pieces_a_payer
    assert pieces_a_payer(db_session, org) == []
    assert client.get("/notes-frais/moi", headers=t).json()["notes"] == []


def test_vente_saisie_a_la_main_sans_fichier_ne_cree_rien_dans_docs(client, ecole):
    """Règle du 10/11 : sans fichier, rien dans Docs ; sans compte, la vente
    irait directement dans VENTES."""
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    org = ecole["ecole"].id
    client.get("/finances/chart", headers=t)  # le plan de base de l'école
    subvention = next(c for c in client.get("/notes-frais/categories?ventes=true", headers=t).json() if c["code"] == "740")
    vente = _etablir(client, tresorier, "vente", contenu=None, fournisseur="Mairie de Sanary", date="2026-10-02",
                     montant_centimes="150000", categorie_id=str(subvention["id"]), valider="true")
    assert vente["statut"] == "validee" and vente["depenses"][0]["sans_justificatif"]
    saison = _enfant(client, org, tresorier, None, "Saison 2026-2027")
    financier = saison and _enfant(client, org, tresorier, saison["id"], "Financier")
    ventes = financier and _enfant(client, org, tresorier, financier["id"], "VENTES")
    assert not ventes or _parcourir(client, org, tresorier, ventes["id"]).json()["items"] == []


def test_une_recette_lue_est_proposee_en_vente(client, ecole, monkeypatch):
    """La lecture dit « vente » (bordereau de remise, reçu émis par le club) :
    la pièce est proposée en Vente, au nom de qui a payé."""
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(sorte="vente", date="2026-10-18", montant_centimes=36000, commercant="Contretemps",
                       client="Famille Martin", description="Stage de Pâques"),
    )
    note = _etablir(client, ecole["tresorier"], None)
    assert note["nature"] == "vente" and note["fournisseur"] == "Famille Martin" and note["total_centimes"] == 36000

def _vente_a_encaisser(client, tresorier, lignes, qui="Gala du 14 juin", jour="2026-10-16"):
    import json

    t = entetes_session(tresorier)
    client.get("/finances/chart", headers=t)
    comptes = {c["code"]: c["id"] for c in client.get("/notes-frais/categories?ventes=true", headers=t).json()}
    corps = [{"categorie_id": comptes[code], "montant_centimes": montant} for code, montant in lignes]
    return _etablir(client, tresorier, "vente", contenu=None, fournisseur=qui, date=jour, lignes=json.dumps(corps), valider="true")


def test_vente_encaissee_par_le_credit_de_la_banque(client, db_session, ecole):
    """Étape 2 (financier.md §8.12) : le crédit du même montant, à date proche,
    est proposé ; « Rattacher » la passe Encaissée et donne ses comptes à la
    ligne de banque (ventilée), au journal VE ; Détacher défait tout."""
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    org = ecole["ecole"].id
    vente = _vente_a_encaisser(client, tresorier, [("756", 96000), ("758", 28000)])
    _operation(db_session, org, -124000, "2026-10-18", "PRLV MEME MONTANT")  # un débit ne l'encaisse pas
    credit = _operation(db_session, org, 124000, "2026-10-19", "REM CHQ 0004530")
    from finances.models import FinAccount
    db_session.query(FinAccount).filter_by(org_id=org).update({"bank_balance": 0})  # un solde connu : le Grand livre en part
    db_session.commit()
    vente = client.get("/notes-frais/tresorerie?filtre=vente", headers=t).json()["notes"][0]
    assert vente["statut"] == "validee" and vente["paiement_propose"]["id"] == credit.id
    assert client.get("/notes-frais/tresorerie/compteurs", headers=t).json()["rapprocher"] == 1
    paire = client.get("/notes-frais/rapprochement?debut=2026-09-01", headers=t).json()["paires"]
    assert [(p["id"], p["nature"], p["etat"], p["paire"]["operation"]["id"]) for p in paire] == [(vente["id"], "Vente", "À encaisser", credit.id)]

    encaissee = client.post(f"/notes-frais/notes/{vente['id']}/payee", json={"operation_id": credit.id}, headers=t)
    assert encaissee.status_code == 200, encaissee.text
    assert encaissee.json()["statut"] == "remboursee" and encaissee.json()["operation"]["id"] == credit.id
    assert encaissee.json()["ecart_centimes"] == 0
    fiche = client.get(f"/finances/operations/{credit.id}", headers=t).json()
    assert sorted((l["number"], l["amount"]) for l in fiche["lines"]) == [("756", 960.0), ("758", 280.0)]
    ecritures = client.get(f"/finances/operations/{credit.id}/entries", headers=t).json()["entries"]
    assert ecritures and all(e["journal"] == "VE" for e in ecritures)
    assert client.get("/notes-frais/rapprochement?debut=2026-09-01", headers=t).json()["rattachees"][0]["ecart_centimes"] == 0

    detachee = client.post(f"/notes-frais/notes/{vente['id']}/detacher", headers=t)
    assert detachee.status_code == 200 and detachee.json()["statut"] == "validee"
    assert client.get(f"/finances/operations/{credit.id}", headers=t).json()["lines"] == []


def test_vente_a_un_autre_montant_l_ecart_est_montre_jamais_corrige(client, db_session, ecole):
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    org = ecole["ecole"].id
    vente = _vente_a_encaisser(client, tresorier, [("756", 36000)], qui="Famille Martin")
    credit = _operation(db_session, org, 34800, "2026-10-20", "VIR FAMILLE MARTIN")
    vente = client.get("/notes-frais/tresorerie?filtre=vente", headers=t).json()["notes"][0]
    assert vente["paiement_propose"] is None
    assert [(p["operation"]["id"], p["ecart_centimes"]) for p in vente["paiements_possibles"]] == [(credit.id, -1200)]
    encaissee = client.post(f"/notes-frais/notes/{vente['id']}/payee", json={"operation_id": credit.id}, headers=t).json()
    assert encaissee["statut"] == "remboursee" and encaissee["ecart_centimes"] == -1200
    # La somme ne fait pas la banque : rien n'est confirmé sur la ligne, la trésorière voit l'écart.
    assert client.get(f"/finances/operations/{credit.id}", headers=t).json()["lines"] == []


def test_vente_encaissee_en_especes_entre_dans_la_caisse(client, ecole):
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    vente = _vente_a_encaisser(client, tresorier, [("706", 30000), ("758", 6000)], qui="Stage de Pâques")
    especes = client.post(f"/notes-frais/notes/{vente['id']}/especes", headers=t)
    assert especes.status_code == 200, especes.text
    assert especes.json()["statut"] == "remboursee" and especes.json()["especes"] and especes.json()["operation"] is None
    caisse = client.get("/finances/cash", headers=t).json()
    assert caisse["balance"] == 360.0
    assert sorted((l["label"], l["account"]["number"], l["amount"]) for l in caisse["lines"]) == [
        ("VE-2026-001 Stage de Pâques", "706", 300.0), ("VE-2026-001 Stage de Pâques", "758", 60.0),
    ]
    annulee = client.post(f"/notes-frais/notes/{vente['id']}/detacher", headers=t)
    assert annulee.status_code == 200 and annulee.json()["statut"] == "validee"
    assert client.get("/finances/cash", headers=t).json()["lines"] == []


def test_credits_sans_vente_dans_rapprocher_seulement_si_l_ecole_saisit_des_ventes(client, db_session, ecole):
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    org = ecole["ecole"].id
    credit = _operation(db_session, org, 4500, "2026-10-05", "VIR COTISATION DUPONT")
    assert client.get("/notes-frais/rapprochement?debut=2026-09-01", headers=t).json()["credits_sans_vente"] == []
    _vente_a_encaisser(client, tresorier, [("756", 9900)], qui="Famille Martin")
    credits = client.get("/notes-frais/rapprochement?debut=2026-09-01", headers=t).json()["credits_sans_vente"]
    assert [c["id"] for c in credits] == [credit.id]


def test_remise_de_cheques_detaillee_une_ligne_par_cheque(client, db_session, ecole, monkeypatch):
    """Une remise qui liste ses chèques (financier.md §8.12) : une ligne par
    chèque, avec son nom et le compte de la dernière vente à ce nom (sinon de
    la dernière vente) ; encaissée, la banque est ventilée par compte."""
    import json

    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    org = ecole["ecole"].id
    client.get("/finances/chart", headers=t)
    comptes = {c["code"]: c["id"] for c in client.get("/notes-frais/categories?ventes=true", headers=t).json()}
    avant = [{"categorie_id": comptes["706"], "montant_centimes": 15000, "nom": "Famille Martin"},
             {"categorie_id": comptes["756"], "montant_centimes": 4500, "nom": "Club voisin"}]
    _etablir(client, tresorier, "vente", contenu=None, fournisseur="Remise d'octobre", date="2026-10-02", lignes=json.dumps(avant), valider="true")

    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(sorte="vente", date="2026-10-20", montant_centimes=24000, description="Remise de chèques",
                       cheques=(("famille martin", 15000), ("Durand", 9000))),
    )
    remise = _etablir(client, tresorier, None)
    assert remise["nature"] == "vente" and remise["total_centimes"] == 24000
    assert [(d["description"], d["montant_centimes"], d["categorie"]["code"]) for d in remise["depenses"]] == [
        ("famille martin", 15000, "706"), ("Durand", 9000, "756"),
    ]
    # Les noms se corrigent dans la fiche, ligne par ligne.
    lignes = [{"categorie_id": comptes["706"], "montant_centimes": 15000, "nom": "Famille Martin"},
              {"categorie_id": comptes["706"], "montant_centimes": 9000, "nom": "Famille Durand"}]
    corrige = client.patch(f"/notes-frais/notes/{remise['id']}", json={"lignes": lignes}, headers=t).json()
    assert [d["description"] for d in corrige["depenses"]] == ["Famille Martin", "Famille Durand"]
    client.post(f"/notes-frais/notes/{remise['id']}/valider", headers=t)
    credit = _operation(db_session, org, 24000, "2026-10-21", "REM CHQ 0004531")
    encaissee = client.post(f"/notes-frais/notes/{remise['id']}/payee", json={"operation_id": credit.id}, headers=t)
    assert encaissee.status_code == 200, encaissee.text
    # Deux chèques sur le même compte : une seule ligne de ventilation.
    assert [(l["number"], l["amount"]) for l in client.get(f"/finances/operations/{credit.id}", headers=t).json()["lines"]] == [("706", 240.0)]


def test_aucun_compte_ne_convient_la_lecture_propose_d_en_creer_un(client, ecole, monkeypatch):
    """financier.md §8.2 bis : la même lecture propose un compte du plan
    quand aucun ne convient ; « Créer ce compte » l'ajoute au plan et le pose
    sur la ligne. Un compte de la mauvaise classe n'est pas proposé."""
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    client.get("/finances/chart", headers=t)
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2026-10-15", montant_centimes=8900, commercant="Danse Shop", description="Chaussons",
                       compte_propose=("6068", "Fournitures de danse")),
    )
    achat = _etablir(client, tresorier, "achat")
    ligne = achat["depenses"][0]
    assert ligne["categorie"] is None and ligne["compte_propose"] == "6068 Fournitures de danse"
    assert client.post(f"/notes-frais/depenses/{ligne['id']}/creer-compte", headers=entetes_session(ecole["eleve"])).status_code == 403
    cree = client.post(f"/notes-frais/depenses/{ligne['id']}/creer-compte", headers=t)
    assert cree.status_code == 200, cree.text
    assert cree.json()["depenses"][0]["categorie"]["code"] == "6068" and cree.json()["depenses"][0]["compte_propose"] is None
    plan = client.get("/finances/chart", headers=t).json()["accounts"]
    assert [(a["label"], a["nature"]) for a in plan if a["number"] == "6068"] == [("Fournitures de danse", "depense")]
    assert "6068" in {c["code"] for c in client.get("/notes-frais/categories", headers=t).json()}

    # Une recette lue avec un compte de charges proposé : rien n'est proposé.
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(sorte="vente", date="2026-10-16", montant_centimes=5000, client="Famille Roux", compte_propose=("6068", "X")),
    )
    vente = _etablir(client, tresorier, None)
    assert vente["nature"] == "vente" and vente["depenses"][0]["compte_propose"] is None


# --- Personnes extérieures (§7 quater) ---


def test_personne_exterieure_payee_comme_un_membre(client, db_session, ecole, espion, monkeypatch):
    """Un prof invité, pas membre : ajouté depuis « Pour qui ? » avec son mail
    et son IBAN, reconnu sur la photo de sa facture, payé, prévenu par mail."""
    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    corps = {"nom": "Jacques  Pesanti", "email": "jacques@test.fr", "rib": {"iban": IBAN, "titulaire": "J PESANTI"}}
    assert client.post("/notes-frais/exterieurs", json=corps, headers=entetes_session(ecole["eleve"])).status_code == 403
    ajoute = client.post("/notes-frais/exterieurs", json=corps, headers=t)
    assert ajoute.status_code == 201
    jacques = ajoute.json()
    assert jacques["nom"] == "Jacques Pesanti" and jacques["role"] == "extérieur"

    # « Pour qui ? » : les membres d'abord, puis les extérieurs.
    personnes = client.get("/notes-frais/personnes", headers=t).json()
    assert [p["nom"] for p in personnes][-1] == "Jacques Pesanti" and len(personnes) == 4

    # La photo de sa facture le reconnaît, son RIB est recopié.
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2026-10-15", montant_centimes=15000, commercant="Jacques PESANTI", description="Stage de tango"),
    )
    note = _etablir(client, tresorier, "honoraires")
    assert note["personne"]["nom"] == "Jacques Pesanti" and note["rib"]["iban"] == IBAN
    url = f"/notes-frais/notes/{note['id']}"
    assert client.post(f"{url}/valider", headers=t).status_code == 200
    assert client.post(f"{url}/virement", headers=t).status_code == 200
    operation = _operation(db_session, ecole["ecole"].id, -15000, date.today().isoformat(), "VIR SEPA PESANTI")
    assert client.post(f"{url}/payee", json={"operation_id": operation.id}, headers=t).status_code == 200
    [mail] = [m for m in espion.mails if m["a"] == ["jacques@test.fr"]]
    assert mail["sujet"] == "Honoraires payés : Honoraires octobre 2026"

    # Corrigé puis retiré de la liste : plus proposé, la note garde son nom.
    [ligne] = client.get("/notes-frais/exterieurs", headers=t).json()
    assert ligne["email"] == "jacques@test.fr" and ligne["rib"]["iban"] == IBAN
    corps["email"] = "jp@test.fr"
    assert client.put(f"/notes-frais/exterieurs/{ligne['id']}", json=corps, headers=t).status_code == 200
    assert client.get("/notes-frais/exterieurs", headers=t).json()[0]["email"] == "jp@test.fr"
    assert client.delete(f"/notes-frais/exterieurs/{ligne['id']}", headers=t).status_code == 204
    assert "Jacques Pesanti" not in [p["nom"] for p in client.get("/notes-frais/personnes", headers=t).json()]
    [paye] = client.get("/notes-frais/virements", headers=t).json()["virements"]
    assert paye["personne"]["nom"] == "Jacques Pesanti" and paye["statut"] == "remboursee"


def test_demander_son_rib_a_un_exterieur(client, ecole, espion):
    """Mail ou téléphone facultatifs ; sans RIB, un mail le lui demande, la
    réponse va au trésorier."""
    t = entetes_session(ecole["tresorier"])
    sans_mail = client.post("/notes-frais/exterieurs", json={"nom": "Ana Lopez", "telephone": "06 12 34 56 78"}, headers=t)
    assert sans_mail.status_code == 201
    [ana] = client.get("/notes-frais/exterieurs", headers=t).json()
    assert ana["telephone"] == "06 12 34 56 78" and ana["rib"] is None
    assert client.post(f"/notes-frais/exterieurs/{ana['id']}/demander-rib", headers=t).status_code == 400

    corps = {"nom": "Ana Lopez", "email": "ana.lopez@test.fr", "telephone": "06 12 34 56 78"}
    client.put(f"/notes-frais/exterieurs/{ana['id']}", json=corps, headers=t)
    assert client.post(f"/notes-frais/exterieurs/{ana['id']}/demander-rib", headers=t).status_code == 204
    [mail] = espion.mails
    assert mail["a"] == ["ana.lopez@test.fr"] and "RIB" in mail["sujet"]
    assert mail["repondre_a"] == "julia@test.fr" and "Bonjour Ana Lopez" in mail["texte"]
    assert client.post(
        f"/notes-frais/exterieurs/{ana['id']}/demander-rib", headers=entetes_session(ecole["eleve"])
    ).status_code == 403


def test_rapprochement_des_pieces_en_pdf(client, db_session, ecole):
    """Seb, 6/11 : la preuve pour le validateur, à tout moment : chaque pièce
    payée avec la ligne du compte qui la paie (et l'écart), ce qui attend,
    les débits sans pièce."""
    import pymupdf

    tresorier = ecole["tresorier"]
    org = tresorier.ecole_id
    entetes = entetes_session(tresorier)
    payee = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Onlineprinters", date="2026-03-02", montant_centimes="12000")
    ligne = _operation(db_session, org, -12500, "2026-03-04", "CB ONLINEPRINTERS")
    assert client.post(f"/notes-frais/notes/{payee['id']}/payee", json={"operation_id": ligne.id}, headers=entetes).status_code == 200
    _etablir(client, tresorier, "achat", contenu=None, fournisseur="Castorama", date="2026-03-10", montant_centimes="4500")
    _operation(db_session, org, -3000, "2026-03-12", "PRLV MYSTERE")
    _operation(db_session, org, -9900, "2026-05-01", "CB HORS PERIODE")

    reponse = client.get("/notes-frais/rapprochement.pdf", params={"debut": "2026-03-01", "fin": "2026-03-31"}, headers=entetes)
    assert reponse.status_code == 200 and reponse.headers["content-type"] == "application/pdf"
    texte = "".join(p.get_text() for p in pymupdf.open(stream=reponse.content, filetype="pdf"))
    assert "Rapprochement des pièces" in texte and "1 pièce(s) lettrée(s)" in texte
    assert "Onlineprinters" in texte and "CB ONLINEPRINTERS" in texte and "5,00 €" in texte  # l'écart
    assert "Castorama" in texte and "À valider" in texte
    assert "PRLV MYSTERE" in texte and "CB HORS PERIODE" not in texte and "CB ONLINEPRINTERS" in texte
    # Un membre n'y a pas droit.
    assert client.get("/notes-frais/rapprochement.pdf", params={"debut": "2026-03-01", "fin": "2026-03-31"}, headers=entetes_session(ecole["eleve"])).status_code == 403


def test_plus_tard_puis_a_trancher_et_dossier_a_traiter(client, db_session, ecole):
    """Seb, 6/11 : « Plus tard » dans la revue : la pièce reste À valider,
    passe dans À trancher et son fichier dans Docs › Financier › A TRAITER ;
    la décision la range à sa place. Une pièce établie refusée attend aussi
    dans A TRAITER."""
    tresorier = ecole["tresorier"]
    org = tresorier.ecole_id
    entetes = entetes_session(tresorier)
    achat = _etablir(client, tresorier, "achat", fournisseur="Castorama", date="2026-03-10", montant_centimes="4500")
    autre = _etablir(client, tresorier, "achat", fournisseur="Leroy Merlin", date="2026-03-11", montant_centimes="1000")

    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    assert _enfant(client, org, tresorier, financier["id"], "A TRAITER") is None

    tard = client.post(f"/notes-frais/notes/{achat['id']}/plus-tard", headers=entetes)
    assert tard.status_code == 200 and tard.json()["statut"] == "envoyee" and tard.json()["plus_tard"] is True
    assert tard.json()["rangement"] == "Financier › A TRAITER"
    a_traiter = _enfant(client, org, tresorier, financier["id"], "A TRAITER")
    assert [i["name"] for i in _parcourir(client, org, tresorier, a_traiter["id"]).json()["items"]] == ["2026-03-10 Facture Castorama 45,00.jpg"]

    puce = client.get("/notes-frais/tresorerie?filtre=a_trancher", headers=entetes).json()
    assert [n["id"] for n in puce["notes"]] == [achat["id"]]
    assert puce["compteurs"]["a_trancher"] == 1 and puce["compteurs"]["achat"] == 1  # l'autre reste à valider

    # Refusée (pièce établie) : rejoint A TRAITER.
    refus = client.post(f"/notes-frais/notes/{autre['id']}/refuser", json={"motif": "Doublon"}, headers=entetes)
    assert refus.status_code == 200
    a_trancher = client.get("/notes-frais/tresorerie?filtre=a_trancher", headers=entetes).json()["notes"]
    assert sorted(n["id"] for n in a_trancher) == sorted([achat["id"], autre["id"]])
    assert all(n["rangement"] == "Financier › A TRAITER" for n in a_trancher)

    # Décision : validée → le fichier part dans ACHATS › 03.2026, plus rien dans A TRAITER pour elle.
    valide = client.post(f"/notes-frais/notes/{achat['id']}/valider", headers=entetes)
    assert valide.status_code == 200 and valide.json()["plus_tard"] is False and valide.json()["rangement"] == "Financier › ACHATS › 03.2026"
    achats = _enfant(client, org, tresorier, financier["id"], "ACHATS")
    mois = _enfant(client, org, tresorier, achats["id"], "03.2026")
    assert [i["name"] for i in _parcourir(client, org, tresorier, mois["id"]).json()["items"]] == ["2026-03-10 Facture Castorama 45,00.jpg"]
    assert [i["name"] for i in _parcourir(client, org, tresorier, a_traiter["id"]).json()["items"]] == ["2026-03-11 Facture Leroy Merlin 10,00.jpg"]
    assert client.get("/notes-frais/tresorerie?filtre=achat", headers=entetes).json()["compteurs"]["a_trancher"] == 1


def test_regler_l_ecart_d_une_piece_payee(client, db_session, ecole):
    """Seb, 6/11 : une ligne de 122 € pour une pièce de 120 € : « il nous
    rembourse » ou « on laisse tomber » ; une ligne de 118 € : « on lui doit
    encore » crée une pièce À payer du reste. La décision se lit sur la pièce
    et dans le rapprochement."""
    tresorier = ecole["tresorier"]
    org = tresorier.ecole_id
    entetes = entetes_session(tresorier)
    trop = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Onlineprinters", date="2026-03-02", montant_centimes="12000")
    ligne = _operation(db_session, org, -12200, "2026-03-04", "CB ONLINEPRINTERS")
    paye = client.post(f"/notes-frais/notes/{trop['id']}/payee", json={"operation_id": ligne.id}, headers=entetes).json()
    assert paye["ecart_centimes"] == 200 and paye["ecart_regle"] is None
    # Le sens de l'écart commande les choix.
    assert client.post(f"/notes-frais/notes/{trop['id']}/ecart", json={"choix": "pay_rest"}, headers=entetes).status_code == 400
    regle = client.post(f"/notes-frais/notes/{trop['id']}/ecart", json={"choix": "refund"}, headers=entetes)
    assert regle.status_code == 200 and regle.json()["ecart_regle"] == "refund"

    pas_assez = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Castorama", date="2026-03-10", montant_centimes="12000")
    ligne = _operation(db_session, org, -11800, "2026-03-12", "CB CASTORAMA")
    paye = client.post(f"/notes-frais/notes/{pas_assez['id']}/payee", json={"operation_id": ligne.id}, headers=entetes).json()
    assert paye["ecart_centimes"] == -200
    regle = client.post(f"/notes-frais/notes/{pas_assez['id']}/ecart", json={"choix": "pay_rest"}, headers=entetes)
    assert regle.status_code == 200 and regle.json()["ecart_regle"] == "pay_rest"
    virements = client.get("/notes-frais/virements", headers=entetes).json()["virements"]
    [reste] = [v for v in virements if v["titre"] == "Reste dû : Castorama"]
    assert reste["statut"] == "validee" and reste["total_centimes"] == 200 and reste["fournisseur"] == "Castorama"
    assert reste["solde_de"] == pas_assez["id"]  # au Grand livre Complet : un paiement de plus, pas une seconde facture

    sans_ecart = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Amazon", date="2026-03-15", montant_centimes="3990")
    ligne = _operation(db_session, org, -3990, "2026-03-16", "CB AMAZON")
    client.post(f"/notes-frais/notes/{sans_ecart['id']}/payee", json={"operation_id": ligne.id}, headers=entetes)
    assert client.post(f"/notes-frais/notes/{sans_ecart['id']}/ecart", json={"choix": "write_off"}, headers=entetes).status_code == 400

    import pymupdf

    reponse = client.get("/notes-frais/rapprochement.pdf", params={"debut": "2026-03-01", "fin": "2026-03-31"}, headers=entetes)
    texte = "".join(p.get_text() for p in pymupdf.open(stream=reponse.content, filetype="pdf"))
    assert "remboursement attendu" in texte and "reste dû à payer" in texte


def test_deja_payee_attend_dans_rapprocher_pas_dans_virements(client, db_session, ecole):
    """Seb, 9/11 (§7 septies) : une facture s'enregistre sans chercher son
    paiement. « Déjà payée » la valide et la met en attente dans Rapprocher,
    pas dans Virements ; quand la ligne arrive, l'appli propose la paire et
    « C'est elle » la rattache."""
    tresorier = ecole["tresorier"]
    org = tresorier.ecole_id
    entetes = entetes_session(tresorier)
    temu = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Temu", date="2026-03-26", montant_centimes="30503")
    assert temu["a_rapprocher"] is False

    deja = client.post(f"/notes-frais/notes/{temu['id']}/deja-payee", headers=entetes)
    assert deja.status_code == 200, deja.text
    assert deja.json()["statut"] == "validee" and deja.json()["a_rapprocher"] is True
    assert deja.json()["rangement"] == "Financier › ACHATS › 03.2026"
    assert client.get("/notes-frais/virements", headers=entetes).json()["virements"] == []
    compteurs = client.get("/notes-frais/tresorerie/compteurs", headers=entetes).json()
    assert compteurs["virements"] == 0 and compteurs["rapprocher"] == 1

    # Rien sur le compte : la pièce attend, sans paire.
    etat = client.get("/notes-frais/rapprochement", params={"debut": "2026-03-01", "fin": "2026-03-31"}, headers=entetes).json()
    assert etat["paires"] == [] and [p["etat"] for p in etat["sans_paiement"]] == ["À rapprocher"]

    # La ligne arrive : même montant, même nom → paire sûre, à confirmer d'un toucher.
    ligne = _operation(db_session, org, -30503, "2026-03-26", "PAIEMENT CB 2503 IRELAND TEMU")
    etat = client.get("/notes-frais/rapprochement", params={"debut": "2026-03-01", "fin": "2026-03-31"}, headers=entetes).json()
    assert etat["sans_paiement"] == [] and len(etat["paires"]) == 1
    paire = etat["paires"][0]
    assert paire["id"] == temu["id"] and paire["paire"]["operation"]["id"] == ligne.id and paire["paire"]["sure"] is True
    assert [l["id"] for l in etat["lignes_sans_piece"]] == [ligne.id]

    payee = client.post(f"/notes-frais/notes/{temu['id']}/payee", json={"operation_id": ligne.id}, headers=entetes)
    assert payee.status_code == 200 and payee.json()["statut"] == "remboursee" and payee.json()["a_rapprocher"] is False
    etat = client.get("/notes-frais/rapprochement", params={"debut": "2026-03-01", "fin": "2026-03-31"}, headers=entetes).json()
    assert etat["paires"] == [] and etat["lignes_sans_piece"] == [] and [p["id"] for p in etat["rattachees"]] == [temu["id"]]
    assert client.get("/notes-frais/tresorerie/compteurs", headers=entetes).json()["rapprocher"] == 0

    # Revenir en arrière sur une « déjà payée » la remet À valider, sans la marque.
    autre = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Shein", date="2026-03-10", montant_centimes="14056")
    assert client.post(f"/notes-frais/notes/{autre['id']}/deja-payee", headers=entetes).status_code == 200
    retour = client.post(f"/notes-frais/notes/{autre['id']}/revenir", headers=entetes).json()
    assert retour["statut"] == "envoyee" and retour["a_rapprocher"] is False
    # Une pièce qui a déjà sa ligne ne se marque pas « déjà payée » ; un membre n'a pas accès au rapprochement.
    assert client.post(f"/notes-frais/notes/{temu['id']}/deja-payee", headers=entetes).status_code == 400
    assert client.get("/notes-frais/rapprochement", headers=entetes_session(ecole["eleve"])).status_code == 403


def test_transaction_sans_piece_justifiee_ou_justificatif_demande(client, db_session, ecole, espion):
    """Seb, 10/11 (§7 octies) : comme Qonto et Pennylane, une transaction
    bancaire sans pièce se justifie sans facture (une raison) ou son
    justificatif se demande à une personne, qui est prévenue."""
    tresorier, eleve = ecole["tresorier"], ecole["eleve"]
    org = tresorier.ecole_id
    entetes = entetes_session(tresorier)
    frais = _operation(db_session, org, -1200, "2026-03-05", "FRAIS TENUE DE COMPTE")
    amazon = _operation(db_session, org, -4599, "2026-03-09", "CB AMAZON PAIEMENT")
    periode = {"debut": "2026-03-01", "fin": "2026-03-31"}

    # Justifier sans facture : la transaction sort des sans pièce, avec sa raison.
    assert client.post(f"/notes-frais/rapprochement/transactions/{frais.id}/justifier", json={"raison": "  "}, headers=entetes).status_code == 400
    assert client.post(f"/notes-frais/rapprochement/transactions/{frais.id}/justifier", json={"raison": "Frais bancaires du CIC"}, headers=entetes).status_code == 204
    etat = client.get("/notes-frais/rapprochement", params=periode, headers=entetes).json()
    assert [l["id"] for l in etat["lignes_sans_piece"]] == [amazon.id]
    assert etat["justifiees"] == [{"id": frais.id, "date": "2026-03-05", "libelle": "FRAIS TENUE DE COMPTE", "montant_centimes": -1200, "compte": "Compte courant", "avis": None, "raison": "Frais bancaires du CIC"}]
    # Dans Financier › Comptes, elle est « Justifiée » (Seb, 20/11).
    from finances_contretemps.adapter import operations_justifiees

    assert operations_justifiees(db_session, org) == {frais.id}

    # Demander le justificatif : notification + mail à la personne, « demandé à … le … » sur la transaction.
    margot = next(p for p in client.get("/notes-frais/personnes", headers=entetes).json() if "Margot" in p["nom"])
    assert client.post(f"/notes-frais/rapprochement/transactions/{amazon.id}/demander", json={"person_id": 999999}, headers=entetes).status_code == 404
    assert client.post(f"/notes-frais/rapprochement/transactions/{amazon.id}/demander", json={"person_id": margot["person_id"]}, headers=entetes).status_code == 204
    assert espion.notifications[-1][1] == "Facture à envoyer"
    assert espion.mails[-1]["a"] == ["margot@test.fr"] and "CB AMAZON PAIEMENT" in espion.mails[-1]["texte"] and "45,99" in espion.mails[-1]["texte"]
    assert espion.mails[-1]["repondre_a"] == "julia@test.fr"
    etat = client.get("/notes-frais/rapprochement", params=periode, headers=entetes).json()
    assert etat["lignes_sans_piece"][0]["demande"]["personne"] == margot["nom"]
    import pymupdf

    texte = "".join(p.get_text() for p in pymupdf.open(stream=client.get("/notes-frais/rapprochement.pdf", params=periode, headers=entetes).content, filetype="pdf"))
    assert "Raison" in texte and "Frais bancaires du CIC" in texte and f"à {margot['nom']}" in texte

    # Retirer la justification : la transaction revient dans les sans pièce.
    assert client.delete(f"/notes-frais/rapprochement/transactions/{frais.id}/justifier", headers=entetes).status_code == 204
    etat = client.get("/notes-frais/rapprochement", params=periode, headers=entetes).json()
    assert len(etat["lignes_sans_piece"]) == 2 and etat["justifiees"] == []

    # Une transaction qui a déjà sa pièce ne se justifie pas ; inconnue : 404 ; un membre n'y a pas droit.
    # Même montant, même nom : la banque décide, la facture Amazon est rattachée d'elle-même.
    payee = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Amazon", date="2026-03-09", montant_centimes="4599")
    assert payee["operation"]["id"] == amazon.id
    assert client.post(f"/notes-frais/rapprochement/transactions/{amazon.id}/justifier", json={"raison": "x"}, headers=entetes).status_code == 400
    assert client.post(f"/notes-frais/rapprochement/transactions/999999/justifier", json={"raison": "x"}, headers=entetes).status_code == 404
    assert client.post(f"/notes-frais/rapprochement/transactions/{frais.id}/justifier", json={"raison": "x"}, headers=entetes_session(eleve)).status_code == 403


def test_repartir_a_zero_sur_la_saison(client, db_session, ecole, espion):
    """financier.md §8.7 « Repartir à zéro sur cette saison » (Seb, 10/11) :
    les pièces de la saison (payées ou non), les comptes confirmés sur ses
    transactions et les justifications « sans facture » sont défaits d'un
    coup ; les transactions bancaires restent. Trésorier seulement, le nom
    de la saison retapé confirme."""
    from finances_contretemps import saisons_de_l_ecole

    tresorier, admin = ecole["tresorier"], ecole["admin"]
    org = ecole["ecole"].id
    entetes = entetes_session(tresorier)
    prof, note = _honoraires_a_payer(client, db_session, ecole)
    achat = _etablir(client, tresorier, "achat")
    bonne = _operation(db_session, org, -48000, "2026-11-03", "VIR SEPA MARTIN LUCIE")
    sans = _operation(db_session, org, -1500, "2026-11-04", "CB TIMBRES")
    classee = _operation(db_session, org, -2000, "2026-11-05", "CB AMAZON")
    assert client.post(f"/notes-frais/notes/{note['id']}/payee", json={"operation_id": bonne.id}, headers=entetes).status_code == 200
    client.post(f"/notes-frais/rapprochement/transactions/{sans.id}/justifier", json={"raison": "Timbres"}, headers=entetes)
    compte = next(a for a in client.get("/finances/chart", headers=entetes).json()["accounts"] if a["number"] == "606")
    assert client.put(f"/finances/operations/{classee.id}/accounts", json={"lines": [{"accountId": compte["id"]}]}, headers=entetes).status_code == 200
    saison = next(s for s in saisons_de_l_ecole(db_session, org) if s.start_date <= "2026-11-03" <= s.end_date)

    url = f"/finances/seasons/{saison.id}/reset"
    assert client.post(url, json={"confirm": saison.name}, headers=entetes_session(admin)).status_code == 403
    assert client.post(url, json={"confirm": "2020-2021"}, headers=entetes).status_code == 400
    fait = client.post(url, json={"confirm": saison.name}, headers=entetes)
    assert fait.status_code == 200 and fait.json() == {"pieces": 2, "lines": 1, "chart": None}

    for filtre in ("honoraires", "achat"):
        assert client.get(f"/notes-frais/tresorerie?filtre={filtre}", headers=entetes).json()["notes"] == []
    assert client.get(f"/finances/operations/{classee.id}", headers=entetes).json()["lines"] == []
    sans_piece = client.get("/notes-frais/rapprochement", headers=entetes).json()
    assert {bonne.id, sans.id, classee.id} <= {t["id"] for t in sans_piece["lignes_sans_piece"]} and sans_piece["justifiees"] == []
    # Rien à zéro une seconde fois, et la banque est toujours là.
    # Plan comptable mémorisé : la seconde fois, il est remis aussi.
    copie = client.post("/finances/chart/snapshot", json={"comment": "Avant l'entraînement"}, headers=entetes)
    assert copie.status_code == 200 and copie.json()["comment"] == "Avant l'entraînement"
    assert [s["id"] for s in client.get("/finances/chart", headers=entetes).json()["snapshots"]] == [copie.json()["id"]]
    assert client.post(url, json={"confirm": saison.name, "snapshotId": 999}, headers=entetes).status_code == 404
    remis = client.post(url, json={"confirm": saison.name}, headers=entetes).json()
    assert remis["pieces"] == 0 and remis["lines"] == 0 and remis["chart"]["id"] == copie.json()["id"]
    assert client.get(f"/finances/operations/{bonne.id}", headers=entetes).status_code == 200


def test_une_longue_description_garde_son_extension(client, ecole, monkeypatch, tmp_path):
    """Rejeu 2024-25 : « Mise à disposition du Théâtre Galli… (Mairie de
    Sanary-sur-Mer Théâtre Galli) » perdait son « .pdf » au raccourcissement
    du nom sur le disque, et Docs héritait d'un fichier sans extension."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    lecteur = LecteurFacture(
        date="2026-10-12", montant_centimes=350458, commercant="Mairie de Sanary-sur-Mer Théâtre Galli",
        description="Mise à disposition du Théâtre Galli pour le spectacle de fin d'année du dimanche 29 juin",
    )
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    note = _etablir(client, tresorier, None, contenu=b"%PDF faux")
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=entetes_session(tresorier)).status_code == 200
    assert _achats_de_la_saison(client, org, tresorier, "2026-2027") == ["2026-10-12 Facture Mairie de Sanary-sur-Mer Théâtre Galli 3504,58.jpg"]


def test_le_dossier_du_tresorier_porte_son_nom_meme_apres_un_achat(client, ecole, monkeypatch):
    """Rejeu 2024-25 : un achat établi par la trésorière créait son dossier
    de personne « 1 sans nom » sur le disque, repris ensuite pour ses propres
    notes de frais dans Docs."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    lecteur = LecteurFacture(date="2026-10-12", montant_centimes=3990, commercant="Amazon", description="Câbles")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    _valider(client, tresorier, _etablir(client, tresorier, "achat"))
    lecteur.lu = {"date": "2026-10-13", "montant_centimes": 3056, "commercant": "Onlineprinters", "emetteur_personne": False, "client": "Julia Dho", "description": "Flyers"}
    frais = _etablir(client, tresorier, None)
    assert frais["nature"] == "frais" and frais["personne"]["nom"] == "Julia Dho"
    _valider(client, tresorier, frais)
    saison = _enfant(client, org, tresorier, None, "Saison 2026-2027")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    notes = _enfant(client, org, tresorier, financier["id"], "Notes de frais")
    noms = [i["name"] for i in _parcourir(client, org, tresorier, notes["id"]).json()["items"]]
    assert noms == [f"{tresorier.id} Julia Dho"]


def test_un_fichier_depose_deux_fois_est_signale_a_la_revue(client, ecole, monkeypatch):
    """Seb, 10 novembre : onze doublons dans le classeur 2024-25. Le même
    contenu déposé deux fois crée bien deux pièces, mais la seconde dit
    « même fichier que la pièce n° N » ; un autre contenu ne dit rien ; une
    pièce refusée ne compte plus."""
    tresorier = ecole["tresorier"]
    lecteur = LecteurFacture(date="2024-10-17", montant_centimes=16567, commercant="SACEM", description="Droits d'auteur")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    premiere = _etablir(client, tresorier, None, contenu=b"%PDF sacem")
    assert premiere["doublon_de"] is None
    doublon = _etablir(client, tresorier, None, contenu=b"%PDF sacem")
    assert doublon["doublon_de"] == premiere["id"]
    autre = _etablir(client, tresorier, None, contenu=b"%PDF spre")
    assert autre["doublon_de"] is None
    entetes = entetes_session(tresorier)
    refus = client.post(f"/notes-frais/notes/{doublon['id']}/refuser", json={"motif": "Doublon"}, headers=entetes)
    assert refus.status_code == 200, refus.text
    troisieme = _etablir(client, tresorier, None, contenu=b"%PDF sacem")
    assert troisieme["doublon_de"] == premiere["id"]


def test_l_avis_de_virement_devient_la_page_virement_de_la_facture(client, db_session, ecole, monkeypatch):
    """Seb, 10 novembre (classeur 2024-25) : l'avis d'opération CIC n'est pas
    une pièce comptable ; il rejoint la facture qu'il paie sous le même nom +
    « - Virement ». Une facture qui a déjà sa preuve n'en reçoit pas une
    seconde : trois avis de 156 € pour deux factures de 156 € (De Luca), le
    troisième ne se colle nulle part."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    Comptes().create(db_session, ecole_id=org, role="professeur", nom="De Luca", prenom="Delphine", email="dl@test.fr")
    lecteur = LecteurFacture(date="2026-11-05", montant_centimes=15600, commercant="Delphine Collerie de Borély épouse De Luca",
                             emetteur_personne=True, client="École de Danse Contretemps", description="Cours classique novembre")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    novembre = _etablir(client, tresorier, None, contenu=b"%PDF nov")
    lecteur.lu = dict(date="2026-11-29", montant_centimes=15600, commercant="Delphine Collerie de Borély épouse De Luca",
                      emetteur_personne=True, client="École de Danse Contretemps", description="Cours classique décembre")
    decembre = _etablir(client, tresorier, None, contenu=b"%PDF dec")
    assert novembre["nature"] == decembre["nature"] == "honoraires"

    lecteur.lu = dict(sorte="virement", date="2026-12-05", montant_centimes=15600, beneficiaire="DE LUCA DELPHINE", motif="FACT1126-DELPHINE")
    premier = _etablir(client, tresorier, None, contenu=b"%PDF avis 1")
    assert premier["id"] == novembre["id"]  # la plus proche de la date de l'avis
    assert [p["preuve"] for p in premier["depenses"][0]["pieces"]] == [False, True]
    lecteur.lu = dict(sorte="virement", date="2027-01-04", montant_centimes=15600, beneficiaire="DE LUCA DELPHINE", motif="FA1226 DELPHINE")
    second = _etablir(client, tresorier, None, contenu=b"%PDF avis 2")
    assert second["id"] == decembre["id"]
    lecteur.lu = dict(sorte="virement", date="2027-07-07", montant_centimes=15600, beneficiaire="DE LUCA DELPHINE", motif="SOLDE FACT MAI JUIN")
    troisieme = _etablir(client, tresorier, None, contenu=b"%PDF avis 3")
    assert troisieme["id"] is None  # les deux factures ont déjà leur preuve

    # Validée : dans Docs, la preuve porte le nom de la facture + « - Virement ».
    _valider(client, tresorier, novembre)
    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    honoraires = _enfant(client, org, tresorier, _enfant(client, org, tresorier, saison["id"], "Financier")["id"], "HONORAIRES")
    dossier_prof = _enfant(client, org, tresorier, honoraires["id"], "DELPHINE DE LUCA")
    dossier_note = next(d for d in _parcourir(client, org, tresorier, dossier_prof["id"]).json()["items"] if d["name"].endswith(f"({novembre['id']})"))
    assert dossier_note["name"] == f"2026-11-05 Honoraires novembre 2026 ({novembre['id']})"  # datée de la facture, pas du jour
    noms = sorted(i["name"] for i in _parcourir(client, org, tresorier, dossier_note["id"]).json()["items"])
    assert noms == ["2026-11-05 Facture Hono Delphine De Luca - Virement.jpg", "2026-11-05 Facture Hono Delphine De Luca.jpg"]


def test_l_avis_sans_facture_reste_sur_la_transaction_puis_rejoint_la_facture(client, db_session, ecole, monkeypatch):
    """Seb, 10 novembre (§7 octies) : un avis de virement sans facture connue
    n'est pas perdu, il reste sur sa transaction bancaire (Docs › Financier ›
    VIREMENTS SANS FACTURE, vignette dans Rapprocher). « Justifier sans
    facture » l'emmène dans ACHATS (il tient lieu de pièce). Quand la facture
    arrive, l'appli la propose sans rattacher seule ; au « oui », l'avis devient
    sa page « - Virement » et la justification s'efface."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    t = entetes_session(tresorier)
    Comptes().create(db_session, ecole_id=org, role="professeur", nom="De Luca", prenom="Delphine", email="dl@test.fr")
    virement = _operation(db_session, org, -15600, "2026-11-05", "VIR SEPA DE LUCA DELPHINE")
    lecteur = LecteurFacture(sorte="virement", date="2026-11-05", montant_centimes=15600, beneficiaire="DE LUCA DELPHINE", motif="FACT1126")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    periode = {"debut": "2026-10-01", "fin": "2026-11-30"}
    route_avis = f"/notes-frais/rapprochement/transactions/{virement.id}/avis"

    avis = _etablir(client, tresorier, None, contenu=b"%PDF avis")
    assert avis["id"] is None and avis["preuve"]["operation"]["id"] == virement.id and avis["preuve"]["gardee"] is True
    etat = client.get("/notes-frais/rapprochement", params=periode, headers=t).json()
    ligne = next(l for l in etat["lignes_sans_piece"] if l["id"] == virement.id)
    nom_avis = "2026-11-05 Virement DE LUCA DELPHINE 156,00.jpg"
    assert ligne["avis"] == {"nom": nom_avis, "type_mime": "image/jpeg"}
    fichier = client.get(route_avis, headers=t)
    assert fichier.status_code == 200 and fichier.content == b"%PDF avis"
    # Un second avis pour la même transaction n'est pas gardé.
    assert _etablir(client, tresorier, None, contenu=b"%PDF avis bis")["preuve"]["gardee"] is False

    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")

    def noms(dossier):
        return sorted(i["name"] for i in _parcourir(client, org, tresorier, dossier["id"]).json()["items"]) if dossier else []

    assert noms(_enfant(client, org, tresorier, financier["id"], "VIREMENTS SANS FACTURE")) == [nom_avis]

    # Justifier sans facture : l'avis tient lieu de pièce, dans ACHATS › 11.2026, « - Sans facture ».
    raison = "Honoraires, facture jamais reçue"
    assert client.post(f"/notes-frais/rapprochement/transactions/{virement.id}/justifier", json={"raison": raison}, headers=t).status_code == 204
    achats = _enfant(client, org, tresorier, financier["id"], "ACHATS")
    assert noms(_enfant(client, org, tresorier, achats["id"], "11.2026")) == ["2026-11-05 Virement DE LUCA DELPHINE 156,00 - Sans facture.jpg"]
    assert noms(_enfant(client, org, tresorier, financier["id"], "VIREMENTS SANS FACTURE")) == []
    etat = client.get("/notes-frais/rapprochement", params=periode, headers=t).json()
    assert etat["justifiees"][0]["avis"]["nom"] == nom_avis
    # Retirer : l'avis revient dans VIREMENTS SANS FACTURE.
    assert client.delete(f"/notes-frais/rapprochement/transactions/{virement.id}/justifier", headers=t).status_code == 204
    assert noms(_enfant(client, org, tresorier, financier["id"], "VIREMENTS SANS FACTURE")) == [nom_avis]
    assert client.post(f"/notes-frais/rapprochement/transactions/{virement.id}/justifier", json={"raison": raison}, headers=t).status_code == 204

    # La facture arrive : même montant, même nom, mais l'appli propose au lieu de rattacher seule.
    lecteur.lu = dict(date="2026-10-29", montant_centimes=15600, commercant="Delphine De Luca", emetteur_personne=True,
                      client="École de Danse Contretemps", description="Cours classique novembre")
    facture = _etablir(client, tresorier, None, contenu=b"%PDF facture")
    assert facture["nature"] == "honoraires" and facture["operation_id"] is None
    assert facture["paiement_propose"]["id"] == virement.id
    assert facture["paiement_propose"]["sans_facture"] == {"raison": raison, "avis": True}

    # « Rattacher à la transaction bancaire » : l'avis devient la page « - Virement », la justification s'efface.
    payee = client.post(f"/notes-frais/notes/{facture['id']}/payee", json={"operation_id": virement.id}, headers=t)
    assert payee.status_code == 200, payee.text
    assert [p["preuve"] for p in payee.json()["depenses"][0]["pieces"]] == [False, True]
    etat = client.get("/notes-frais/rapprochement", params=periode, headers=t).json()
    assert etat["justifiees"] == [] and virement.id not in [l["id"] for l in etat["lignes_sans_piece"]]
    assert client.get(route_avis, headers=t).status_code == 404
    assert noms(_enfant(client, org, tresorier, achats["id"], "11.2026")) == []
    honoraires = _enfant(client, org, tresorier, financier["id"], "HONORAIRES")
    dossier_prof = _enfant(client, org, tresorier, honoraires["id"], "DELPHINE DE LUCA")
    dossier_note = next(d for d in _parcourir(client, org, tresorier, dossier_prof["id"]).json()["items"] if d["name"].endswith(f"({facture['id']})"))
    assert [n for n in noms(dossier_note) if n.endswith(".jpg")] == ["2026-10-29 Facture Hono Delphine De Luca - Virement.jpg", "2026-10-29 Facture Hono Delphine De Luca.jpg"]


def test_un_nom_a_une_lettre_pres_est_propose_jamais_decide(client, db_session, ecole, monkeypatch):
    """Seb, 10 novembre (rejeu 2024-25 : « Guest SOPHIE_REICHARD » sur une
    facture Aqualand, pour Sophie Reichardt) : l'appli propose la personne à
    une lettre près, la trésorière confirme ; sans son oui, rien ne change."""
    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    comptes = Comptes()
    sophie = comptes.create(db_session, ecole_id=org, role="eleve", nom="Reichardt", prenom="Sophie", email="sr@test.fr")
    comptes.create(db_session, ecole_id=org, role="professeur", nom="Thomas", prenom="Marysa", email="mt@test.fr")
    db_session.commit()
    lecteur = LecteurFacture(date="2025-07-10", montant_centimes=2400, commercant="Aqualand", emetteur_personne=False,
                             client="Guest SOPHIE_REICHARD", description="Entrée")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    t = entetes_session(tresorier)

    aqualand = _etablir(client, tresorier, None)
    assert aqualand["nature"] == "achat" and aqualand["fournisseur"] == "Aqualand"
    assert aqualand["personne_proposee"] == {"person_id": sophie.id, "nom": "Sophie Reichardt", "role": "élève"}

    # « Oui, c'est elle » : la pièce devient sa note de frais (elle a payé) ; la proposition s'efface.
    oui = client.post(f"/notes-frais/notes/{aqualand['id']}/personne-proposee", headers=t)
    assert oui.status_code == 200, oui.text
    assert oui.json()["nature"] == "frais" and oui.json()["personne"]["nom"] == "Sophie Reichardt"
    assert oui.json()["personne_proposee"] is None
    assert client.post(f"/notes-frais/notes/{aqualand['id']}/personne-proposee", headers=t).status_code == 400

    # Une prof dont le nom est mal lu : proposée ; « oui » en fait des honoraires.
    lecteur.lu = dict(date="2025-01-31", montant_centimes=15600, commercant="Marysa Thomass", emetteur_personne=True,
                      client="École de Danse Contretemps", description="Cours janvier")
    prof = _etablir(client, tresorier, None)
    assert prof["nature"] == "frais" and prof["personne"] is None and prof["personne_proposee"]["nom"] == "Marysa Thomas"
    oui = client.post(f"/notes-frais/notes/{prof['id']}/personne-proposee", headers=t).json()
    assert oui["nature"] == "honoraires" and oui["personne"]["nom"] == "Marysa Thomas" and oui["titre"] == "Honoraires janvier 2025"

    # Valider sans répondre : la pièce reste un achat et la proposition tombe.
    lecteur.lu = dict(date="2025-07-11", montant_centimes=2400, commercant="Aqualand", emetteur_personne=False,
                      client="Guest SOPHIE_REICHARD", description="Entrée")
    autre = _etablir(client, tresorier, None)
    assert autre["personne_proposee"]["nom"] == "Sophie Reichardt"
    validee = client.post(f"/notes-frais/notes/{autre['id']}/valider", headers=t).json()
    assert validee["nature"] == "achat" and validee["personne_proposee"] is None

    # Deux personnes à une lettre près : l'appli ne propose rien.
    comptes.create(db_session, ecole_id=org, role="eleve", nom="Reichard", prenom="Sophie", email="sr2@test.fr")
    db_session.commit()
    lecteur.lu = dict(date="2025-07-12", montant_centimes=2400, commercant="Aqualand", emetteur_personne=False,
                      client="Guest SOPHIE_REICHARDS", description="Entrée")
    assert _etablir(client, tresorier, None)["personne_proposee"] is None


def test_les_soldes_de_l_an_dernier_se_lisent_dans_la_balance_deposee_dans_docs(client, db_session, ecole, tmp_path):
    """financier.md §8.7 (Seb, 10 novembre) : « Reprendre les soldes de l'an
    dernier » trouve la Balance en PDF dans Docs › saison précédente › Financier
    (n'importe quel sous-dossier) et en propose les soldes ; sans Balance, le
    message dit où la déposer."""
    from saisons.models import Saison
    from test_finances_closing import _balance_pdf

    tresorier = ecole["tresorier"]
    org = ecole["ecole"].id
    t = entetes_session(tresorier)
    saisons = client.get("/finances/seasons", headers=t).json()["seasons"]
    courante = next(s for s in saisons if s["current"])
    debut = date.fromisoformat(courante["startDate"])
    passee = Saison(ecole_id=org, nom="Avant", date_debut=debut.replace(year=debut.year - 1), date_fin=debut - timedelta(days=1))
    db_session.add(passee)
    db_session.commit()
    reponse = client.get(f"/finances/opening-balances/{courante['id']}/previous", headers=t)
    assert reponse.status_code == 400 and "Aucune Balance" in reponse.json()["detail"], reponse.text

    # Le dossier de la saison passée est en lecture seule à l'écran : la trésorière dépose la
    # Balance d'EBP dans Docs › saison en cours › Financier › Bilan, l'appli la trouve aussi là.
    periode = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period" and i["period_current"])
    financier = _enfant(client, org, tresorier, periode["id"], "Financier")
    bilan = client.post(f"/documents/orgs/{org}/folders", json={"space": "private", "parent_id": financier["id"], "name": "Bilan"}, headers=t).json()
    pdf = _balance_pdf(tmp_path / "Balance 01.09.24-31.08.25.pdf", [("401", "Fournisseurs", 855554, 890061, 0, 34507), ("530", "CAISSE", 207929, 101000, 106929, 0)])
    depot = client.post(
        f"/documents/orgs/{org}/files", data={"space": "private", "parent_id": str(bilan["id"])},
        files={"file": ("Balance 01.09.24-31.08.25.pdf", io.BytesIO(pdf.read_bytes()), "application/pdf")}, headers=t,
    )
    assert depot.status_code in (200, 201), depot.text
    lu = client.get(f"/finances/opening-balances/{courante['id']}/previous", headers=t).json()
    assert lu["file"] == "Balance 01.09.24-31.08.25.pdf" and lu["previousSeason"] == "Avant" and lu["readBy"] == "colonnes"
    assert lu["accounts"] == [{"number": "401", "label": "Fournisseurs", "balance": -345.07}, {"number": "530", "label": "CAISSE", "balance": 1069.29}]
    # Un membre n'y a pas droit.
    assert client.get(f"/finances/opening-balances/{courante['id']}/previous", headers=entetes_session(ecole["eleve"])).status_code == 403


def test_rapprocher_montre_ce_qui_attend_d_avant_la_periode(client, db_session, ecole):
    """Seb, 10/11 : la pièce de Brinon (août) payée en août, Virements propose
    la transaction mais Rapprocher (période du 1er septembre) ne la montrait
    pas alors que son badge la comptait. Une pièce qui attend son paiement
    reste à rapprocher quelle que soit sa date : elle s'affiche tant qu'elle
    est d'avant la fin de la période."""
    tresorier = ecole["tresorier"]
    org = tresorier.ecole_id
    entetes = entetes_session(tresorier)
    brinon = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Julien Brinon", date="2026-08-10", montant_centimes="36400")
    assert client.post(f"/notes-frais/notes/{brinon['id']}/deja-payee", headers=entetes).status_code == 200
    ligne = _operation(db_session, org, -36400, "2026-08-12", "VIR INST FACT2026014 CONTRETEMP")
    assert client.get("/notes-frais/tresorerie/compteurs", headers=entetes).json()["rapprocher"] == 1

    etat = client.get("/notes-frais/rapprochement", params={"debut": "2026-09-01"}, headers=entetes).json()
    assert [(p["id"], p["paire"]["operation"]["id"]) for p in etat["paires"]] == [(brinon["id"], ligne.id)]
    # Une pièce d'après la fin de la période n'y est pas.
    etat = client.get("/notes-frais/rapprochement", params={"debut": "2026-07-01", "fin": "2026-07-31"}, headers=entetes).json()
    assert etat["paires"] == [] and etat["sans_paiement"] == []


def test_import_propose_le_compte_de_la_derniere_piece_du_meme_fournisseur(client, db_session, ecole):
    """Seb, 10/11 : la facture MAIF importée trouve sa transaction bancaire,
    mais pas son compte du plan. Sans compte lu sur la pièce, l'appli
    propose celui de la dernière pièce du même fournisseur (ou de la même
    personne) ; la revue le montre avec son numéro et il se change sur place."""
    tresorier = ecole["tresorier"]
    entetes = entetes_session(tresorier)
    assurance, autre = client.get("/notes-frais/categories", headers=entetes).json()[:2]
    _etablir(client, tresorier, "achat", contenu=None, fournisseur="MAIF", date="2025-01-01", montant_centimes="41000", categorie_id=str(assurance["id"]))
    _etablir(client, tresorier, "achat", contenu=None, fournisseur="Castorama", date="2025-03-01", montant_centimes="1000", categorie_id=str(autre["id"]))

    maif = _etablir(client, tresorier, "achat", contenu=None, fournisseur="maif", date="2026-01-01", montant_centimes="41760")
    [depense] = maif["depenses"]
    assert depense["categorie"]["id"] == assurance["id"] and "code" in depense["categorie"]
    inconnu = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Leroy Merlin", date="2026-01-02", montant_centimes="500")
    assert inconnu["depenses"][0]["categorie"] is None
    # Les écritures : au niveau Complet, le compte de tiers (401 pour un achat).
    assert maif.get("tiers") is None or maif["tiers"]["numero"].startswith("401")
    assert client.get("/finances/chart", headers=entetes).status_code == 200  # le plan de base, avec 401
    assert client.put("/finances/chart/level", json={"level": "complet"}, headers=entetes).status_code == 200
    [revue] = [n for n in client.get("/notes-frais/tresorerie?filtre=achat", headers=entetes).json()["notes"] if n["id"] == maif["id"]]
    assert revue["tiers"]["numero"].startswith("401"), revue["tiers"]
    # La revue change le compte sur place.
    change = client.patch(f"/notes-frais/notes/{inconnu['id']}", json={"categorie_id": autre["id"]}, headers=entetes)
    assert change.status_code == 200 and change.json()["depenses"][0]["categorie"]["id"] == autre["id"]


def test_numero_de_piece_saisi_a_la_main(client, db_session, ecole):
    """Seb, 10/11 : un champ facultatif « Numéro de pièce » à la saisie. Vide,
    l'appli numérote à la validation (AC-2025-001) ; rempli, c'est ce numéro
    qui sert, unique dans l'école, et il se corrige sur la fiche."""
    tresorier = ecole["tresorier"]
    entetes = entetes_session(tresorier)
    brinon = _etablir(client, tresorier, "achat", contenu=None, fournisseur="Julien Brinon", date="2026-07-22",
                      montant_centimes="36400", valider="true", numero_piece=" FACT2026014 ")
    assert brinon["numero_piece"] == "FACT2026014"
    auto = _etablir(client, tresorier, "achat", contenu=None, fournisseur="MAIF", date="2026-01-01", montant_centimes="41760", valider="true")
    assert auto["numero_piece"] == "AC-2025-001"
    deja = client.post("/notes-frais/etablir", data={"nature": "achat", "fournisseur": "X", "date": "2026-01-02",
                       "montant_centimes": "100", "numero_piece": "fact2026014"}, headers=entetes)
    assert deja.status_code == 400 and "déjà" in deja.json()["detail"]
    change = client.patch(f"/notes-frais/notes/{auto['id']}", json={"numero_piece": "MAIF-2026"}, headers=entetes)
    assert change.status_code == 200 and change.json()["numero_piece"] == "MAIF-2026"


# --- Emplacement des pièces manuelles (financier.md §8.13) ---


def test_emplacements_par_defaut_et_reserves_aux_tresoriers(client, ecole):
    """Nothing set: today's folders, so nothing changes (Contretemps, Le Beausset)."""
    reponse = client.get("/notes-frais/emplacements", headers=entetes_session(ecole["tresorier"]))
    assert reponse.status_code == 200
    assert [(e["nature"], e["kind"], e["path"], e["by_month"], e["default"]) for e in reponse.json()["places"]] == [
        ("achat", "docs", "ACHATS", True, True),
        ("honoraires", "docs", "HONORAIRES", True, True),
        ("frais", "docs", "Notes de frais", True, True),
        ("vente", "docs", "VENTES", True, True),
    ]
    assert client.get("/notes-frais/emplacements", headers=entetes_session(ecole["eleve"])).status_code == 403
    corps = {"kind": "docs", "path": "FACTURES"}
    assert client.put("/notes-frais/emplacements/achat", json=corps, headers=entetes_session(ecole["eleve"])).status_code == 403


def test_achats_dans_un_autre_dossier_sans_sous_dossier_par_mois(client, ecole, monkeypatch):
    tresorier, org = ecole["tresorier"], ecole["ecole"].id
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2025-02-09", montant_centimes=3990, commercant="Amazon", description="Câbles"),
    )
    reglage = client.put(
        "/notes-frais/emplacements/achat", json={"kind": "docs", "path": "FACTURES", "by_month": False},
        headers=entetes_session(tresorier),
    )
    assert reglage.status_code == 200 and reglage.json()["default"] is False
    note = _valider(client, tresorier, _etablir(client, tresorier, "achat"))
    assert note["rangement"] == "Financier › FACTURES"

    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    factures = _enfant(client, org, tresorier, financier["id"], "FACTURES")
    noms = [i["name"] for i in _parcourir(client, org, tresorier, factures["id"]).json()["items"]]
    assert noms == ["2025-02-09 Facture Amazon 39,90.jpg"]
    # The folders of Financier, to choose a place.
    dossiers = client.get("/notes-frais/emplacements-docs", headers=entetes_session(tresorier)).json()
    assert "FACTURES" in dossiers

    # Back to today's folder: no row left.
    retour = client.put(
        "/notes-frais/emplacements/achat", json={"kind": "docs", "path": "ACHATS", "by_month": True},
        headers=entetes_session(tresorier),
    )
    assert retour.json()["default"] is True


def test_honoraires_sur_le_drive_du_club(client, ecole, monkeypatch):
    """Chosen folder › season (added by the host) › the usual sub-folders;
    the file is then linked to the drive, like Import auto pièces."""
    tresorier = ecole["tresorier"]
    deposes = []

    def deposer(db, org_id, drive_id, racine, sous_dossiers, nom, contenu, mime, le):
        deposes.append((drive_id, racine, sous_dossiers, nom, contenu))
        return "/".join([racine, "2025-2026", *sous_dossiers, nom])

    monkeypatch.setattr(main.notes_frais_client.ports, "deposer", deposer)
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2025-02-09", montant_centimes=3990, commercant="Amazon", description="Câbles"),
    )
    reglage = client.put(
        "/notes-frais/emplacements/achat", json={"kind": "drive", "drive_id": 7, "path": "COMPTA/ACHATS"},
        headers=entetes_session(tresorier),
    )
    assert reglage.status_code == 200, reglage.text
    note = _valider(client, tresorier, _etablir(client, tresorier, "achat"))
    assert deposes == [(7, "COMPTA/ACHATS", ["02.2025"], "2025-02-09 Facture Amazon 39,90.jpg", b"jpeg")]
    assert note["rangement"] == "Drive › COMPTA › ACHATS › 2025-2026 › 02.2025"


def test_drive_injoignable_rangee_dans_docs(client, ecole, monkeypatch):
    tresorier, org = ecole["tresorier"], ecole["ecole"].id

    def deposer(*args):
        raise RuntimeError("Le kDrive ne répond pas.")

    monkeypatch.setattr(main.notes_frais_client.ports, "deposer", deposer)
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2025-02-09", montant_centimes=3990, commercant="Amazon", description="Câbles"),
    )
    client.put(
        "/notes-frais/emplacements/achat", json={"kind": "drive", "drive_id": 7, "path": "COMPTA"},
        headers=entetes_session(tresorier),
    )
    note = _valider(client, tresorier, _etablir(client, tresorier, "achat"))
    assert note["rangement"] == "Financier › ACHATS › 02.2025"
    saison = next(i for i in _parcourir(client, org, tresorier).json()["items"] if i["system_kind"] == "period")
    financier = _enfant(client, org, tresorier, saison["id"], "Financier")
    mois = _enfant(client, org, tresorier, _enfant(client, org, tresorier, financier["id"], "ACHATS")["id"], "02.2025")
    assert [i["name"] for i in _parcourir(client, org, tresorier, mois["id"]).json()["items"]] == ["2025-02-09 Facture Amazon 39,90.jpg"]


# --- Paie (financier.md §8.11, Seb 19/11) ---


def test_bulletin_de_salaire_ventile_le_virement_du_net_et_l_urssaf_solde_431(client, db_session, ecole):
    """Un bulletin : 641 le brut, 645 la part de l'employeur, 431 en moins les
    cotisations ; leur somme est le net. Le compte 431 manque au plan : l'appli
    le dit, la trésorière l'ajoute d'un toucher. Rattaché au virement du net,
    le bulletin ventile la ligne de banque ; le prélèvement de l'URSSAF se
    propose alors sur 431 (plus sur 645), et 431 revient à zéro."""
    import json

    tresorier = ecole["tresorier"]
    t = entetes_session(tresorier)
    org = ecole["ecole"].id
    client.get("/finances/chart", headers=t)
    assert client.get("/notes-frais/paie/comptes", headers=t).json()["manquants"] == [{"numero": "431", "libelle": "URSSAF à payer"}]
    assert client.post("/notes-frais/paie/comptes", headers=entetes_session(ecole["eleve"])).status_code == 403
    assert client.post("/notes-frais/paie/comptes", headers=t).json()["manquants"] == []

    paie = json.dumps({"brut": 180000, "salarie": 41000, "employeur": 52000})
    bulletin = _etablir(client, tresorier, "salaire", contenu=None, fournisseur="Coach Dupont", date="2026-10-31", paie=paie, valider="true")
    assert bulletin["nature"] == "salaire" and bulletin["titre"] == "Salaire Coach Dupont octobre 2026"
    assert [(d["categorie"]["code"], d["montant_centimes"]) for d in bulletin["depenses"]] == [("641", 180000), ("645", 52000), ("431", -93000)]
    assert bulletin["total_centimes"] == 139000

    net = _operation(db_session, org, -139000, "2026-10-31", "VIR SEPA SALAIRE OCTOBRE")
    urssaf = _operation(db_session, org, -93000, "2026-11-15", "PRLV URSSAF")
    bulletin = client.get("/notes-frais/tresorerie?filtre=salaire", headers=t).json()["notes"][0]
    assert bulletin["paiement_propose"]["id"] == net.id
    paye = client.post(f"/notes-frais/notes/{bulletin['id']}/payee", json={"operation_id": net.id}, headers=t)
    assert paye.status_code == 200, paye.text
    assert paye.json()["statut"] == "remboursee"
    fiche = client.get(f"/finances/operations/{net.id}", headers=t).json()
    assert sorted((l["number"], l["amount"]) for l in fiche["lines"]) == [("431", 930.0), ("641", -1800.0), ("645", -520.0)]
    proposition = client.get(f"/finances/operations/{urssaf.id}", headers=t).json()
    assert proposition["proposal"]["number"] == "431", proposition

    detache = client.post(f"/notes-frais/notes/{bulletin['id']}/detacher", headers=t)
    assert detache.status_code == 200
    assert client.get(f"/finances/operations/{net.id}", headers=t).json()["lines"] == []


def test_bulletin_de_salaire_refuse_des_cotisations_plus_grandes_que_le_brut(client, ecole):
    import json

    tresorier = ecole["tresorier"]
    client.get("/finances/chart", headers=entetes_session(tresorier))
    reponse = client.post(
        "/notes-frais/etablir",
        data={"nature": "salaire", "fournisseur": "Coach", "date": "2026-10-31", "paie": json.dumps({"brut": 1000, "salarie": 1000, "employeur": 0})},
        headers=entetes_session(tresorier),
    )
    assert reponse.status_code == 400


def test_bulletin_de_salaire_lu_pre_remplit_brut_et_cotisations(client, ecole, monkeypatch):
    """Une photo de bulletin, paie allumée : l'appli le reconnaît, propose la
    nature Bulletin de salaire et pré-remplit brut, cotisations du salarié
    (brut − net payé) et de l'employeur ; la trésorière relit et valide.
    Paie éteinte (Contretemps) : rien ne change, la pièce reste un achat."""
    t = entetes_session(ecole["tresorier"])
    client.get("/finances/chart", headers=t)
    lu = dict(sorte="salaire", date="2026-10-31", montant_centimes=139000, commercant="ASC La Ciotat",
              emetteur_personne=False, salarie="Paul Dupont", brut_centimes=180000, net_centimes=139000, employeur_centimes=52000)
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(**lu))

    assert _etablir(client, ecole["tresorier"], None)["nature"] == "achat"

    client.put("/notes-frais/paie", json={"active": True}, headers=t)
    bulletin = _etablir(client, ecole["tresorier"], None)
    assert bulletin["nature"] == "salaire" and bulletin["statut"] == "envoyee"
    assert bulletin["fournisseur"] == "Paul Dupont" and bulletin["titre"] == "Salaire Paul Dupont octobre 2026"
    assert [(d["categorie"]["code"], d["montant_centimes"]) for d in bulletin["depenses"]] == [("641", 180000), ("645", 52000), ("431", -93000)]
    assert bulletin["total_centimes"] == 139000

    # La fiche « Bulletin de salaire » lit aussi la photo jointe : les montants reviennent.
    lecture = client.post("/notes-frais/lecture", files={"fichier": ("b.pdf", io.BytesIO(b"%PDF"), "application/pdf")}, headers=t).json()
    assert lecture["paie"] == {"brut": 180000, "salarie": 41000, "employeur": 52000} and lecture["salarie"] == "Paul Dupont"

    # Montants incohérents (net plus grand que le brut) : rien n'est pré-rempli.
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(**{**lu, "net_centimes": 190000}))
    assert _etablir(client, ecole["tresorier"], None)["nature"] != "salaire"


def test_la_paie_est_eteinte_par_defaut_et_s_allume_dans_fonctionnalites(client, ecole):
    """Rien ne change pour une école sans salariés (Contretemps) : la paie est
    éteinte tant que 431 n'est pas au plan ; « oui » l'ajoute, « non » le retire."""
    t = entetes_session(ecole["tresorier"])
    client.get("/finances/chart", headers=t)
    assert client.get("/notes-frais/paie", headers=t).json() == {"active": False}
    assert client.put("/notes-frais/paie", json={"active": True}, headers=t).json() == {"active": True}
    plan = {a["number"]: a for a in client.get("/finances/chart", headers=t).json()["accounts"]}
    assert "URSSAF" in plan["431"]["keywords"] and "URSSAF" not in plan["645"]["keywords"]
    assert client.put("/notes-frais/paie", json={"active": False}, headers=t).json() == {"active": False}
    plan = {a["number"]: a for a in client.get("/finances/chart", headers=t).json()["accounts"]}
    assert not plan["431"]["active"] and "URSSAF" in plan["645"]["keywords"]


def test_un_emplacement_par_saison_repris_par_les_suivantes(client, db_session, ecole, monkeypatch):
    """Seb, 19/11: the place can differ each season; a new season keeps the
    setting of the one before; each receipt follows the season of its date."""
    from saisons.models import Saison

    tresorier, org = ecole["tresorier"], ecole["ecole"].id
    passee = Saison(ecole_id=org, nom="2025-2026", date_debut=date(2025, 9, 1), date_fin=date(2026, 8, 31))
    db_session.add(passee)
    db_session.commit()
    etat = client.get("/notes-frais/emplacements", headers=entetes_session(tresorier)).json()
    courante = etat["season_id"]
    assert courante != passee.id and [s["id"] for s in etat["seasons"]][-1] == passee.id

    # Set on the past season: the current one inherits it.
    client.put(
        "/notes-frais/emplacements/achat", json={"kind": "docs", "path": "FACTURES", "by_month": False, "season_id": passee.id},
        headers=entetes_session(tresorier),
    )
    url = "/notes-frais/emplacements"
    assert client.get(f"{url}?season_id={courante}", headers=entetes_session(tresorier)).json()["places"][0]["path"] == "FACTURES"
    # Back to today's folder for the current season only.
    client.put(
        "/notes-frais/emplacements/achat", json={"kind": "docs", "path": "ACHATS", "by_month": True, "season_id": courante},
        headers=entetes_session(tresorier),
    )
    assert client.get(f"{url}?season_id={courante}", headers=entetes_session(tresorier)).json()["places"][0]["default"] is True
    assert client.get(f"{url}?season_id={passee.id}", headers=entetes_session(tresorier)).json()["places"][0]["path"] == "FACTURES"

    lecteur = LecteurFacture(date="2026-03-10", montant_centimes=2500, commercant="Leroy Merlin", description="Peinture")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", lecteur)
    assert _etablir(client, tresorier, "achat")["rangement"] == "Financier › FACTURES"


def test_numero_de_facture_rattache_et_la_piece_impose_son_compte(client, db_session, ecole, monkeypatch):
    """Seb, 20/11 : le numéro de la facture dans le libellé de la banque vaut
    le nom (rattachée toute seule) ; la pièce rattachée écrit son compte sur
    la transaction ; un compte déjà confirmé différent est signalé dans
    Bilan › Préparer, et la trésorière choisit lequel garder."""
    from saisons.models import Saison

    tresorier, org = ecole["tresorier"], ecole["ecole"].id
    t = entetes_session(tresorier)
    saison = Saison(ecole_id=org, nom="2025-2026", date_debut=date(2025, 9, 1), date_fin=date(2026, 8, 31))
    db_session.add(saison)
    db_session.commit()
    plan = {a["number"]: a for a in client.get("/finances/chart", headers=t).json()["accounts"]}
    categories = {c["code"]: c for c in client.get("/notes-frais/categories", headers=t).json() if c["code"]}
    premier, second = sorted(categories)[:2]
    payee = _operation(db_session, org, -12000, "2026-03-10", "PRLV SEPA F2026-0042 REF 77")
    from finances.models import FinAccount

    db_session.get(FinAccount, payee.account_id).bank_balance = 100000  # un solde connu : le Grand livre se calcule
    db_session.commit()
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(
        date="2026-03-05", montant_centimes=12000, commercant="Quincaillerie Martin", emetteur_personne=False, numero_facture="F2026-0042",
    ))
    note = _etablir(client, tresorier, "achat", categorie_id=str(categories[premier]["id"]))
    assert note["operation_id"] == payee.id  # ni le nom ni « Martin » dans le libellé : le numéro a suffi
    assert client.post(f"/notes-frais/notes/{note['id']}/valider", headers=t).json()["statut"] == "remboursee"
    lignes = client.get(f"/finances/operations/{payee.id}", headers=t).json()["lines"]
    assert [(l["number"], l["amount"]) for l in lignes] == [(premier, -120.0)]

    # Un autre compte confirmé sur la transaction : l'écart est signalé.
    client.put(f"/finances/operations/{payee.id}/accounts", json={"lines": [{"accountId": plan[second]["id"]}]}, headers=t)
    etat = client.get(f"/finances/seasons/{saison.id}/preparation", headers=t).json()
    [ecart] = etat["classify"]["mismatches"]
    assert ecart["piece"]["account"] == premier and ecart["account"]["number"] == second and not etat["classify"]["ok"]
    # « Garder le compte de la transaction » : la pièce le prend, plus d'écart.
    reponse = client.post(f"/notes-frais/notes/{note['id']}/compte", json={"code": second}, headers=t)
    assert reponse.status_code == 200, reponse.text
    assert client.get(f"/finances/seasons/{saison.id}/preparation", headers=t).json()["classify"]["mismatches"] == []


def test_compte_auto_cede_a_la_piece_et_se_valide_dans_preparer(client, db_session, ecole, monkeypatch):
    """Seb, 20/11 : un compte posé automatiquement est à valider dans
    Bilan › Préparer ; une pièce rattachée ensuite impose son compte."""
    from finances.models import FinAccount, FinOperationAccount
    from saisons.models import Saison

    tresorier, org = ecole["tresorier"], ecole["ecole"].id
    t = entetes_session(tresorier)
    saison = Saison(ecole_id=org, nom="2025-2026", date_debut=date(2025, 9, 1), date_fin=date(2026, 8, 31))
    db_session.add(saison)
    db_session.commit()
    plan = {a["number"]: a for a in client.get("/finances/chart", headers=t).json()["accounts"]}
    categories = {c["code"]: c for c in client.get("/notes-frais/categories", headers=t).json() if c["code"]}
    premier, second = sorted(categories)[:2]
    payee = _operation(db_session, org, -12000, "2026-03-10", "PRLV SEPA F2026-0042 REF 77")
    db_session.get(FinAccount, payee.account_id).bank_balance = 100000
    db_session.add(FinOperationAccount(operation_id=payee.id, account_id=plan[second]["id"], amount=-12000, auto=True))
    db_session.commit()
    etat = client.get(f"/finances/seasons/{saison.id}/preparation", headers=t).json()["classify"]
    [groupe] = etat["sure"]
    assert groupe["account"]["number"] == second and groupe["operations"][0]["reason"] == "Posé automatiquement"
    assert etat["withoutAccount"] == 1 and not etat["ok"]

    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(
        date="2026-03-05", montant_centimes=12000, commercant="Quincaillerie Martin", emetteur_personne=False, numero_facture="F2026-0042",
    ))
    note = _etablir(client, tresorier, "achat", categorie_id=str(categories[premier]["id"]))
    assert note["operation_id"] == payee.id
    client.post(f"/notes-frais/notes/{note['id']}/valider", headers=t)
    lignes = client.get(f"/finances/operations/{payee.id}", headers=t).json()["lines"]
    assert [(l["number"], l["amount"]) for l in lignes] == [(premier, -120.0)]
    etat = client.get(f"/finances/seasons/{saison.id}/preparation", headers=t).json()["classify"]
    assert etat["sure"] == [] and etat["mismatches"] == []


def test_rangement_dit_ce_que_le_drive_a_repondu(client, ecole, monkeypatch):
    """Bug Seb 17/12 : « Le drive n'a pas répondu » cachait la vraie réponse du
    kDrive. Le message du drive est montré tel quel."""
    from drives.providers import DriveError
    from notes_frais_contretemps.module import _createur_dossiers

    def refuse(db, org_id, drive_id, action):
        raise DriveError("Le kDrive a répondu 400 forbidden_location.")

    monkeypatch.setattr(main.notes_frais_client.ports, "creer_dossiers", _createur_dossiers(type("Core", (), {"drives": type("D", (), {"call": staticmethod(refuse)})})()))
    corps = {"drive_id": 7, "base": "ASC La Ciotat", "by_month": False}
    reponse = client.post("/notes-frais/rangement", json=corps, headers=entetes_session(ecole["tresorier"]))
    assert reponse.status_code == 400
    assert "Le kDrive a répondu 400 forbidden_location." in reponse.text


def test_rangement_propose_de_creer_le_dossier_de_depart(client, ecole, monkeypatch):
    """Seb, 17/12 : dossier de départ introuvable → 404 avec le message du
    drive ; « Créer » renvoie la demande avec create_base, qui va au drive."""
    appels = []

    def creer(db, org, drive, dossiers, creer_depart=False):
        appels.append(creer_depart)
        if not creer_depart:
            raise LookupError("Le dossier « ASC La Ciotat » n'existe pas sur le kDrive. L'appli peut le créer dans « Mon dossier ».")

    monkeypatch.setattr(main.notes_frais_client.ports, "creer_dossiers", creer)
    corps = {"drive_id": 7, "base": "ASC La Ciotat", "by_month": False}
    tresorier = entetes_session(ecole["tresorier"])
    reponse = client.post("/notes-frais/rangement", json=corps, headers=tresorier)
    assert reponse.status_code == 404 and "Mon dossier" in reponse.text
    assert client.post("/notes-frais/rangement", json={**corps, "create_base": True}, headers=tresorier).status_code == 200
    assert appels == [False, True]


def test_rangement_propose_cree_les_dossiers_sur_le_drive(client, ecole, monkeypatch):
    """Rangement des pièces (financier.md §8.15) : « Créer ces dossiers » crée
    <départ> › <saison> › FINANCIER › … sur le drive ; les achats et les ventes
    de la saison y vont, le dossier de la saison suit la date de la pièce."""
    from notes_frais_contretemps.module import dossier_drive

    tresorier = ecole["tresorier"]
    crees, deposes = [], []
    monkeypatch.setattr(main.notes_frais_client.ports, "creer_dossiers", lambda db, org, drive, dossiers, creer_depart=False: crees.append((drive, dossiers)))

    def deposer(db, org_id, drive_id, racine, sous_dossiers, nom, contenu, mime, le):
        deposes.append((racine, sous_dossiers))
        return "/".join([dossier_drive(racine, "2025-2026", sous_dossiers), nom])

    monkeypatch.setattr(main.notes_frais_client.ports, "deposer", deposer)
    monkeypatch.setattr(
        main.notes_frais_client.ports, "lecteur",
        LecteurFacture(date="2025-02-09", montant_centimes=3990, commercant="Amazon", description="Câbles"),
    )
    corps = {"drive_id": 7, "base": "Private/ASC LA CIOTAT", "by_month": False}
    assert client.post("/notes-frais/rangement", json=corps, headers=entetes_session(ecole["eleve"])).status_code == 403
    reponse = client.post("/notes-frais/rangement", json=corps, headers=entetes_session(tresorier))
    assert reponse.status_code == 200, reponse.text
    racine = reponse.json()["root"]
    assert racine.startswith("Private/ASC LA CIOTAT/") and racine.endswith("/FINANCIER")
    # Un seul A TRAITER, au-dessus des saisons (Seb, 17/12).
    dossiers = ["Private/ASC LA CIOTAT/A TRAITER", *(f"{racine}/{d}" for d in ("RELEVES BANCAIRES", "ACHATS", "ACHATS/FFST", "PAIE", "VENTES", "NOTES DE FRAIS", "BILAN"))]
    assert crees == [(7, dossiers)]
    achat = next(p for p in reponse.json()["places"] if p["nature"] == "achat")
    assert achat == {"nature": "achat", "kind": "drive", "drive_id": 7, "path": "Private/ASC LA CIOTAT/{saison}/FINANCIER/ACHATS", "by_month": False, "default": False}
    # Toutes les natures suivent le rangement (Seb, 17/12).
    assert {p["nature"]: p["path"] for p in reponse.json()["places"]} == {
        n: f"Private/ASC LA CIOTAT/{{saison}}/FINANCIER/{d}"
        for n, d in (("achat", "ACHATS"), ("vente", "VENTES"), ("honoraires", "ACHATS"), ("frais", "NOTES DE FRAIS"))
    }
    # HONORAIRES est une case à cocher (Seb, 17/12) : cochée, le dossier est créé et les honoraires y vont.
    reponse = client.post("/notes-frais/rangement", json={**corps, "with_fees": True}, headers=entetes_session(tresorier))
    assert f"{racine}/HONORAIRES" in crees[-1][1]
    assert next(p for p in reponse.json()["places"] if p["nature"] == "honoraires")["path"].endswith("/FINANCIER/HONORAIRES")
    note = _etablir(client, tresorier, "achat")
    assert deposes == []  # À valider : rien n'est déposé (Seb, 16/12)
    _valider(client, tresorier, note)
    assert deposes == [("Private/ASC LA CIOTAT/{saison}/FINANCIER/ACHATS", [])]
    assert dossier_drive("A/{saison}/FINANCIER/ACHATS", "2025-2026", ["x"]) == "A/2025-2026/FINANCIER/ACHATS/x"
    assert dossier_drive("COMPTA/ACHATS", "2025-2026", ["02.2025"]) == "COMPTA/ACHATS/2025-2026/02.2025"


def test_rangement_propose_drive_muet_ne_regle_rien(client, ecole, monkeypatch):
    def creer(*args):
        raise RuntimeError("drive coupé")

    monkeypatch.setattr(main.notes_frais_client.ports, "creer_dossiers", creer)
    monkeypatch.setattr(main.notes_frais_client.ports, "deposer", lambda *a: "")
    reponse = client.post("/notes-frais/rangement", json={"drive_id": 7, "base": "X"}, headers=entetes_session(ecole["tresorier"]))
    assert reponse.status_code == 400
    places = client.get("/notes-frais/emplacements", headers=entetes_session(ecole["tresorier"])).json()["places"]
    assert all(p["default"] for p in places)


def test_certificat_urssaf_joint_au_bulletin_du_mois(client, ecole, monkeypatch):
    """Seb, 17/12 : le certificat d'enregistrement Urssaf (Chèque emploi
    associatif) accompagne le bulletin sans rien payer. Lu, il est joint au
    bulletin du même mois comme justificatif, sans montant compté ; sans
    bulletin ce mois-là, il n'est pas une pièce."""
    t = entetes_session(ecole["tresorier"])
    client.get("/finances/chart", headers=t)
    client.put("/notes-frais/paie", json={"active": True}, headers=t)
    certificat = dict(sorte="attestation_paie", date="2026-11-30", salarie="Christophe Cucchi", commercant="Urssaf")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(**certificat))
    seul = _etablir(client, ecole["tresorier"], None)
    assert seul["id"] is None and seul["sorte"] == "attestation"

    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(
        sorte="salaire", date="2026-11-30", montant_centimes=57946, commercant="ASC La Ciotat", emetteur_personne=False,
        salarie="Christophe Cucchi", brut_centimes=69566, net_centimes=57946, employeur_centimes=10000))
    bulletin = _etablir(client, ecole["tresorier"], None)
    assert bulletin["nature"] == "salaire"

    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(**certificat))
    joint = _etablir(client, ecole["tresorier"], None)
    assert joint["sorte"] == "attestation" and joint["id"] == bulletin["id"]
    assert joint["total_centimes"] == bulletin["total_centimes"] == 57946
    pieces = [p for d in joint["depenses"] for p in d["pieces"]]
    assert [p["preuve"] for p in pieces] == [False, True]


def test_bulletin_cea_au_nom_du_salarie(client, ecole, monkeypatch):
    """Seb, 17/12 : le bulletin du Chèque emploi associatif (« Urssaf
    service CEA », période d'emploi, net à payer ; données fictives ici) ne
    dit pas « bulletin de paie ». La lecture le classe en salaire, et la
    pièce est au nom du salarié, pas de l'Urssaf."""
    from notes_frais.lecture import CONSIGNE

    assert "Urssaf service CEA" in CONSIGNE and "période d'emploi" in CONSIGNE
    t = entetes_session(ecole["tresorier"])
    client.get("/finances/chart", headers=t)
    client.put("/notes-frais/paie", json={"active": True}, headers=t)
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(
        sorte="salaire", date="2026-11-30", montant_centimes=57946, commercant="Urssaf service CEA", emetteur_personne=False,
        salarie="Jean Exemple", brut_centimes=71004, net_centimes=57946, employeur_centimes=9671))
    bulletin = _etablir(client, ecole["tresorier"], None)
    assert bulletin["nature"] == "salaire" and bulletin["fournisseur"] == "Jean Exemple"
    assert bulletin["total_centimes"] == 57946


def test_un_refus_du_service_de_lecture_donne_sa_raison():
    """Seb, 17/12 : « refus 400 » seul ne permet pas de corriger ; la raison
    donnée par le service s'affiche avec."""
    import anthropic
    import httpx2

    from notes_frais.lecture import LecteurClaude
    from notes_frais.ports import LectureImpossible

    def refuse(requete):
        return httpx2.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": "schema too complex"}})

    client = anthropic.Anthropic(api_key="k", http_client=httpx2.Client(transport=httpx2.MockTransport(refuse)), max_retries=0)
    with pytest.raises(LectureImpossible, match="refus 400 : schema too complex"):
        LecteurClaude(client=client).lire(None, 1, b"%PDF-1.4", "application/pdf", ["Repas"], nom="pizza.pdf")


def test_le_schema_de_lecture_reste_sous_la_limite_des_unions():
    """Seb, 17/12 : toutes les lectures étaient refusées (« Schemas contains
    too many parameters with union types (18 …) (limit: 16 …) »). Le schéma
    envoyé ne doit pas dépasser 16 champs « ou null », sous-objets compris."""
    from notes_frais.lecture import TicketJson

    schema = TicketJson.model_json_schema()
    champs = list(schema["properties"].values())
    for sous in schema.get("$defs", {}).values():
        champs += list(sous["properties"].values())
    unions = [c for c in champs if "anyOf" in c or isinstance(c.get("type"), list)]
    assert len(unions) <= 16


def test_la_paie_suit_le_rangement_des_pieces(client, ecole, monkeypatch):
    """Bug Seb 17/12 : à ASC, le rangement des pièces envoie les achats sur le
    kDrive, mais le bulletin validé est parti dans Docs › SALAIRES › 11.2026.
    Il va dans FINANCIER › PAIE du même rangement, sans sous-dossier par mois,
    même si le rangement a été créé avant (seuls ACHATS et VENTES réglés)."""
    from notes_frais_contretemps.module import dossier_drive

    t = entetes_session(ecole["tresorier"])
    client.get("/finances/chart", headers=t)
    client.put("/notes-frais/paie", json={"active": True}, headers=t)
    deposes = []

    def deposer(db, org_id, drive_id, racine, sous_dossiers, nom, contenu, mime, le):
        deposes.append((drive_id, racine, sous_dossiers))
        return "/".join([dossier_drive(racine, "2026-2027", sous_dossiers), nom])

    monkeypatch.setattr(main.notes_frais_client.ports, "deposer", deposer)
    achats = {"kind": "drive", "drive_id": 7, "path": "ASC/{saison}/FINANCIER/ACHATS", "by_month": False}
    assert client.put("/notes-frais/emplacements/achat", json=achats, headers=t).status_code == 200
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(
        sorte="salaire", date="2026-11-30", montant_centimes=57946, commercant="ASC La Ciotat", emetteur_personne=False,
        salarie="Christophe Cucchi", brut_centimes=69566, net_centimes=57946, employeur_centimes=10000))
    bulletin = _etablir(client, ecole["tresorier"], None)
    assert bulletin["nature"] == "salaire"
    _valider(client, ecole["tresorier"], bulletin)
    assert deposes == [(7, "ASC/{saison}/FINANCIER/PAIE", [])]


def test_la_meme_facture_scannee_deux_fois_est_signalee(client, ecole, monkeypatch):
    """Seb, 17/12 : deux fichiers différents (deux scans) de la même facture.
    Ce qui est lu est pareil : la deuxième pièce le dit dans À valider, sans
    rien bloquer. Un autre montant n'est pas un doublon."""
    t = entetes_session(ecole["tresorier"])
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(
        date="2026-11-12", montant_centimes=25900, commercant="Pizzeria Da Mario", description="Pizzas"))
    premiere = _etablir(client, ecole["tresorier"], "achat", contenu=b"scan 1")
    seconde = _etablir(client, ecole["tresorier"], "achat", contenu=b"scan 2")
    monkeypatch.setattr(main.notes_frais_client.ports, "lecteur", LecteurFacture(
        date="2026-11-12", montant_centimes=2500, commercant="Pizzeria Da Mario", description="Pizza"))
    autre = _etablir(client, ecole["tresorier"], "achat", contenu=b"scan 3")
    notes = {n["id"]: n for n in client.get("/notes-frais/tresorerie?filtre=a_valider", headers=t).json()["notes"]}
    assert notes[seconde["id"]]["doublon_de"] is None
    assert notes[seconde["id"]]["meme_facture"]["id"] == premiere["id"]
    assert notes[premiere["id"]]["meme_facture"]["id"] == seconde["id"]
    assert notes[autre["id"]]["meme_facture"] is None
