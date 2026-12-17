"""Branchement du module `finances` sur Contretemps : organisation = école,
trésorier = rôle `tresorier`, Super User = école choisie (en-tête
X-Ecole-Id, comme pour les notes de frais), saisons = celles de l'école."""

from __future__ import annotations

import threading

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from comptes import Compte, rbac, roles
from db import get_db
from documents_contretemps.adapter import nom_affiche, personne_id
from finances.ports import Member, Season
from inscriptions.models import Inscription
from notes_frais_contretemps.adapter import _ecole_choisie
from saisons.models import Saison
from saisons.portee import toutes_saisons


# Le droit « Accès au Financier » (spec/core.md §5.3), déclaré dans module.py.
FINANCES_ACCESS = roles.DROIT_FINANCIER

def membre_appelant(
    request: Request, db: Session = Depends(get_db), compte: Compte = Depends(rbac.compte_appelant)
) -> Member:
    if compte is None:
        raise HTTPException(status_code=401, detail="Session requise")
    ecole_id = _ecole_choisie(db, request) if roles.is_superuser(compte) else compte.ecole_id
    if ecole_id is None:
        raise HTTPException(status_code=403, detail="Choisissez d'abord une école")
    return Member(
        person_id=personne_id(db, compte),
        org_id=ecole_id,
        name=nom_affiche(compte),
        is_treasurer=roles.has_right(compte, FINANCES_ACCESS),
        is_superuser=roles.is_superuser(compte),
    )


def saisons_de_l_ecole(db: Session, ecole_id: int) -> list[Season]:
    """De la plus ancienne à la plus récente, par dates ; la courante est
    celle de saisons/saisons.py (une saison passée peut être créée après
    coup, par exemple par l'import d'un vieux relevé)."""
    from saisons.saisons import saison_courante_id

    with toutes_saisons(db):
        saisons = list(db.scalars(select(Saison).where(Saison.ecole_id == ecole_id).order_by(Saison.date_debut, Saison.id)))
        courante = saison_courante_id(db, ecole_id)
    # Inscrits par saison : les fiches d'inscription de l'école.
    inscrits = dict(
        db.execute(
            select(Inscription.saison_id, func.count()).where(Inscription.ecole_id == ecole_id).group_by(Inscription.saison_id)
        ).all()
    )
    return [
        Season(
            id=s.id,
            name=s.nom,
            start_date=s.date_debut.isoformat(),
            end_date=s.date_fin.isoformat(),
            current=s.id == courante,
            members=inscrits.get(s.id, 0),
        )
        for s in saisons
    ]


def adresse_ecole(db: Session, ecole_id: int | None) -> str:
    """L'adresse de l'appli de l'école (son sous-domaine), où revenir après
    la banque (connexion bancaire, finances/bank.py) ; l'adresse générale si
    l'école est inconnue."""
    from auth.mails import MailsAcces
    from ecoles.models import Ecole

    ecole = db.get(Ecole, ecole_id) if ecole_id is not None else None
    return MailsAcces().appli(*((ecole.sous_domaine, ecole.nature) if ecole is not None else ()))


# Libellés des natures de dépense (notes_frais/models.py) sur la ligne de Comptes.
_NATURES = {"frais": "Note de frais", "honoraires": "Honoraires", "achat": "Achat", "vente": "Vente", "salaire": "Salaire"}


