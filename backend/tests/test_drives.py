"""Drives du club (spec/core.md §3) : éteint par défaut, connexion d'un
kDrive comme une boîte mail, plusieurs drives, écoles étanches, parcourir
les dossiers. Aucun appel réseau : le client du drive est remplacé."""

import pytest
from ecoles import Ecoles

from drives.providers import DriveNotFound, DriveRefused, Entry

KDRIVE = {"provider": "kdrive", "address": "club@ik.me", "code": "bon-mot-de-passe", "drive_ref": "812345"}


class FauxDrive:
    def __init__(self, provider, address, secret, drive_ref):
        self.secret = secret

    def check(self):
        if self.secret not in ("bon-mot-de-passe", ""):
            raise DriveRefused("Infomaniak n'a pas accepté l'adresse ou le mot de passe d'application.")

    def list(self, path=""):
        if self.secret == "":
            raise DriveRefused("coupé")
        return [Entry(name="SALAIRES", path="FINANCIER/SALAIRES", is_dir=True)]


@pytest.fixture()
def ecole(db_session):
    return Ecoles().create(db_session, nom="Sambo La Ciotat", code_postal="13600")


@pytest.fixture(autouse=True)
def faux(monkeypatch):
    from app import main

    monkeypatch.setattr(main.core.drives, "factory", FauxDrive)


def test_eteint_par_defaut(db_session, ecole):
    from registry import activation

    assert "drives" in activation.disabled(db_session, ecole.id)


def test_connecter_renommer_deconnecter(client, db_session, ecole):
    from drives import DriveAccount

    url = f"/ecoles/{ecole.id}/drives"
    assert client.get(url).json()["connected"] is False
    refus = client.put(url, json={**KDRIVE, "code": "faux"})
    assert refus.status_code == 422 and "Infomaniak" in refus.json()["detail"]
    sans_numero = client.put(url, json={**KDRIVE, "drive_ref": ""})
    assert sans_numero.status_code == 422

    etat = client.put(url, json=KDRIVE).json()
    assert [(d["name"], d["provider"], d["address"]) for d in etat["drives"]] == [("Club", "kdrive", "club@ik.me")]
    ligne = db_session.query(DriveAccount).one()
    assert "bon-mot-de-passe" not in ligne.secret_encrypted

    # Un second drive, nommé.
    etat = client.put(url, json={**KDRIVE, "name": "Trésorerie"}).json()
    assert [d["name"] for d in etat["drives"]] == ["Club", "Trésorerie"]
    second = etat["drives"][1]["id"]
    etat = client.patch(f"{url}?drive={second}", json={"name": "Compta"}).json()
    assert [d["name"] for d in etat["drives"]] == ["Club", "Compta"]

    assert client.delete(f"{url}?drive={second}").status_code == 204
    assert [d["name"] for d in client.get(url).json()["drives"]] == ["Club"]


def test_parcourir_un_drive(client, ecole):
    url = f"/ecoles/{ecole.id}/drives"
    drive = client.put(url, json=KDRIVE).json()["drives"][0]["id"]
    liste = client.get(f"{url}/{drive}/list", params={"path": "FINANCIER"}).json()
    assert liste[0]["path"] == "FINANCIER/SALAIRES" and liste[0]["is_dir"] is True
    assert client.get(f"{url}/999/list").status_code == 409


def test_ecoles_etanches(client, db_session, ecole):
    url = f"/ecoles/{ecole.id}/drives"
    drive = client.put(url, json=KDRIVE).json()["drives"][0]["id"]
    autre = Ecoles().create(db_session, nom="Le Beausset", code_postal="83330")
    assert client.get(f"/ecoles/{autre.id}/drives").json()["drives"] == []
    assert client.get(f"/ecoles/{autre.id}/drives/{drive}/list").status_code == 409


