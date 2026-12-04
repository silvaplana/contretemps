"""Module Essai, étape 1 (spec/modules/essai.md) : page publique, mail,
Admin > Essais, suppression au bout d'un an. Aucun mail réel : l'envoi est
remplacé."""

import io
from datetime import date, datetime, timedelta, timezone

import pytest
from ecoles import Ecoles
from PIL import Image


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (3000, 1500), "gray").save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture()
def ecole(db_session):
    ecole = Ecoles().create(db_session, nom="Alliance Sambo Combat La Ciotat", code_postal="13600")
    ecole.email_contact = "club@exemple.fr"
    db_session.commit()
    return ecole


@pytest.fixture()
def allume(db_session, ecole):
    from app import main
    from registry import activation

    activation.set_enabled(db_session, ecole.id, main.MODULES, "trials", True)
    return ecole


@pytest.fixture()
def mails(monkeypatch):
    from app import main

    envoyes = []

    def envoyer(destinataire, sujet, corps, pieces_jointes, **options):
        envoyes.append({"to": destinataire, "subject": sujet, "text": corps, "attachments": pieces_jointes, **options})

    monkeypatch.setattr(main.core.email_envoi, "envoyer_confirmation", envoyer)
    main.core.trials_receiver.limiter.calls.clear()
    return envoyes


def _inscrire(client, ecole, terms_id, people, signatures, email="sophie.martin@exemple.fr"):
    data = {"email": email, "terms_id": str(terms_id)}
    files = []
    for i, p in enumerate(people):
        for cle, valeur in p.items():
            if cle != "certificate":
                data[f"{cle}_{i}"] = str(valeur).lower() if isinstance(valeur, bool) else str(valeur)
        if p.get("certificate", True):
            files.append((f"certificate_{i}", (f"certif{i}.jpg", _jpeg(), "image/jpeg")))
    for k, nom in enumerate(signatures):
        data[f"signature_name_{k}"] = nom
        files.append((f"signature_{k}", (f"signature{k}.png", _png(), "image/png")))
    return client.post(f"/trials/public/orgs/{ecole.id}/registrations", data=data, files=files)


SOPHIE = {"first_name": "Sophie", "last_name": "Martin", "minor": False, "waiver": True}
LEA = {"first_name": "Léa", "last_name": "Martin", "minor": True, "age": 12, "parent_is_first": True, "waiver": True}


def test_page_publique_eteinte_puis_allumee(client, db_session, ecole):
    from app import main
    from registry import activation

    # Éteint par défaut : la page n'existe pas tant que l'école ne l'allume pas.
    assert client.get(f"/trials/public/orgs/{ecole.id}/page").status_code == 404
    activation.set_enabled(db_session, ecole.id, main.MODULES, "trials", True)
    page = client.get(f"/trials/public/orgs/{ecole.id}/page").json()
    assert page["club"] == "Alliance Sambo Combat La Ciotat"
    assert page["title"] == "S'inscrire à un cours d'essai gratuit"
    assert page["terms_number"] == 1
    assert page["link"].endswith("/essai")
    assert "certificat médical n'est pas gardé" in page["privacy"]


def test_reglages_nouvelle_version_de_la_decharge(client, ecole):
    lu = client.get(f"/ecoles/{ecole.id}/trials/settings").json()
    lu.update(
        rules=["Un seul cours d'essai par personne.", "  "],
        min_age=9,
        schedule=[{"day": "Lundi", "time": "19h – 21h", "course": "Sambo MMA", "place": "La Bédoule"}],
        contacts=[{"name": "Roland", "phone": "06 86 13 84 54"}],
    )
    meme = client.put(f"/ecoles/{ecole.id}/trials/settings", json=lu).json()
    assert meme["terms_number"] == 1 and meme["rules"] == ["Un seul cours d'essai par personne."]
    lu["waiver"] = "Nouvelle décharge pour [élève]."
    nouveau = client.put(f"/ecoles/{ecole.id}/trials/settings", json=lu).json()
    assert nouveau["terms_number"] == 2 and nouveau["terms_id"] != meme["terms_id"]
    lu["min_age"] = 1
    assert client.put(f"/ecoles/{ecole.id}/trials/settings", json=lu).status_code == 422