def pieces_des_operations(db: Session, ecole_id: int) -> dict[int, dict]:
    """La pièce rattachée à chaque opération bancaire (spec financier.md
    §8.4) : les dépenses du module Notes de frais payées par cette opération
    (`nf_notes.bank_operation_id`)."""
    from notes_frais.models import NoteFrais

    notes = list(
        db.scalars(select(NoteFrais).where(NoteFrais.org_id == ecole_id, NoteFrais.bank_operation_id.is_not(None)))
    )
    noms = {}
    with toutes_saisons(db):
        for compte in db.scalars(select(Compte).where(Compte.id.in_({n.person_id for n in notes}))):
            noms[compte.id] = nom_affiche(compte)
    # Plusieurs pièces payées par le même virement : la pièce de l'opération
    # porte leur total (le lettrage compare ce total au montant de la banque).
    totaux: dict[int, int] = {}
    for n in notes:
        totaux[n.bank_operation_id] = totaux.get(n.bank_operation_id, 0) + sum(d.montant_centimes for d in n.depenses)
    return {
        n.bank_operation_id: {
            "id": n.id,
            "title": n.supplier or n.titre,
            "kind": _NATURES.get(n.nature, n.nature),
            "nature": n.nature,
            # Date de la facture (première dépense), sinon de l'envoi : l'achat du jour de la facture (§8.7).
            "date": min((d.date for d in n.depenses), default=n.envoyee_le.date()).isoformat(),
            "person": noms.get(n.person_id, ""),
            # Le compte du plan de la catégorie de ses dépenses, s'il n'y en a
            # qu'un : il fait proposer ce compte sur la ligne de banque.
            "account": _compte_des_depenses(n),
            "amount": totaux[n.bank_operation_id] / 100,
            # Numéro de pièce donné à la validation (colonne Pièce du Grand livre, PieceRef du FEC).
            "number": n.piece_number,
            # « Reste dû » : solde de cette pièce-là, un paiement de plus sur le tiers (§8.7).
            "settles": n.parent_note_id,
            # Le fichier qu'ouvre le trombone sous la transaction (Seb 17/12).
            "fileId": next((p.id for d in n.depenses for p in d.pieces if not p.is_proof), None),
        }
        for n in notes
    }


def operations_justifiees(db: Session, ecole_id: int) -> set[int]:
    """Les transactions bancaires justifiées sans facture dans Rapprocher
    (notes-de-frais.md §7 octies) : « Justifiée » dans Comptes."""
    from notes_frais.models import OperationReceipt

    return set(db.scalars(
        select(OperationReceipt.bank_operation_id).where(
            OperationReceipt.org_id == ecole_id, OperationReceipt.no_receipt_reason.is_not(None),
        )
    ))


def _compte_des_depenses(note) -> str | None:
    codes = {d.categorie.code if d.categorie else None for d in note.depenses}
    return codes.pop() if len(codes) == 1 else None


def pieces_a_payer(db: Session, ecole_id: int) -> list[dict]:
    """Les dépenses validées pas encore payées (fournisseurs à payer de la
    Synthèse, spec §8.6 ; au niveau Complet, dans 401 / 467x au jour de la
    facture, §8.10 étape 4) : titre, montant en euros, date de la pièce,
    nature, numéro du compte de charge de sa première dépense (None sans
    catégorie du plan) et nom porté par la pièce (fournisseur ou titre)."""
    from notes_frais.models import PREPAREE, VALIDEE, VIREE, CategorieFrais, NoteFrais
    from notes_frais.service import NotesDeFrais

    notes = list(db.scalars(
        select(NoteFrais).where(
            NoteFrais.org_id == ecole_id, NoteFrais.don.is_(False), NoteFrais.statut.in_((VALIDEE, PREPAREE, VIREE)),
            NoteFrais.nature != "vente",  # une vente à encaisser n'est pas un fournisseur à payer
        )
    ))
    codes = {c.id: c.code for c in db.scalars(select(CategorieFrais).where(CategorieFrais.org_id == ecole_id))}
    out = []
    for n in notes:
        depenses = sorted(n.depenses, key=lambda d: d.date)
        out.append({
            "title": n.supplier or n.titre, "amount": NotesDeFrais.total(n) / 100,
            "date": (depenses[0].date if depenses else n.envoyee_le.date()).isoformat(), "nature": n.nature,
            "account": codes.get(depenses[0].categorie_id) if depenses else None,
            # Pour retrouver le compte 467x qui porte le nom de la personne (ag_documents._third_party).
            "person": n.supplier or n.titre,
            "number": n.piece_number,
            "settles": n.parent_note_id,
            "id": n.id,
        })
    return out


