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
    db_session.commit()
    return {"ecole": ecole, "owner": owner, "admin": admin, "prof": prof, "voisin": voisin}


def _url(e, chemin=""):
    return f"/ecoles/{e['ecole'].id}/alerts{chemin}"


def test_toujours_la_et_absent_de_fonctionnalites(client, db_session, ecole):
    # Seb, 10/12 : une partie d'Admin, sans case dans Fonctionnalités.
    autre = Ecoles().create(db_session, nom="Contretemps", code_postal="83330")
    admin = Comptes().create(db_session, ecole_id=autre.id, role="admin", nom="A", prenom="B")
    assert client.get(f"/ecoles/{autre.id}/alerts", headers=entetes_session(admin)).status_code == 200
    assert "alerts" not in [m["key"] for m in activation.listing(db_session, autre.id, main.MODULES)]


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
    assert client.get(_url(ecole), headers=entetes_session(ecole[qui])).status_code == 403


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


# --- Étape 2 : envoi des alertes ajoutées (§4) ---


def test_alerte_part_a_son_heure_par_les_canaux_choisis_une_seule_fois(client, db_session, ecole):
    from datetime import datetime
    from alerts import alerts, delivery

    org = ecole["ecole"].id
    ecole["admin"].definir_emails("claire@club.fr")
    db_session.commit()
    r = alerts.add_reminder(db_session, org, "Payer la licence FFST", datetime(2026, 12, 15, 9, 0),
                            ecole["owner"].id, ["app", "push"])
    alerts.set_channels(db_session, org, ecole["admin"].id, f"reminder:{r.id}", ["mail"])
    mails, pushes = [], []
    envoyer = lambda db, o, a, s, t, h: mails.append((o, a, s, t))  # noqa: E731
    pousser = lambda db, c, t, b: pushes.append((c, t, b))  # noqa: E731

    # Pas encore l'heure (8 h 59 à Paris = 7 h 59 UTC).
    assert delivery.send_due(db_session, envoyer, pousser, now=datetime(2026, 12, 15, 7, 59)) == 0
    assert delivery.send_due(db_session, envoyer, pousser, now=datetime(2026, 12, 15, 8, 0)) == 1
    assert mails == [(org, "claire@club.fr", "Payer la licence FFST", "Payer la licence FFST\n15 déc. 9 h\n")]
    assert pushes == [(ecole["owner"].id, "Payer la licence FFST", "15 déc. 9 h")]
    # Une seule fois.
    assert delivery.send_due(db_session, envoyer, pousser, now=datetime(2026, 12, 16, 8, 0)) == 0

    # Le bandeau dans l'appli : pour l'auteur seulement, jusqu'à ce qu'il le ferme.
    h = entetes_session(ecole["owner"])
    bandeaux = client.get(_url(ecole, "/notices"), headers=h).json()
    assert [b["text"] for b in bandeaux] == ["Payer la licence FFST · 15 déc. 9 h"]
    assert client.get(_url(ecole, "/notices"), headers=entetes_session(ecole["admin"])).json() == []
    assert client.post(_url(ecole, f"/notices/{bandeaux[0]['id']}/seen"),
                       headers=entetes_session(ecole["admin"])).status_code == 404
    assert client.post(_url(ecole, f"/notices/{bandeaux[0]['id']}/seen"), headers=h).status_code == 204
    assert client.get(_url(ecole, "/notices"), headers=h).json() == []


def test_un_canal_en_echec_n_empeche_pas_les_autres(db_session, ecole):
    from datetime import datetime
    from alerts import alerts, delivery

    org = ecole["ecole"].id
    r = alerts.add_reminder(db_session, org, "AG", datetime(2026, 12, 15, 18, 30), ecole["owner"].id, ["push", "app"])

    def panne(*_):
        raise RuntimeError("serveur de push injoignable")

    assert delivery.send_due(db_session, lambda *a: None, panne, now=datetime(2026, 12, 16)) == 1
    assert [n.text for n in delivery.notices(db_session, org, ecole["owner"].id)] == ["AG · 15 déc. 18 h 30"]
    assert alerts.get_reminder(db_session, r.id).sent_at is not None


def test_niveau_alerte_ou_info(client, db_session, ecole):
    """Deux niveaux (Seb, 12 décembre) : « Alerte » = bandeau rouge, « Info » =
    jaune ; choisi à l'ajout, Info par défaut (spec/modules/alertes.md §2.1, §4)."""
    from datetime import datetime
    from alerts import delivery

    h = entetes_session(ecole["owner"])
    for titre, urgent in (("Payer l'URSSAF", True), ("Photos du gala", None)):
        corps = {"title": titre, "due_at": "2026-12-15T09:00", "channels": ["app"]}
        if urgent is not None:
            corps["urgent"] = urgent
        assert client.post(_url(ecole, "/reminders"), headers=h, json=corps).status_code == 201
    lignes = {t["label"]: t["urgent"] for t in client.get(_url(ecole), headers=h).json()["topics"]}
    assert lignes["Payer l'URSSAF"] is True and lignes["Photos du gala"] is False

    delivery.send_due(db_session, lambda *a: None, lambda *a: None, now=datetime(2026, 12, 16))
    bandeaux = client.get(_url(ecole, "/notices"), headers=h).json()
    assert [(b["text"].split(" · ")[0], b["urgent"]) for b in bandeaux] == [("Payer l'URSSAF", True), ("Photos du gala", False)]