def test_inscription_famille_mail_et_certificat_jamais_garde(client, db_session, ecole, allume, mails):
    from trials import TrialSignature, TrialStudent

    terms_id = client.get(f"/trials/public/orgs/{ecole.id}/page").json()["terms_id"]
    reponse = _inscrire(client, ecole, terms_id, [SOPHIE, LEA], ["Sophie Martin"])
    assert reponse.status_code == 201, reponse.text
    personnes = reponse.json()["people"]
    assert [(p["first_name"], p["status"]) for p in personnes] == [("Sophie", "created"), ("Léa", "created")]
    assert personnes[0]["qr"].startswith("data:image/png;base64,")

    (mail,) = mails
    assert mail["to"] == "sophie.martin@exemple.fr" and mail["copie"] == "club@exemple.fr"
    assert mail["repondre_a"] == "club@exemple.fr"
    assert mail["subject"] == "Cours d'essai : Sophie Martin"
    assert [nom for nom, _ in mail["attachments"]] == ["certificat-Sophie-Martin.jpg", "certificat-Lea-Martin.jpg"]
    # Photo réduite à 2000 px.
    assert max(Image.open(io.BytesIO(mail["attachments"][0][1])).size) == 2000
    assert [cid for cid, _ in mail["images"]] == ["qr-0", "qr-1", "signature-0"]
    assert "autorisation parentale pour Léa Martin" in mail["text"]

    lea = db_session.query(TrialStudent).filter_by(first_name="Léa").one()
    assert (lea.age, lea.parent_name, lea.certificate_at is not None) == (12, "Sophie Martin", True)
    assert not hasattr(lea, "medical_certificate_file")
    signature = db_session.query(TrialSignature).one()
    assert (signature.signer_name, signature.children) == ("Sophie Martin", ["Léa Martin"])

    # Déjà inscrite : pas recréée, même QR code.
    jeton = lea.token
    encore = _inscrire(client, ecole, terms_id, [SOPHIE], ["Sophie Martin"])
    assert encore.json()["people"][0]["status"] == "existing"
    assert db_session.query(TrialStudent).count() == 2 and lea.token == jeton


def test_inscription_refusee(client, db_session, ecole, allume, mails, monkeypatch):
    from app import main
    from trials import TrialStudent

    terms_id = client.get(f"/trials/public/orgs/{ecole.id}/page").json()["terms_id"]
    sans_signature = _inscrire(client, ecole, terms_id, [SOPHIE, LEA], [])
    assert sans_signature.status_code == 422 and sans_signature.json()["detail"] == "Merci de faire signer Sophie Martin"
    sans_certificat = _inscrire(client, ecole, terms_id, [{**SOPHIE, "certificate": False}], ["Sophie Martin"])
    assert sans_certificat.json()["detail"] == "Merci de joindre le certificat médical de Sophie Martin"
    trop_jeune = _inscrire(client, ecole, terms_id, [SOPHIE, {**LEA, "age": 2}], ["Sophie Martin"])
    assert "à partir de 6 ans" in trop_jeune.json()["detail"]
    ancienne_page = _inscrire(client, ecole, terms_id + 99, [SOPHIE], ["Sophie Martin"])
    assert "rechargez" in ancienne_page.json()["detail"]

    # Le mail ne part pas : rien n'est gardé.
    def panne(*args, **kwargs):
        raise OSError("Brevo ne répond pas")

    monkeypatch.setattr(main.core.email_envoi, "envoyer_confirmation", panne)
    echec = _inscrire(client, ecole, terms_id, [SOPHIE], ["Sophie Martin"])
    assert echec.status_code == 422 and echec.json()["detail"] == "Envoi impossible, réessayez dans un instant"
    assert db_session.query(TrialStudent).count() == 0