def repartir_a_zero(notes_frais):
    """Port AgPorts.reset_pieces : les pièces de la période et les
    justifications des transactions données, défaites par le module Notes de
    frais (financier.md §8.7, « Repartir à zéro sur cette saison »)."""
    from datetime import date as _date

    from notes_frais.ports import Membre

    def port(db: Session, member: Member, start: str, end: str, operation_ids: list[int]) -> int:
        membre = Membre(
            person_id=member.person_id, org_id=member.org_id, nom=member.name,
            est_tresorier=member.is_treasurer, est_superuser=member.is_superuser,
        )
        return notes_frais.repartir_a_zero(db, membre, _date.fromisoformat(start), _date.fromisoformat(end), operation_ids)

    return port


def honoraires_payes(db: Session, ecole_id: int, debut: str, fin: str) -> list[dict]:
    """Les notes d'honoraires payées sur la période (date du paiement vu sur
    le compte, sinon date du remboursement) : prof, mois (AAAA-MM), montant
    en euros, pour le relevé DAS-2 (spec §8.6)."""
    from finances.models import FinOperation
    from notes_frais.models import HONORAIRES, REMBOURSEE, NoteFrais
    from notes_frais.service import NotesDeFrais

    notes = list(
        db.scalars(
            select(NoteFrais).where(NoteFrais.org_id == ecole_id, NoteFrais.nature == HONORAIRES, NoteFrais.statut == REMBOURSEE)
        )
    )
    noms = {}
    with toutes_saisons(db):
        for compte in db.scalars(select(Compte).where(Compte.id.in_({n.person_id for n in notes}))):
            noms[compte.id] = nom_affiche(compte)
    resultat = []
    for n in notes:
        operation = db.get(FinOperation, n.bank_operation_id) if n.bank_operation_id else None
        jour = operation.date.isoformat() if operation is not None else (n.remboursee_le.date().isoformat() if n.remboursee_le else None)
        if jour is None or not debut <= jour <= fin:
            continue
        resultat.append({"person": noms.get(n.person_id, f"Personne {n.person_id}"), "month": jour[:7], "amount": NotesDeFrais.total(n) / 100})
    return resultat


def nom_ecole(db: Session, ecole_id: int) -> str:
    from ecoles.models import Ecole

    ecole = db.get(Ecole, ecole_id)
    return ecole.nom if ecole is not None else ""


def prevenir_tresoriers(notifications):
    """Le port `warn` de la connexion bancaire (financier.md §3.5) : une
    notification à chaque personne qui a le droit Financier dans l'école,
    sur sa fiche de la saison courante."""
    from documents_contretemps.adapter import _saison_courante

    def prevenir(db: Session, ecole_id: int, titre: str, corps: str) -> None:
        saison = _saison_courante(db, ecole_id)
        with toutes_saisons(db):
            comptes = list(db.scalars(select(Compte).where(Compte.ecole_id == ecole_id, Compte.saison_id == saison)))
        for compte in comptes:
            if roles.has_right(compte, FINANCES_ACCESS):
                notifications.envoyer_a_compte(db, compte.id, titre, corps)

    return prevenir


def dossier_ag(documents):
    """Le dossier Docs › Privé › Saison en cours › Financier › AG (créé au
    besoin), pour le bouton « Ouvrir dans Docs » des documents de l'AG."""
    from notes_frais.ports import Membre
    from notes_frais_contretemps.adapter import ClasseurContretemps

    classeur = ClasseurContretemps(documents)

    def trouver(db: Session, member: Member) -> int | None:
        membre = Membre(person_id=member.person_id, org_id=member.org_id, nom=member.name, est_tresorier=True)
        racine, qui = classeur._acces(db, membre)
        if racine is None:
            return None
        return classeur._dossier(db, qui, racine.id, ["AG"])

    return trouver