def test_kdrive_par_l_api_d_infomaniak():
    """Seb, 19 novembre : my kSuite ferme WebDAV ; le kDrive passe par l'API
    d'Infomaniak avec un jeton. Lire, ouvrir, écrire ; jeton refusé."""
    import httpx

    from drives.providers import KDrive

    enfants = {
        1: [{"id": 5, "name": "Private", "type": "dir"}],
        5: [{"id": 7, "name": "FINANCIER", "type": "dir"}],
        7: [{"id": 9, "name": "SALAIRES", "type": "dir"},
            {"id": 11, "name": "Bulletin octobre.pdf", "type": "file", "size": 1234, "last_modified_at": 1762761600}],
    }
    vus = []

    def repondre(requete):
        vus.append((requete.method, requete.url.path, requete.headers.get("Authorization")))
        if requete.headers.get("Authorization") != "Bearer bon-jeton":
            return httpx.Response(401, json={"result": "error", "error": {"code": "not_authorized"}})
        morceaux = requete.url.path.split("/")
        if requete.url.path.endswith("/download"):
            return httpx.Response(200, content=b"%PDF bulletin")
        if requete.url.path.endswith("/upload"):
            assert requete.url.params["directory_id"] == "7" and requete.url.params["file_name"] == "a b.pdf"
            assert requete.content == b"%PDF"
            return httpx.Response(200, json={"result": "success", "data": {"id": 12}})
        if requete.url.path.endswith("/files") and len(morceaux) == 7:
            return httpx.Response(200, json={"result": "success", "data": enfants.get(int(morceaux[5]), []), "has_more": False})
        return httpx.Response(200, json={"result": "success", "data": {"id": 1}})

    client = httpx.Client(transport=httpx.MockTransport(repondre))
    drive = KDrive("club@ik.me", "bon-jeton", "1262779", http=client)
    drive.check()
    entrees = drive.list("Private/FINANCIER")
    assert [(e.name, e.path, e.is_dir, e.size) for e in entrees] == [
        ("SALAIRES", "Private/FINANCIER/SALAIRES", True, 0),
        ("Bulletin octobre.pdf", "Private/FINANCIER/Bulletin octobre.pdf", False, 1234),
    ]
    assert entrees[1].modified.year == 2025
    assert vus[0][1] == "/3/drive/1262779/files/1"
    assert drive.read("Private/FINANCIER/Bulletin octobre.pdf") == b"%PDF bulletin"
    assert drive.write("Private/FINANCIER", "a b.pdf", b"%PDF") == "Private/FINANCIER/a b.pdf"
    with pytest.raises(DriveNotFound):
        drive.list("Private/ABSENT")
    with pytest.raises(DriveRefused):
        KDrive("club@ik.me", "faux", "1262779", http=client).check()


def test_google_drive_racine_sans_shared_with_me():
    """Seb, 19 novembre : dossier partagé, mais « Aucun dossier » ; la racine
    = les dossiers visibles dont le parent ne l'est pas, sans `sharedWithMe`."""
    import time

    import httpx

    from drives.providers import FOLDER, GoogleDrive

    dossiers = [
        {"id": "a", "name": "ASC", "mimeType": FOLDER, "parents": ["mon-drive-du-club"]},
        {"id": "b", "name": "FACTURES", "mimeType": FOLDER, "parents": ["a"]},
    ]

    def repondre(requete):
        q = requete.url.params["q"]
        assert "sharedWithMe" not in q
        if "'a' in parents" in q:
            return httpx.Response(200, json={"files": [dossiers[1]]})
        return httpx.Response(200, json={"files": dossiers})

    drive = GoogleDrive({"client_email": "appli@x.iam.gserviceaccount.com"},
                        http=httpx.Client(transport=httpx.MockTransport(repondre)))
    drive._token = ("jeton", time.time() + 3600)
    drive.check()
    assert [e.name for e in drive.list("")] == ["ASC"]
    assert [e.path for e in drive.list("ASC")] == ["ASC/FACTURES"]
    # Même règle que le kDrive : le dossier de départ sans les majuscules (Seb, 17/12).
    assert [e.name for e in drive.list("asc")] == ["FACTURES"]
    assert drive.folder("Asc/FACTURES") == "Asc/FACTURES"