def test_limite_de_demandes(client, ecole, allume, mails):
    from app import main

    main.core.trials_receiver.limiter.limit = 2
    try:
        terms_id = client.get(f"/trials/public/orgs/{ecole.id}/page").json()["terms_id"]
        codes = [_inscrire(client, ecole, terms_id, [SOPHIE], ["Sophie Martin"]).status_code for _ in range(3)]
        assert codes == [201, 201, 429]
    finally:
        main.core.trials_receiver.limiter.limit = 10


def test_admin_liste_cours_fiche_suppression(client, db_session, ecole, allume, mails):
    from comptes import Comptes

    terms_id = client.get(f"/trials/public/orgs/{ecole.id}/page").json()["terms_id"]
    _inscrire(client, ecole, terms_id, [SOPHIE, LEA], ["Sophie Martin"])
    # Léa est devenue élève de l'école : « Pas encore adhérents » la cache.
    Comptes().create(db_session, ecole.id, "eleve", "Martin", "Lea")
    liste = client.get(f"/ecoles/{ecole.id}/trials/students").json()
    assert {s["first_name"]: s["member"] for s in liste} == {"Sophie": False, "Léa": True}
    sophie = next(s for s in liste if s["first_name"] == "Sophie")

    base = f"/ecoles/{ecole.id}/trials/students/{sophie['id']}"
    un = client.post(f"{base}/courses").json()
    assert un["course1_date"] == date.today().isoformat() and un["course1_mode"] == "manual"
    assert client.post(f"{base}/courses").json()["detail"] == "Cours déjà noté aujourd'hui"
    hier = (date.today() - timedelta(days=7)).isoformat()
    corrige = client.patch(base, json={"course1_date": hier, "comment": "Revient jeudi"}).json()
    assert (corrige["course1_date"], corrige["comment"]) == (hier, "Revient jeudi")
    assert client.post(f"{base}/courses").json()["course2_date"] == date.today().isoformat()
    client.patch(base, json={"course2_date": (date.today() - timedelta(days=1)).isoformat()})
    plein = client.post(f"{base}/courses")
    assert plein.status_code == 409 and plein.json()["detail"] == "Les 2 cours d'essai sont déjà faits"

    fiche = client.get(base).json()
    assert fiche["family"] == ["Léa Martin"] and fiche["terms_number"] == 1
    assert fiche["signatures"][0]["png"].startswith("data:image/png;base64,")

    assert client.delete(base).status_code == 204
    assert client.get(base).status_code == 404


def test_suppression_au_bout_d_un_an(client, db_session, ecole, allume, mails):
    from app import main
    from trials import TrialSignature, TrialStudent

    terms_id = client.get(f"/trials/public/orgs/{ecole.id}/page").json()["terms_id"]
    _inscrire(client, ecole, terms_id, [SOPHIE, LEA], ["Sophie Martin"])
    vieux = datetime.now(timezone.utc) - timedelta(days=400)
    for row in db_session.query(TrialStudent):
        row.created_at = vieux
    # Léa a fait un cours il y a 6 mois : gardée.
    db_session.query(TrialStudent).filter_by(first_name="Léa").one().course1_date = date.today() - timedelta(days=180)
    db_session.commit()
    assert main.core.trials_client.purge_expired(db_session) == 1
    assert [r.first_name for r in db_session.query(TrialStudent)] == ["Léa"]
    assert db_session.query(TrialSignature).count() == 1