def balance_dans_docs(documents):
    """La Balance en PDF de la saison donnée, cherchée dans Docs › <saison> ›
    Financier et ses sous-dossiers (Bilan, AG…) : le fichier le plus récent
    dont le nom contient « balance » (§8.7, soldes de départ)."""
    from documents.models import KIND_FILE, KIND_FOLDER, DocNode
    from notes_frais.ports import Membre
    from notes_frais_contretemps.adapter import ClasseurContretemps

    classeur = ClasseurContretemps(documents)

    def fichiers(db: Session, racine) -> list:
        candidats, dossiers = [], [racine.id]
        while dossiers:
            enfants = list(db.scalars(select(DocNode).where(DocNode.parent_id.in_(dossiers), DocNode.deleted_at.is_(None))))
            dossiers = [n.id for n in enfants if n.kind == KIND_FOLDER]
            candidats += [n for n in enfants if n.kind == KIND_FILE and "balance" in n.name.lower() and n.name.lower().endswith(".pdf")]
        return candidats

    def trouver(db: Session, member: Member, saison: Season) -> tuple[str, Path] | None:
        # Le dossier d'une saison terminée est en lecture seule à l'écran : la
        # trésorière peut aussi déposer la Balance dans le Financier de la saison en cours.
        candidats = []
        for period_id in (saison.id, None):
            racine = documents.reserved_folder(db, member.org_id, "Financier", period_id)
            candidats = fichiers(db, racine) if racine is not None else []
            if candidats:
                break
        if not candidats:
            return None
        meilleur = max(candidats, key=lambda n: (n.updated_at or n.created_at, n.id))
        qui = classeur._qui(Membre(person_id=member.person_id, org_id=member.org_id, nom=member.name, est_tresorier=True))
        chemin, _, _ = documents.content(db, qui, meilleur.id)
        return meilleur.name, chemin

    return trouver


def bilan_financier_dans_docs(documents):
    """Les fichiers du Bilan financier d'une saison dans Docs : sous Docs ›
    <saison> › Financier, ceux d'un dossier dont le nom contient « bilan »
    (BILAN FINANCIER…), à toute profondeur ; si la saison n'en a pas, ceux du
    Financier de la saison en cours (le dossier d'une saison terminée est en
    lecture seule à l'écran). §8.10, étape 6 : les modèles de l'an dernier."""
    from documents.models import KIND_FILE, KIND_FOLDER, DocNode
    from notes_frais.ports import Membre
    from notes_frais_contretemps.adapter import ClasseurContretemps

    classeur = ClasseurContretemps(documents)

    def fichiers(db: Session, racine) -> list:
        trouves, dossiers = [], [(racine.id, False)]
        while dossiers:
            sous_bilan = {i: b for i, b in dossiers}
            enfants = list(db.scalars(select(DocNode).where(DocNode.parent_id.in_(list(sous_bilan)), DocNode.deleted_at.is_(None))))
            dossiers = [(n.id, sous_bilan[n.parent_id] or "bilan" in n.name.lower()) for n in enfants if n.kind == KIND_FOLDER]
            trouves += [n for n in enfants if n.kind == KIND_FILE and sous_bilan[n.parent_id]]
        return sorted(trouves, key=lambda n: n.name.lower())

    def trouver(db: Session, member: Member, saison: Season) -> list[tuple[int, str, Path]]:
        noeuds = []
        for period_id in (saison.id, None):
            racine = documents.reserved_folder(db, member.org_id, "Financier", period_id)
            noeuds = fichiers(db, racine) if racine is not None else []
            if noeuds:
                break
        qui = classeur._qui(Membre(person_id=member.person_id, org_id=member.org_id, nom=member.name, est_tresorier=True))
        sortie = []
        for n in noeuds:
            try:
                chemin, _, _ = documents.content(db, qui, n.id)
            except (LookupError, PermissionError, OSError):
                chemin = None
            sortie.append((n.id, n.name, chemin))
        return sortie

    return trouver