def test_google_drive_propose_quand_le_serveur_a_la_cle(client, ecole, monkeypatch, tmp_path):
    """Étape 4 (import-auto-pieces.md) : sans clé, pas d'adresse à partager ;
    la clé posée par Seb sur le serveur suffit à proposer Google Drive."""
    from drives import providers

    monkeypatch.delenv("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE", raising=False)
    monkeypatch.setattr(providers, "KEY_FILE", str(tmp_path / "absent.json"))
    url = f"/ecoles/{ecole.id}/drives"
    assert client.get(url).json()["google_address"] is None

    cle = tmp_path / "google_drive.json"
    cle.write_text('{"client_email": "appli@club.iam.gserviceaccount.com", "private_key": "x"}')
    monkeypatch.setattr(providers, "KEY_FILE", str(cle))
    assert client.get(url).json()["google_address"] == "appli@club.iam.gserviceaccount.com"


def test_kdrive_cree_les_dossiers_manquants():
    """Emplacement des pièces manuelles (financier.md §8.13): COMPTA is
    there, 2025-2026 is created under it."""
    import httpx

    from drives.providers import KDrive

    crees = []

    def repondre(requete):
        if requete.method == "POST":
            crees.append((requete.url.path, requete.content))
            return httpx.Response(200, json={"result": "success", "data": {"id": 30, "name": "2025-2026", "type": "dir"}})
        dossier = int(requete.url.path.split("/")[5])
        enfants = {1: [{"id": 20, "name": "COMPTA", "type": "dir"}]}.get(dossier, [])
        return httpx.Response(200, json={"result": "success", "data": enfants, "has_more": False})

    drive = KDrive("club@ik.me", "jeton", "812345", http=httpx.Client(transport=httpx.MockTransport(repondre)))
    assert drive.folder("COMPTA/2025-2026") == "COMPTA/2025-2026"
    assert crees == [("/3/drive/812345/files/20/directory", b'{"name":"2025-2026"}')]


def test_kdrive_trouve_le_dossier_dans_mon_dossier_sans_les_majuscules():
    """Seb, 17/12 : on tape « ASC La Ciotat », le dossier est « Private ›
    ASC LA CIOTAT » ; l'appli le trouve, sans jamais créer à la racine."""
    import httpx

    from drives.providers import KDrive

    crees = []

    def repondre(requete):
        if requete.method == "POST":
            crees.append((requete.url.path, requete.content))
            return httpx.Response(200, json={"result": "success", "data": {"id": 40, "name": "2026-2027", "type": "dir"}})
        dossier = int(requete.url.path.split("/")[5])
        enfants = {
            1: [{"id": 5, "name": "Private", "type": "dir"}, {"id": 3, "name": "Common documents", "type": "dir"}],
            5: [{"id": 20, "name": "ASC LA CIOTAT", "type": "dir"}],
            20: [{"id": 21, "name": "A TRAITER", "type": "dir"}],
        }.get(dossier, [])
        return httpx.Response(200, json={"result": "success", "data": enfants, "has_more": False})

    drive = KDrive("club@ik.me", "jeton", "812345", http=httpx.Client(transport=httpx.MockTransport(repondre)))
    assert drive.folder("ASC La Ciotat/2026-2027") == "ASC La Ciotat/2026-2027"
    assert crees == [("/3/drive/812345/files/20/directory", b'{"name":"2026-2027"}')]
    assert [e.name for e in drive.list("ASC La Ciotat")] == ["A TRAITER"]
    assert drive.folder("Private/ASC LA CIOTAT/A TRAITER") == "Private/ASC LA CIOTAT/A TRAITER"  # l'ancien chemin marche encore
    assert len(crees) == 1


def test_kdrive_propose_de_creer_le_dossier_de_depart_dans_mon_dossier():
    """Seb, 17/12 : « ASC La Ciotat » n'existe pas ; l'appli le dit, et ne le
    crée dans « Mon dossier » (Private) que si on le demande."""
    import httpx
    import pytest

    from drives.providers import DriveTopMissing, KDrive

    crees = []

    def repondre(requete):
        if requete.method == "POST":
            crees.append((requete.url.path, requete.content))
            return httpx.Response(200, json={"result": "success", "data": {"id": 50 + len(crees), "name": "x", "type": "dir"}})
        dossier = int(requete.url.path.split("/")[5])
        enfants = {1: [{"id": 5, "name": "Private", "type": "dir"}]}.get(dossier, [])
        return httpx.Response(200, json={"result": "success", "data": enfants, "has_more": False})

    drive = KDrive("club@ik.me", "jeton", "812345", http=httpx.Client(transport=httpx.MockTransport(repondre)))
    with pytest.raises(DriveTopMissing) as manque:
        drive.folder("ASC La Ciotat/2026-2027")
    assert "Mon dossier" in str(manque.value) and crees == []
    assert drive.folder("ASC La Ciotat/2026-2027", create_top=True) == "ASC La Ciotat/2026-2027"
    assert crees == [("/3/drive/812345/files/5/directory", b'{"name":"ASC La Ciotat"}'),
                     ("/3/drive/812345/files/51/directory", b'{"name":"2026-2027"}')]