def test_scan_des_qr_codes(client, db_session, ecole, allume, mails):
    """Étape 2 : le QR code contient `<adresse de l'école>/?essai=<jeton>`."""
    from ecoles import Ecoles
    from trials import TrialStudent

    terms_id = client.get(f"/trials/public/orgs/{ecole.id}/page").json()["terms_id"]
    _inscrire(client, ecole, terms_id, [SOPHIE], ["Sophie Martin"])
    sophie = db_session.query(TrialStudent).one()
    scanner = f"/ecoles/{ecole.id}/trials/checkin"
    code = f"https://asc.exemple.fr/?essai={sophie.token}"

    un = client.post(scanner, json={"code": code}).json()
    assert (un["status"], un["course"]) == ("added", 1)
    assert un["student"]["course1_date"] == date.today().isoformat() and un["student"]["course1_mode"] == "qr"
    # Relu le même jour : rien d'ajouté.
    assert client.post(scanner, json={"code": code}).json()["status"] == "today"
    # Le jeton seul marche aussi.
    sophie.course1_date = date.today() - timedelta(days=7)
    db_session.commit()
    deux = client.post(scanner, json={"code": sophie.token}).json()
    assert (deux["status"], deux["course"], deux["student"]["course2_mode"]) == ("added", 2, "qr")
    sophie.course2_date = date.today() - timedelta(days=1)
    db_session.commit()
    assert client.post(scanner, json={"code": code}).json()["status"] == "full"

    assert client.post(scanner, json={"code": "https://ailleurs.fr/?essai=inconnu"}).json() == {
        "status": "unknown",
        "course": None,
        "student": None,
    }
    # Écoles étanches : le QR code d'une autre école est inconnu.
    voisine = Ecoles().create(db_session, nom="Voisine", code_postal="13000")
    assert client.post(f"/ecoles/{voisine.id}/trials/checkin", json={"code": code}).json()["status"] == "unknown"


@pytest.mark.parametrize(
    ("ligne", "attendu"),
    [
        ("Paul, Durand, 06 45 78 12 90", ("Paul", "Durand", "", "06 45 78 12 90")),
        ("Nathan, Rossi, Nathan.Rossi@gmail.com", ("Nathan", "Rossi", "nathan.rossi@gmail.com", "")),
        ("paul durand 0645781290", ("Paul", "Durand", "", "0645781290")),
        ("Jean Emmanuel Dupont", ("Jean Emmanuel", "Dupont", "", "")),
        ("Dupont Pierre-Henri p.dupont@exemple.fr", ("Pierre-Henri", "Dupont", "p.dupont@exemple.fr", "")),
        ("DURAND Paul +33 6 45 78 12 90", ("Paul", "Durand", "", "+33 6 45 78 12 90")),
        ("Martin Paul", ("Paul", "Martin", "", "")),
        ("Thomas Bernard", ("Thomas", "Bernard", "", "")),
        ("Xyz Abcd", ("Xyz", "Abcd", "", "")),
        ("Léa Martin", ("Léa", "Martin", "", "")),
        # 06 mal tapé (9 chiffres) sans virgule : c'est quand même le téléphone (Seb, 4 décembre).
        ("Seb Ri 066043332", ("Seb", "Ri", "", "066043332")),
        ("Seb Ri 06 60 43 33 2", ("Seb", "Ri", "", "06 60 43 33 2")),
    ],
)
def test_lecture_de_la_ligne(ligne, attendu):
    from trials.session import parse_line

    l = parse_line(ligne)
    assert (l.first_name, l.last_name, l.email, l.phone) == attendu