def deposer_bilan_financier(documents):
    """Dépose les documents d'une saison clôturée dans Docs › <cette saison> ›
    Financier › BILAN FINANCIER (le dossier dont le nom contient « bilan » s'il
    existe déjà), à la demande de la trésorière (§8.10, étape 7, Seb 13/11) :
    l'an prochain, l'étape 6 repart de ces fichiers. Même nom : nouvelle version."""
    import io

    from documents.models import KIND_FILE, KIND_FOLDER, DocNode
    from notes_frais.ports import Membre
    from notes_frais_contretemps.adapter import ClasseurContretemps

    classeur = ClasseurContretemps(documents)

    def deposer(db: Session, member: Member, saison: Season, fichiers: list[tuple[str, bytes]]) -> str:
        racine = documents.reserved_folder(db, member.org_id, "Financier", saison.id)
        if racine is None:
            raise LookupError(f"Pas de dossier Financier pour la saison {saison.name} dans Docs.")
        qui = classeur._qui(Membre(person_id=member.person_id, org_id=member.org_id, nom=member.name, est_tresorier=True))
        dossiers = db.scalars(select(DocNode).where(DocNode.parent_id == racine.id, DocNode.kind == KIND_FOLDER, DocNode.deleted_at.is_(None)).order_by(DocNode.id))
        dossier = next((d for d in dossiers if "bilan" in d.name.lower()), None)
        if dossier is None:
            dossier_id, nom_dossier = documents.create_folder(db, qui, "private", racine.id, BILAN_FINANCIER)["id"], BILAN_FINANCIER
        else:
            dossier_id, nom_dossier = dossier.id, dossier.name
        for nom, contenu in fichiers:
            existant = db.scalars(select(DocNode).where(DocNode.parent_id == dossier_id, DocNode.kind == KIND_FILE, DocNode.name == nom, DocNode.deleted_at.is_(None))).first()
            if existant is not None:
                documents.new_version(db, qui, existant.id, nom, io.BytesIO(contenu))
            else:
                documents.upload(db, qui, "private", dossier_id, nom, io.BytesIO(contenu))
        return f"Docs › {saison.name} › Financier › {nom_dossier}"

    return deposer


BILAN_FINANCIER = "BILAN FINANCIER"


def ranger_dans_docs(documents):
    """Range les documents de l'AG dans Docs › Privé › Saison en cours ›
    Financier › AG, par le classeur des notes de frais (même dossier Financier)."""
    from notes_frais.ports import Membre
    from notes_frais_contretemps.adapter import ClasseurContretemps

    classeur = ClasseurContretemps(documents)

    def ranger(db: Session, member: Member, chemin: list[str], fichiers: list) -> list[int]:
        membre = Membre(person_id=member.person_id, org_id=member.org_id, nom=member.name, est_tresorier=True)
        return classeur.classer(db, membre, chemin, fichiers, remplacer={nom for nom, _ in fichiers})

    return ranger


RELEVES = "RELEVES BANCAIRES"


def _dossier_majuscules(nom: str) -> str:
    """Nom de dossier en majuscules sans accent (règle de Seb, 30/10)."""
    from notes_frais.stockage import nom_dossier

    return nom_dossier(nom)


def _saison_proposee(db: Session, org_id: int, le):
    """(nom, début, fin) proposés pour la saison passée qui contient `le`
    (Seb, 9/11 : à valider dans la revue de l'import) : mêmes jour et mois
    de début que les saisons de l'école (1er septembre à défaut), un an,
    raccourcie si elle chevaucherait la saison suivante."""
    import datetime as dt

    with toutes_saisons(db):
        saisons = list(db.scalars(select(Saison).where(Saison.ecole_id == org_id).order_by(Saison.date_debut)))
    mois, jour = (saisons[0].date_debut.month, saisons[0].date_debut.day) if saisons else (9, 1)
    annee = le.year if (le.month, le.day) >= (mois, jour) else le.year - 1

    def le_(an):
        try:
            return dt.date(an, mois, jour)
        except ValueError:  # 29 février
            return dt.date(an, mois, 28)

    debut, fin = le_(annee), le_(annee + 1) - dt.timedelta(days=1)
    suivante = next((s.date_debut for s in saisons if s.date_debut > le), None)
    if suivante is not None and fin >= suivante:
        fin = suivante - dt.timedelta(days=1)
    return f"{annee}-{annee + 1}", debut, fin