def test_renommer_sur_place_kdrive_et_google():
    """Importation automatique de pièces (Seb, 21/11) : le fichier traité est
    renommé dans son dossier ; un nom pris donne « nom (2) »."""
    import json

    import httpx

    from drives.providers import GoogleDrive, KDrive

    renommes = []

    def kdrive(requete):
        if requete.method == "POST":
            renommes.append((requete.url.path, json.loads(requete.content)))
            return httpx.Response(200, json={"result": "success", "data": True})
        dossier = int(requete.url.path.split("/")[5])
        enfants = {1: [{"id": 7, "name": "PAIE", "type": "dir"}],
                   7: [{"id": 11, "name": "scan.pdf", "type": "file"}, {"id": 12, "name": "2026-01-31 Bulletin.pdf", "type": "file"}]}
        return httpx.Response(200, json={"result": "success", "data": enfants.get(dossier, []), "has_more": False})

    drive = KDrive("club@ik.me", "jeton", "812345", http=httpx.Client(transport=httpx.MockTransport(kdrive)))
    assert drive.rename("PAIE/scan.pdf", "2026-01-31 Bulletin.pdf") == "PAIE/2026-01-31 Bulletin (2).pdf"
    assert renommes == [("/2/drive/812345/files/11/rename", {"name": "2026-01-31 Bulletin (2).pdf"})]

    def google(requete):
        if requete.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if requete.method == "PATCH":
            renommes.append((requete.url.path, json.loads(requete.content)))
            return httpx.Response(200, json={"id": "f1"})
        q = requete.url.params.get("q", "")
        if "in parents" in q:
            return httpx.Response(200, json={"files": [{"id": "f1", "name": "scan.pdf", "mimeType": "application/pdf"}]})
        return httpx.Response(200, json={"files": [{"id": "d1", "name": "PAIE", "mimeType": "application/vnd.google-apps.folder"}]})

    cle = {"client_email": "app@x.iam.gserviceaccount.com", "private_key": "", "token_uri": "https://oauth2.googleapis.com/token"}
    g = GoogleDrive(cle, http=httpx.Client(transport=httpx.MockTransport(google)))
    g._token = ("t", 10**12)
    assert g.rename("PAIE/scan.pdf", "2026-01-31 Bulletin.pdf") == "PAIE/2026-01-31 Bulletin.pdf"
    assert renommes[-1] == ("/drive/v3/files/f1", {"name": "2026-01-31 Bulletin.pdf"})


def test_kdrive_montre_mon_dossier_et_pas_private():
    """Seb, 17/12 : « Private » n'est pas clair. À l'écran, le kDrive dit
    « Mon dossier » comme Infomaniak, et un chemin ne montre pas « Private » ;
    le chemin gardé ne change pas. Google Drive : rien ne change."""
    import httpx

    from drives.providers import KDrive, shown_parts

    def repondre(requete):
        return httpx.Response(200, json={"result": "success", "has_more": False, "data": [
            {"id": 5, "name": "Private", "type": "dir"}, {"id": 3, "name": "Common documents", "type": "dir"}]})

    drive = KDrive("club@ik.me", "jeton", "1", http=httpx.Client(transport=httpx.MockTransport(repondre)))
    assert [(e.name, e.path) for e in drive.list("")] == [("Common documents", "Common documents"), ("Mon dossier", "Private")]
    assert shown_parts("kdrive", "Private/ASC La Ciotat/A TRAITER") == ["ASC La Ciotat", "A TRAITER"]
    assert shown_parts("gdrive", "Private/A") == ["Private", "A"]