def test_inscription_a_la_seance(client, db_session, ecole, allume, mails):
    """§4 bis : chaque ligne validée va dans le tableau ; une personne
    retrouvée à peu près reçoit son cours suivant, jusqu'à un 3e toléré."""
    from trials import TrialStudent

    url = f"/ecoles/{ecole.id}/trials/session-signups"
    paul = client.post(url, json={"text": "Paul, Durand, 06 45 78 12 90"}).json()
    assert (paul["created"], paul["previous"]) == (True, 0)
    assert paul["student"]["course1_date"] == date.today().isoformat() and paul["student"]["course1_mode"] == "manual"
    assert (paul["student"]["phone"], paul["student"]["email"]) == ("06 45 78 12 90", "")
    # Validé deux fois le même jour : rien d'ajouté.
    encore = client.post(url, json={"text": "paul durand"}).json()
    assert (encore["created"], encore["previous"], encore["student"]["course2_date"]) == (False, 0, None)

    karim = TrialStudent(
        org_id=ecole.id, first_name="Karim", last_name="Haddad", email="k@exemple.fr", family="f", token="t-karim",
        terms_id=paul["student"]["id"] and db_session.get(TrialStudent, paul["student"]["id"]).terms_id,
        course1_date=date.today() - timedelta(days=14), course1_mode="qr",
        course2_date=date.today() - timedelta(days=7), course2_mode="qr",
    )
    db_session.add(karim)
    db_session.commit()
    # À peu près : ordre inversé, sans accent, une lettre de différence.
    k = client.post(url, json={"text": "Hadad Karim"}).json()
    assert (k["created"], k["previous"], k["student"]["id"]) == (False, 2, karim.id)
    assert k["student"]["course3_date"] == date.today().isoformat()

    # Correction au crayon : l'inscription du jour est défaite puis refaite.
    faux = client.post(url, json={"text": "Julie Garnyer"}).json()
    vrai = client.post(url, json={"text": "Julie, Garnier, julie@exemple.fr", "replaces": faux["student"]["id"]}).json()
    assert vrai["created"] and db_session.query(TrialStudent).filter_by(last_name="Garnyer").count() == 0
    db_session.expire_all()
    redo = client.post(url, json={"text": "Karim Haddad", "replaces": karim.id}).json()
    assert (redo["previous"], redo["student"]["course3_date"]) == (2, date.today().isoformat())
    assert db_session.get(TrialStudent, karim.id) is not None

    # Le tableau : séances les plus récentes d'abord.
    karim.course3_date = date.today() - timedelta(days=1)
    db_session.commit()
    noms = [s["first_name"] for s in client.get(f"/ecoles/{ecole.id}/trials/students").json()]
    assert noms[-1] == "Karim"

    assert client.post(url, json={"text": " , "}).status_code == 422


def test_mail_d_invitation(client, db_session, ecole, allume, monkeypatch):
    """§4 ter : modèle de l'école, mail rempli pour l'élève, phrase de la
    formule et du code, QR code vers le lien pour s'inscrire."""
    from app import main

    envoyes = []
    monkeypatch.setattr(
        main.core.trials_receiver.plugs, "app_mail",
        lambda db, org_id, to, subject, text, html: envoyes.append((to, subject, text, html)),
    )
    base = f"/ecoles/{ecole.id}/trials"
    modele = client.get(f"{base}/invitation").json()
    assert modele["signer"] == "president" and "{formule et code}" in modele["body"]
    lien = "https://club.exemple.fr/pages/tarifs.html"
    modele.update(link=lien, formulas=["Adulte", "Adulte"], codes=["ESSAI26"])
    sauve = client.put(f"{base}/invitation", json=modele).json()
    assert (sauve["formulas"], sauve["codes"], sauve["available_formulas"]) == (["Adulte"], ["ESSAI26"], ["Adulte"])

    paul = client.post(f"{base}/session-signups", json={"text": "Paul, Durand, paul@exemple.fr"}).json()["student"]
    url = f"{base}/students/{paul['id']}/invitation"
    m = client.get(url).json()
    assert m["to"] == "paul@exemple.fr" and m["subject"] == f"Ton inscription à {ecole.nom}"
    assert m["text"].startswith("Bonjour Paul Durand,") and lien in m["text"]
    assert "[QR code]" in m["text"] and "[formule et code]" in m["text"]
    assert client.post(url, json={"subject": m["subject"], "text": m["text"]}).json()["detail"] == "Choisissez la formule"

    from trials.invitation import sentence

    texte = m["text"].replace("[formule et code]", sentence("Adulte", "ESSAI26"))
    assert client.post(url, json={"subject": m["subject"], "text": texte}).json() == {"to": "paul@exemple.fr"}
    (to, subject, text, html), = envoyes
    assert "le code promo « ESSAI26 »" in text and "[QR code]" not in text
    assert f"/api/trials/public/orgs/{ecole.id}/invitation-qr.png" in html and f'<a href="{lien}">' in html
    qr = client.get(f"/trials/public/orgs/{ecole.id}/invitation-qr.png")
    assert qr.status_code == 200 and qr.content.startswith(b"\x89PNG")

    sms = client.get(f"{url}?kind=sms").json()
    assert sms["to"] == "" and "[QR code]" not in sms["text"] and lien in sms["text"]