def _saison_du_releve(db: Session, org_id: int, fin: str):
    """(saison, (nom, début, fin), à créer) où va le relevé qui finit le
    `fin` : la saison de sa date de fin ; une saison passée absente est à
    créer (dates proposées, voir _saison_proposee) ; sinon la saison en
    cours."""
    import datetime as dt

    from saisons.saisons import saison_courante_id

    le = dt.date.fromisoformat(fin)
    with toutes_saisons(db):
        saison = db.scalar(select(Saison).where(Saison.ecole_id == org_id, Saison.date_debut <= le, Saison.date_fin >= le))
        courante = db.get(Saison, saison_courante_id(db, org_id))
    if saison is None and courante is not None and le < courante.date_debut:
        return None, _saison_proposee(db, org_id, le), True
    saison = saison or courante
    return saison, (saison.nom, saison.date_debut, saison.date_fin) if saison else None, False


def saison_releve():
    """Pour la revue de l'import : la saison où le PDF sera rangé, et si
    l'import la crée."""

    def saison(db: Session, member: Member, fin: str) -> dict | None:
        _, proposee, a_creer = _saison_du_releve(db, member.org_id, fin)
        if proposee is None:
            return None
        nom, debut, fin_saison = proposee
        return {"season": nom, "created": a_creer, "start": debut.isoformat(), "end": fin_saison.isoformat()}

    return saison


def doc_releve(documents):
    """Pour la grille des relevés : l'id dans Docs du PDF rangé d'un relevé
    (voir ranger_releve), sans rien créer ; None s'il n'y est pas."""
    from notes_frais_contretemps.adapter import ClasseurContretemps

    def trouver(db: Session, member: Member, compte: str, fin: str, nom: str) -> int | None:
        saison, _, _ = _saison_du_releve(db, member.org_id, fin)
        racine = documents.reserved_folder(db, member.org_id, "Financier", saison.id) if saison else None
        noeud = racine
        for nom_dossier in (RELEVES, _dossier_majuscules(compte)):
            noeud = ClasseurContretemps._enfant(db, noeud.id, nom_dossier) if noeud else None
        fichier = ClasseurContretemps._enfant(db, noeud.id, nom, dossier=False) if noeud else None
        return fichier.id if fichier else None

    return trouver


def creer_saison(gestion_saisons):
    """Crée une saison validée dans la revue de l'import, comme « Créer une
    saison » d'Admin › Saisons, sans rien recopier."""
    import datetime as dt

    from saisons.gestion import Duplication, ErreurSaison

    def creer(db: Session, member: Member, nom: str, debut: str, fin: str) -> None:
        try:
            gestion_saisons.creer(
                db, member.org_id, nom, dt.date.fromisoformat(debut), dt.date.fromisoformat(fin), Duplication()
            )
        except ErreurSaison as erreur:
            raise ValueError(f"Saison {nom} : {erreur}") from erreur

    return creer


