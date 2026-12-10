"""Module Alertes (spec/modules/alertes.md) : le tableau thèmes ×
administrateurs × canaux, les droits, les alertes ajoutées."""

import pytest
from conftest import entetes_session
from app import main
from comptes import Comptes
from ecoles import Ecoles
from notifications.models import PushSubscription
from registry import activation

pytestmark = pytest.mark.rbac_reel


@pytest.fixture()
def ecole(db_session):
    comptes = Comptes()
    ecole = Ecoles().create(db_session, nom="ASC", code_postal="13600")
    voisine = Ecoles().create(db_session, nom="Voisine", code_postal="83000")
    owner = comptes.create(db_session, ecole_id=ecole.id, role="admin", nom="Richard", prenom="Seb")
    admin = comptes.create(db_session, ecole_id=ecole.id, role="admin", nom="Dubois", prenom="Claire")
    prof = comptes.create(db_session, ecole_id=ecole.id, role="professeur", nom="Blanc", prenom="Ima")
    voisin = comptes.create(db_session, ecole_id=voisine.id, role="admin", nom="V", prenom="U")
    activation.set_enabled(db_session, ecole.id, main.MODULES, "alerts", True)
    db_session.commit()
    return {"ecole": ecole, "owner": owner, "admin": admin, "prof": prof, "voisin": voisin}


def _url(e, chemin=""):
    return f"/ecoles/{e['ecole'].id}/alerts{chemin}"


def test_module_eteint_par_defaut(client, db_session, ecole):
    autre = Ecoles().create(db_session, nom="Contretemps", code_postal="83330")
    admin = Comptes().create(db_session, ecole_id=autre.id, role="admin", nom="A", prenom="B")
    assert client.get(f"/ecoles/{autre.id}/alerts", headers=entetes_session(admin)).status_code == 404


def test_tableau_admins_et_themes_des_modules_allumes(client, db_session, ecole):
    db_session.add(PushSubscription(compte_id=ecole["admin"].id, endpoint="https://p/1", cle_p256dh="k", cle_auth="a"))
    db_session.commit()
    r = client.get(_url(ecole), headers=entetes_session(ecole["owner"]))
    assert r.status_code == 200
    data = r.json()
    assert [(a["first_name"], a["push"]) for a in data["admins"]] == [("Seb", False), ("Claire", True)]
    assert data["topics"] == []  # HelloAsso éteint : pas de thème
    assert data["manages_all"] is True and data["me"] == ecole["owner"].id

    activation.set_enabled(db_session, ecole["ecole"].id, main.MODULES, "helloasso", True)
    db_session.commit()
    labels = [t["label"] for t in client.get(_url(ecole), headers=entetes_session(ecole["owner"])).json()["topics"]]
    assert labels == ["Impayé", "Suivi d’impayé", "Nouvel adhérent", "Versement HelloAsso vers le compte"]


@pytest.mark.parametrize("qui", ["prof", "voisin"])
def test_non_admins_refuses(client, ecole, qui):
    # Voisin : le module est éteint dans son école, la route n'existe pas pour lui.
    assert client.get(_url(ecole), headers=entetes_session(ecole[qui])).status_code in (403, 404)


def test_chacun_regle_sa_colonne_le_principal_toutes(client, ecole):
    sienne = {"topic": "helloasso.unpaid", "account_id": ecole["admin"].id, "channels": ["push", "mail"]}
    r = client.put(_url(ecole, "/choices"), json=sienne, headers=entetes_session(ecole["admin"]))
    assert r.status_code == 200 and r.json()["channels"] == ["mail", "push"]

    autre = {"topic": "helloasso.unpaid", "account_id": ecole["owner"].id, "channels": ["mail"]}
    assert client.put(_url(ecole, "/choices"), json=autre, headers=entetes_session(ecole["admin"])).status_code == 403
    assert client.put(_url(ecole, "/choices"), json={**sienne, "channels": []},
                      headers=entetes_session(ecole["owner"])).status_code == 200

    choix = client.get(_url(ecole), headers=entetes_session(ecole["admin"])).json()
    assert choix["choices"] == {} and choix["manages_all"] is False


def test_canal_inconnu_et_compte_hors_ecole(client, ecole):
    h = entetes_session(ecole["owner"])
    bad = {"topic": "x", "account_id": ecole["owner"].id, "channels": ["sms"]}
    assert client.put(_url(ecole, "/choices"), json=bad, headers=h).status_code == 422
    ailleurs = {"topic": "x", "account_id": ecole["voisin"].id, "channels": ["mail"]}
    assert client.put(_url(ecole, "/choices"), json=ailleurs, headers=h).status_code == 404


def test_alerte_ajoutee_publique_puis_supprimee(client, ecole):
    h = entetes_session(ecole["admin"])
    r = client.post(_url(ecole, "/reminders"), headers=h,
                    json={"title": " Payer la licence FFST ", "due_at": "2026-12-15T09:00", "channels": ["app", "push"]})
    assert r.status_code == 201
    key = r.json()["key"]

    # Vue par le principal, avec les choix de son auteur ; heure de Paris rendue telle quelle.
    data = client.get(_url(ecole), headers=entetes_session(ecole["owner"])).json()
    ligne = next(t for t in data["topics"] if t["key"] == key)
    assert ligne["label"] == "Payer la licence FFST"
    assert ligne["reminder"]["due_at"] == "2026-12-15T09:00"
    assert data["choices"][key] == {str(ecole["admin"].id): ["app", "push"]}

    assert client.delete(_url(ecole, f"/reminders/{r.json()['id']}"), headers=entetes_session(ecole["owner"])).status_code == 204
    data = client.get(_url(ecole), headers=h).json()
    assert key not in [t["key"] for t in data["topics"]] and key not in data["choices"]


def test_alerte_sans_texte_refusee(client, ecole):
    r = client.post(_url(ecole, "/reminders"), headers=entetes_session(ecole["owner"]),
                    json={"title": "  ", "due_at": "2026-12-15T09:00"})
    assert r.status_code == 422


def test_heure_de_paris_stockee_en_utc(db_session, ecole):
    from datetime import datetime
    from alerts import alerts
    r = alerts.add_reminder(db_session, ecole["ecole"].id, "Été", datetime(2027, 7, 1, 9, 0), None, [])
    assert r.due_at == datetime(2027, 7, 1, 7, 0)