def test_invitation_sans_rien_coche_prend_les_tarifs(client, ecole, allume):
    """Rien de coché dans le modèle : l'écran d'envoi propose les formules et
    codes promo d'Admin › École › Tarifs de la saison (Seb, 4 décembre 2026)."""
    tarifs = f"/ecoles/{ecole.id}/tarifs"
    solo = client.post(f"{tarifs}/formules", json={"name": "Solo", "price": 29000}).json()
    client.post(f"{tarifs}/formules", json={"name": "Duo", "price": 45000})
    client.post(f"{tarifs}/options", json={"name": "T-shirt", "amount": 1500})
    client.post(f"{tarifs}/options", json={"name": "Rentrée", "amount": -1000, "unit": "pct", "mode": "code",
                                           "code": "RENTREE", "plan_ids": [solo["id"]]})
    base = f"/ecoles/{ecole.id}/trials"
    paul = client.post(f"{base}/session-signups", json={"text": "Paul, Durand, paul@exemple.fr"}).json()["student"]
    m = client.get(f"{base}/students/{paul['id']}/invitation").json()
    assert (m["formulas"], m["codes"]) == (["Solo", "Duo"], ["RENTREE"])

    # Ce qui est coché l'emporte.
    modele = client.get(f"{base}/invitation").json()
    assert modele["available_formulas"] == ["Solo", "Duo"]
    client.put(f"{base}/invitation", json={**modele, "formulas": ["Duo"], "codes": []})
    m = client.get(f"{base}/students/{paul['id']}/invitation").json()
    assert (m["formulas"], m["codes"]) == (["Duo"], ["RENTREE"])


def test_phrase_de_la_formule():
    from trials.invitation import sentence

    assert sentence("Adulte") == "Pour ton inscription, tu devras choisir la formule « Adulte »."
    assert sentence("Adulte", "X") == (
        "Pour ton inscription, tu devras choisir la formule « Adulte » et entrer le code promo « X »."
    )
    assert sentence("", "X") == ""


def test_liste_des_prenoms_dans_le_paquet_installe():
    """La liste des prénoms doit partir dans l'image (pip install .) :
    sans elle, Valider à l'écran Inscription rend une erreur 500 (4 décembre)."""
    import tomllib
    from pathlib import Path

    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert "first_names.tsv" in pyproject["tool"]["setuptools"]["package-data"].get("trials", [])


def test_feuille_d_inscription_du_jour(client, db_session, ecole, allume):
    """La feuille garde les inscrits du jour quand on rouvre l'écran, et
    repart vierge le lendemain (Seb, 4 décembre 2026)."""
    from app import main
    from trials import TrialSessionLine

    url = f"/ecoles/{ecole.id}/trials/session-signups"
    assert client.get(url).json() == []
    paul = client.post(url, json={"text": "Paul, Durand, 06 45 78 12 90"}).json()
    client.post(url, json={"text": "Lea Martin"})
    client.post(url, json={"text": "Léa, Martin, lea@x.fr", "replaces": client.get(url).json()[1]["result"]["student"]["id"]})
    feuille = client.get(url).json()
    assert [f["text"] for f in feuille] == ["Paul, Durand, 06 45 78 12 90", "Léa, Martin, lea@x.fr"]
    assert feuille[0]["result"]["student"]["id"] == paul["student"]["id"]

    for line in db_session.query(TrialSessionLine):
        line.day = date.today() - timedelta(days=1)
    db_session.commit()
    assert client.get(url).json() == []
    main.core.trials_client.purge_expired(db_session)
    assert db_session.query(TrialSessionLine).count() == 0