def ranger_releve(documents, gestion_saisons):
    """Range le PDF d'un relevé importé dans Docs › Privé › Saison du relevé
    (voir _saison_du_releve, créée au besoin) › Financier › RELEVES
    BANCAIRES › <nom du compte>. Une saison terminée et fermée le reçoit
    aussi (Seb, 9/11) : on archive le document de la banque, les comptes de
    la saison ne changent pas."""
    import tempfile
    from pathlib import Path

    from notes_frais.ports import Membre
    from notes_frais_contretemps.adapter import ClasseurContretemps
    from saisons.gestion import Duplication, ErreurSaison

    classeur = ClasseurContretemps(documents)

    def ranger(db: Session, member: Member, compte: str, fin: str, nom: str, contenu: bytes) -> str | None:
        saison, proposee, a_creer = _saison_du_releve(db, member.org_id, fin)
        if a_creer:
            # Sans saison validée dans la revue (ancienne version de
            # l'écran) : les dates proposées.
            nom_saison, debut, fin_saison = proposee
            try:
                saison, _ = gestion_saisons.creer(db, member.org_id, nom_saison, debut, fin_saison, Duplication())
            except ErreurSaison as erreur:
                return f"PDF non rangé dans Docs ({erreur})"
        if saison is None:
            return None
        racine = documents.reserved_folder(db, member.org_id, "Financier", saison.id)
        if racine is None:
            return None
        membre = Membre(person_id=member.person_id, org_id=member.org_id, nom=member.name, est_tresorier=True)
        qui = classeur._qui(membre)
        dossier = classeur._dossier(db, qui, racine.id, [RELEVES, _dossier_majuscules(compte)])
        existant = classeur._enfant(db, dossier, nom, dossier=False)
        with tempfile.TemporaryDirectory() as tmp:
            chemin = Path(tmp) / nom
            chemin.write_bytes(contenu)
            with open(chemin, "rb") as source:
                if existant is not None:
                    documents.new_version(db, qui, existant.id, nom, source)
                else:
                    documents.upload(db, qui, "private", dossier, nom, source)
        return f"rangé dans Docs › {saison.nom} › Financier › {RELEVES} › {_dossier_majuscules(compte)}"

    return ranger



def preparer_dossiers_financier(documents):
    """Crée, vides, les dossiers de la trésorière sous Financier (Seb, 30/10)
    dans la saison en cours et les saisons ouvertes : RELEVES BANCAIRES ›
    un par compte en banque, ACHATS (ses mois viennent avec les pièces),
    HONORAIRES › un par prof (PRENOM NOM), VENTES (ses sous-dossiers, un par
    compte, viennent avec les ventes : Seb, 19/11). Une fois par saison et par processus : ce qui existe
    déjà ne bouge pas."""
    from comptes.roles import PROFESSEUR, a_le_role
    from finances.models import FinAccount
    from notes_frais.ports import Membre
    from notes_frais.stockage import nom_dossier
    from notes_frais_contretemps.adapter import ClasseurContretemps
    from saisons.saisons import saison_courante_id

    classeur = ClasseurContretemps(documents)
    faits: set[tuple[int, int, tuple]] = set()
    # Les demandes envoyées ensemble à l'ouverture du Financier préparaient
    # chacune les dossiers : chacune créait ACHATS, d'où « ACHATS (2) »,
    # « ACHATS (3) » (Seb, 9/11). Une seule à la fois.
    verrou = threading.Lock()

    def preparer(db: Session, member: Member) -> None:
        with verrou:
            _preparer(db, member)

    def _preparer(db: Session, member: Member) -> None:
        with toutes_saisons(db):
            courante = saison_courante_id(db, member.org_id)
            saisons = [
                s for s in db.scalars(select(Saison).where(Saison.ecole_id == member.org_id))
                if s.id == courante or s.ouverte
            ]
        comptes = sorted({_dossier_majuscules(a.name) for a in db.scalars(select(FinAccount).where(FinAccount.org_id == member.org_id))})
        membre = Membre(person_id=member.person_id, org_id=member.org_id, nom=member.name, est_tresorier=True)
        qui = classeur._qui(membre)
        for saison in saisons:
            with toutes_saisons(db):
                profs = sorted({
                    nom_dossier(nom_affiche(c))
                    for c in db.scalars(select(Compte).where(Compte.ecole_id == member.org_id, Compte.saison_id == saison.id))
                    if a_le_role(c, PROFESSEUR)
                })
            cle = (member.org_id, saison.id, (*comptes, "|", *profs))
            if cle in faits:
                continue
            racine = documents.reserved_folder(db, member.org_id, "Financier", saison.id)
            if racine is None:
                continue
            chemins = [[RELEVES], *([RELEVES, c] for c in comptes), ["ACHATS"], ["HONORAIRES"],
                       *(["HONORAIRES", p] for p in profs), ["VENTES"]]
            for chemin in chemins:
                classeur._dossier(db, qui, racine.id, chemin)
            db.commit()
            faits.add(cle)

    return preparer


def argent_helloasso(core):
    """Port du prévisionnel (financier.md §6.4) : l'argent HelloAsso qui
    arrivera sur le compte après la date de départ, seulement si le module
    HelloAsso est allumé dans l'école ; sinon None (le prévisionnel fait
    sans). Lu à l'appel : HelloAsso peut être monté après le Financier."""
    from registry.activation import disabled

    def lire(db: Session, ecole_id: int, saison_id: int, depart: str) -> dict | None:
        lecteur = getattr(core, "helloasso_money", None)
        if lecteur is None or "helloasso" in disabled(db, ecole_id):
            return None
        return lecteur(db, ecole_id, saison_id, depart)

    return lire


# Ce que le modèle peut lire de l'école pour corriger le Rapport financier
# (Seb, 20/11) : des comptes d'ensemble, jamais une fiche ni un contact.
_LECTURES_RAPPORT = ("resume_ecole", "lister_cours", "lister_saisons")


def lectures_du_rapport():
    """(outils, lire) pour `WrittenReports.readings` : les lectures de
    l'assistant (assistant/donnees.py), sur toute l'école, saison au choix."""
    from assistant.donnees import OUTILS_DONNEES, DonneesEcole, Perimetre
    from saisons.portee import dans_saison

    outils = [o for o in OUTILS_DONNEES if o["name"] in _LECTURES_RAPPORT]
    donnees = DonneesEcole()

    def lire(db: Session, member: Member, nom: str, args: dict) -> str:
        if nom not in _LECTURES_RAPPORT:
            return "Lecture inconnue."
        p = Perimetre(member.org_id, True, None, None, False)
        lecture = getattr(donnees, f"_{nom}")
        if not args.get("saison"):
            return lecture(db, p)
        with toutes_saisons(db):
            saisons = list(db.scalars(select(Saison).where(Saison.ecole_id == member.org_id).order_by(Saison.date_debut)))
        saison = next((x for x in saisons if x.nom.strip().casefold() == str(args["saison"]).strip().casefold()), None)
        if saison is None:
            return f"Saison inconnue. Saisons de l'école : {', '.join(x.nom for x in saisons) or 'aucune'}."
        with dans_saison(saison.id):
            return f"Saison {saison.nom}\n" + lecture(db, p)

    return outils, lire


def powerpoint_de_docs(documents):
    """Un PowerPoint rangé dans Docs, lu avec les droits Docs de la personne
    (Lecture), pour servir de modèle à une AG (Seb, 20/11) : (db, compte,
    org_id, id du fichier) -> (nom, contenu). Refus : LookupError."""
    from dataclasses import replace

    from documents.service import DocError
    from documents_contretemps.adapter import membre_appelant

    def lire(db: Session, compte: Compte, org_id: int, node_id: int) -> tuple[str, bytes]:
        try:
            chemin, nom, _ = documents.content(db, replace(membre_appelant(db, compte), org_id=org_id), node_id)
        except DocError as erreur:
            raise LookupError(f"fichier {node_id} : {erreur.message}") from erreur
        if not nom.lower().endswith(".pptx"):
            raise LookupError(f"« {nom} » n'est pas un PowerPoint (.pptx)")
        return nom, chemin.read_bytes()

    return lire
