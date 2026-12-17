"""Règles du module notes de frais (spec/modules/notes-de-frais.md).

Erreurs : `LookupError` (introuvable, 404), `PermissionError` (pas le
droit, 403), `ValueError` (saisie refusée, 400) ; le message est montrable
tel quel. Les droits sont vérifiés ici, pas dans les routes : la personne
ne touche que ses dépenses et ses notes, les trésoriers voient et traitent
toutes celles de l'organisation (§11).
"""

from __future__ import annotations

import hashlib
import html
import io
import logging
import re
import unicodedata
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (
    ACHAT,
    ENVOYEE,
    FRAIS,
    HONORAIRES,
    NATURES,
    PERSONNE_A_CHOISIR,
    PREPAREE,
    REFUSEE,
    REMBOURSEE,
    SALAIRE,
    VALIDEE,
    VENTE,
    VIREE,
    CategorieFrais,
    Depense,
    External,
    NoteFrais,
    OperationReceipt,
    Payer,
    PieceJustificative,
    Rib,
    StoragePlace,
)
from .ports import LectureImpossible, Membre, OperationBancaire, Personne, Ports, Saison, TicketLu
from . import externals, recapitulatif
from .stockage import StockageEnveloppes, nom_dossier, nom_propre

logger = logging.getLogger(__name__)

TYPES_ACCEPTES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif", "application/pdf"}
PIECES_MAX = 5
MONTANT_MAX_CENTIMES = 10_000_000  # 100 000 €, garde-fou contre une virgule oubliée

FILTRES = ("a_valider", "a_rembourser", "terminees", "a_trancher")
# À payer, pas encore vu sur le compte (financier.md §8.3 bis).
EN_PAIEMENT = (VALIDEE, PREPAREE, VIREE)
# Journal du numéro de pièce (financier.md §8.7) : AC achats, HO honoraires, NF notes de frais.
JOURNAUX = {ACHAT: "AC", HONORAIRES: "HO", FRAIS: "NF", VENTE: "VE", SALAIRE: "SA"}
# Dossiers de Docs › Financier, par nature (financier.md §8.3 bis).
DOSSIERS = {FRAIS: "Notes de frais", HONORAIRES: "HONORAIRES", ACHAT: "ACHATS", VENTE: "VENTES", SALAIRE: "SALAIRES"}
# Les natures sans personne : l'achat a un fournisseur, la vente « de qui ou quoi », le salaire
# le nom du salarié (`supplier`).
SANS_PERSONNE = (ACHAT, VENTE, SALAIRE)
# Les natures à plusieurs lignes (compte, montant) : la vente (financier.md §8.12) et le bulletin
# de salaire (§8.11), qui donnent leurs comptes à la ligne de banque.
A_LIGNES = (VENTE, SALAIRE)
# Les comptes d'un bulletin de salaire (financier.md §8.11) : salaire brut, part de l'employeur,
# cotisations dues à l'URSSAF (salarié + employeur, en moins : payées plus tard par le prélèvement).
COMPTES_PAIE = (("641", "Salaires"), ("645", "Charges sociales"), ("431", "URSSAF à payer"))
# Natures whose place can be set, in screen order (financier.md §8.13).
NATURES_RANGEES = (ACHAT, HONORAIRES, FRAIS, VENTE, SALAIRE)
# Rangement des pièces (financier.md §8.15) : les dossiers du rangement proposé,
# sous <dossier de départ> › <saison> › FINANCIER. « {saison} » dans le chemin
# d'un emplacement sur un drive dit où va le dossier de la saison.
PROPOSED_FOLDERS = ("RELEVES BANCAIRES", "ACHATS", "ACHATS/FFST", "PAIE", "VENTES", "NOTES DE FRAIS", "BILAN")
# HONORAIRES is optional (Seb 17/12): a box to tick; unticked, fees go to ACHATS.
FEES_FOLDER = "HONORAIRES"
# The folder of each nature in the proposed rangement (Seb 17/12: every nature follows it).
PROPOSED_PLACES = {ACHAT: "ACHATS", VENTE: "VENTES", SALAIRE: "PAIE", HONORAIRES: "ACHATS", FRAIS: "NOTES DE FRAIS"}
FINANCIER_FOLDER = "FINANCIER"
SEASON_MARK = "{saison}"
A_TRAITER = "A TRAITER"  # « plus tard » et refusées, le temps de décider (Seb, 6/11)
VIREMENTS_SANS_FACTURE = "VIREMENTS SANS FACTURE"  # l'avis de virement reçu sans facture, gardé sur la transaction (§7 octies)
ECARTS = ("refund", "pay_rest", "write_off")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre")
MOIS_COURTS = ("janv", "fevr", "mars", "avr", "mai", "juin", "juil", "aout", "sept", "oct", "nov", "dec")
_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
               "image/heic": ".heic", "image/heif": ".heif", "application/pdf": ".pdf"}


def _maintenant() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def euros(centimes: int) -> str:
    """12345 -> « 123,45 € » (espace insécable avant les milliers)."""
    entier, reste = divmod(abs(centimes), 100)
    groupe = f"{entier:,}".replace(",", " ")
    return f"{'-' if centimes < 0 else ''}{groupe},{reste:02d} €"


def montant_court(centimes: int) -> str:
    """12345 -> « 123,45 » (nom de fichier, presse-papier)."""
    return f"{centimes // 100},{centimes % 100:02d}"


def _fin_de_mois(jour: date) -> date:
    return (jour.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _paie_lue(lu: TicketLu) -> dict | None:
    """Les montants d'un bulletin de salaire lu, en centimes, s'ils tiennent
    debout : {brut, salarie, employeur}, où `salarie` = brut − net payé
    (cotisations, CSG et impôt prélevé à la source). Sinon None : la
    trésorière saisit à la main."""
    brut, net, employeur = lu.brut_centimes, lu.net_centimes, lu.employeur_centimes or 0
    if lu.sorte != "salaire" or not brut or not net or not 0 < net <= brut <= MONTANT_MAX_CENTIMES or employeur < 0:
        return None
    return {"brut": brut, "salarie": brut - net, "employeur": employeur}


def _date_du_nom(nom: str) -> date | None:
    """La date écrite dans un nom de fichier (« 2026.02.28 Boyer 02.pdf »,
    « facture_28-02-2026.pdf ») ; None sinon ou si elle est dans le futur."""
    if not nom:
        return None
    m = re.search(r"(\d{4})[.\-_/](\d{2})[.\-_/](\d{2})", nom)
    champs = (m.group(1), m.group(2), m.group(3)) if m else None
    if champs is None and (m := re.search(r"(\d{2})[.\-_/](\d{2})[.\-_/](\d{4})", nom)):
        champs = (m.group(3), m.group(2), m.group(1))
    if champs is None:
        return None
    try:
        jour = date(int(champs[0]), int(champs[1]), int(champs[2]))
    except ValueError:
        return None
    return jour if jour <= date.today() else None


def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte or "") if not unicodedata.combining(c)).casefold()


def _a_une_lettre_pres(a: str, b: str) -> bool:
    """Même mot à une lettre près (manquante, en trop ou changée), mais pas le même mot."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    long, court = (a, b) if len(a) > len(b) else (b, a)
    return any(long[:i] + long[i + 1:] == court for i in range(len(long)))


def normaliser_iban(iban: str | None) -> str | None:
    """Sans espaces, en majuscules, clé de contrôle vérifiée (ISO 13616)."""
    texte = "".join((iban or "").split()).upper()
    if not texte:
        return None
    if not (15 <= len(texte) <= 34 and texte[:2].isalpha() and texte[2:4].isdigit() and texte.isalnum()):
        raise ValueError("Cet IBAN n'a pas la bonne forme (ex. FR76 3000 6000 0112 3456 7890 189).")
    if int("".join(str(int(c, 36)) for c in texte[4:] + texte[:4])) % 97 != 1:
        raise ValueError("Cet IBAN est incorrect : un caractère est sans doute mal recopié.")
    return texte


def normaliser_bic(bic: str | None) -> str | None:
    texte = "".join((bic or "").split()).upper()
    if not texte:
        return None
    if not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", texte):
        raise ValueError("Ce BIC n'a pas la bonne forme (8 ou 11 caractères, ex. AGRIFRPP).")
    return texte


@dataclass
class Preuve:
    """Une preuve de virement lue (§7 quinquies) et la pièce qu'elle paie."""

    date: str | None
    montant_centimes: int
    beneficiaire: str | None
    motif: str | None
    iban: str | None
    interne: bool = False
    note: NoteFrais | None = None
    operation: OperationBancaire | None = None  # la ligne du compte, quand aucune pièce ne va avec
    gardee: bool = False  # sans pièce : l'avis est gardé sur la transaction (§7 octies)
    attestation: bool = False  # un justificatif de paie (certificat Urssaf), joint au bulletin du mois


class NotesDeFrais:
    def __init__(self, ports: Ports, stockage: StockageEnveloppes) -> None:
        self.ports = ports
        self.stockage = stockage

    @property
    def annuaire(self) -> externals.WithExternals:
        """Les membres de l'hôte, puis les personnes extérieures (§7 quater)."""
        return externals.WithExternals(self.ports.annuaire)

    # --- Catégories (§4.6) ---

    def categories(self, db: Session, org_id: int, *, toutes: bool = False, ventes: bool = False) -> list[CategorieFrais]:
        """Les catégories des dépenses ; `ventes` : celles des ventes (comptes
        de produits, financier.md §8.12), jamais mêlées aux dépenses."""
        codes = self._codes_ventes(db, org_id)
        return [c for c in self._toutes_categories(db, org_id, toutes=toutes) if (c.code in codes) == ventes]

    def _codes_ventes(self, db: Session, org_id: int) -> set[str]:
        return {code for code, _ in self.ports.plan_ventes(db, org_id)} if self.ports.plan_ventes is not None else set()

    def _toutes_categories(self, db: Session, org_id: int, *, toutes: bool = False) -> list[CategorieFrais]:
        if self.ports.plan is not None:
            self._suivre_le_plan(db, org_id)
        existantes = list(
            db.scalars(select(CategorieFrais).where(CategorieFrais.org_id == org_id).order_by(CategorieFrais.ordre, CategorieFrais.id))
        )
        if not existantes:
            for ordre, libelle in enumerate(self.ports.categories_par_defaut):
                db.add(CategorieFrais(org_id=org_id, libelle=libelle, ordre=ordre))
            db.commit()
            return self._toutes_categories(db, org_id, toutes=toutes)
        return existantes if toutes else [c for c in existantes if c.active]

    def _suivre_le_plan(self, db: Session, org_id: int) -> None:
        """Les catégories = les comptes de charges du plan comptable (Seb,
        30/10) : une par compte, dans l'ordre des numéros ; les autres
        (catégories libres d'avant, comptes retirés) sont désactivées et
        restent sur les anciennes dépenses."""
        plan = sorted(self.ports.plan(db, org_id))
        if plan and self.ports.plan_ventes is not None:
            plan = sorted(plan + list(self.ports.plan_ventes(db, org_id)))
        if not plan:  # pas encore de plan : les catégories libres restent
            return
        existantes = list(db.scalars(select(CategorieFrais).where(CategorieFrais.org_id == org_id)))
        par_code = {c.code: c for c in existantes if c.code}
        voulues = set()
        change = False
        for ordre, (code, libelle) in enumerate(plan):
            libelle = " ".join(libelle.split())[:60]
            voulues.add(code)
            categorie = par_code.get(code)
            if categorie is None:
                db.add(CategorieFrais(org_id=org_id, code=code, libelle=libelle, ordre=ordre))
                change = True
            elif (categorie.libelle, categorie.ordre, categorie.active) != (libelle, ordre, True):
                categorie.libelle, categorie.ordre, categorie.active = libelle, ordre, True
                change = True
        for categorie in existantes:
            if categorie.code not in voulues and categorie.active:
                categorie.active = False
                change = True
        if change:
            db.commit()

    def definir_categories(self, db: Session, membre: Membre, libelles: list[str]) -> list[CategorieFrais]:
        """Trésoriers : la liste voulue, dans l'ordre. Une catégorie qui
        disparaît est seulement désactivée (elle reste sur les anciennes
        dépenses) ; un libellé déjà connu est réactivé."""
        self._exiger_tresorier(membre)
        if self.ports.plan is not None and self.ports.plan(db, membre.org_id):
            raise ValueError("Les catégories sont les comptes de charges du plan comptable : Financier › Comptes › ⋯ › Plan comptable.")
        propres = []
        for libelle in libelles:
            libelle = " ".join(libelle.split())[:60]
            if libelle and libelle.lower() not in {p.lower() for p in propres}:
                propres.append(libelle)
        if not propres:
            raise ValueError("Gardez au moins une catégorie.")
        existantes = {c.libelle.lower(): c for c in self._toutes_categories(db, membre.org_id, toutes=True)}
        for categorie in existantes.values():
            categorie.active = False
        for ordre, libelle in enumerate(propres):
            categorie = existantes.get(libelle.lower())
            if categorie is None:
                db.add(CategorieFrais(org_id=membre.org_id, libelle=libelle, ordre=ordre))
            else:
                categorie.libelle, categorie.ordre, categorie.active = libelle, ordre, True
        db.commit()
        return self.categories(db, membre.org_id)

    # --- Paie (financier.md §8.11) ---

    def comptes_paie_manquants(self, db: Session, org_id: int) -> list[tuple[str, str]]:
        """Les comptes d'un bulletin de salaire absents du plan : l'appli le dit, rien n'est ajouté seul."""
        return list(self.ports.paie_manquants(db, org_id)) if self.ports.paie_manquants is not None else []

    def paie_active(self, db: Session, org_id: int) -> bool:
        """« L'association a des salariés » (financier.md §8.11) : 431 est dans
        le plan. Éteint par défaut : une école sans salariés ne voit rien."""
        return self.ports.paie_manquants is not None and "431" not in dict(self.ports.paie_manquants(db, org_id))

    def regler_paie(self, db: Session, membre: Membre, active: bool) -> bool:
        """Oui : les comptes de la paie entrent au plan (rien d'autre n'est
        touché) ; non : 431 sort du plan (inactif), les bulletins déjà saisis restent."""
        self._exiger_tresorier(membre)
        port = self.ports.ajouter_paie if active else self.ports.retirer_paie
        if port is None:
            raise ValueError("Pas de plan comptable sans le module Financier.")
        port(db, membre.org_id)
        return self.paie_active(db, membre.org_id)

    def ajouter_comptes_paie(self, db: Session, membre: Membre) -> list[tuple[str, str]]:
        """« Ajouter ces comptes » : un toucher de la trésorière."""
        self.regler_paie(db, membre, True)
        return self.comptes_paie_manquants(db, membre.org_id)

    def lignes_paie(self, db: Session, org_id: int, brut: int, salarie: int, employeur: int) -> list[tuple[int | None, int]]:
        """Les lignes d'un bulletin (financier.md §8.11), en centimes : 641
        le brut, 645 la part de l'employeur, 431 en moins les cotisations des
        deux (dues à l'URSSAF, payées par le prélèvement) ; leur somme est le
        net payé au salarié. Un compte absent du plan : ligne sans compte."""
        if brut <= 0 or salarie < 0 or employeur < 0:
            raise ValueError("Indiquez le salaire brut et les cotisations (zéro s'il n'y en a pas).")
        if salarie >= brut:
            raise ValueError("Les cotisations du salarié dépassent le salaire brut : vérifiez les montants.")
        par_code: dict[str, CategorieFrais] = {}
        for categorie in self._toutes_categories(db, org_id, toutes=True):
            if categorie.code and (categorie.code not in par_code or categorie.active):
                par_code[categorie.code] = categorie
        if "431" not in par_code:
            # 431 est un compte de tiers, pas une charge : une catégorie à part, jamais proposée ailleurs.
            par_code["431"] = CategorieFrais(org_id=org_id, code="431", libelle=dict(COMPTES_PAIE)["431"], ordre=999, active=False)
            db.add(par_code["431"])
            db.flush()
        identifiant = lambda code: par_code[code].id if code in par_code else None  # noqa: E731
        lignes = [(identifiant("641"), brut)]
        if employeur:
            lignes.append((identifiant("645"), employeur))
        if salarie + employeur:
            lignes.append((identifiant("431"), -(salarie + employeur)))
        return lignes

    def _categorie(self, db: Session, org_id: int, categorie_id: int | None) -> int | None:
        if categorie_id is None:
            return None
        categorie = db.get(CategorieFrais, categorie_id)
        if categorie is None or categorie.org_id != org_id:
            raise ValueError("Catégorie inconnue.")
        return categorie.id

    def _categorie_habituelle(self, db: Session, note: NoteFrais) -> int | None:
        """Le compte de la dernière pièce du même fournisseur (achat) ou de la
        même personne : un choix déjà fait passe avant la lecture (Seb, 10/11)."""
        meme = (
            func.lower(NoteFrais.supplier) == note.supplier.lower() if note.nature in SANS_PERSONNE and note.supplier
            else NoteFrais.person_id == note.person_id if note.nature not in SANS_PERSONNE and note.person_id != PERSONNE_A_CHOISIR
            else None
        )
        if meme is None:
            return None
        return db.scalar(
            select(Depense.categorie_id).join(NoteFrais, Depense.note_id == NoteFrais.id).where(
                NoteFrais.org_id == note.org_id, NoteFrais.nature == note.nature, NoteFrais.statut != REFUSEE,
                Depense.categorie_id.is_not(None), meme,
            ).order_by(Depense.date.desc(), Depense.id.desc()).limit(1)
        )

    # --- RIB (§4.5) ---

    def rib(self, db: Session, org_id: int, person_id: int) -> Rib | None:
        return db.scalar(select(Rib).where(Rib.org_id == org_id, Rib.person_id == person_id))

    def definir_rib(self, db: Session, membre: Membre, *, titulaire: str | None, iban: str | None, bic: str | None) -> Rib | None:
        """IBAN vide : le RIB est retiré."""
        iban = normaliser_iban(iban)
        actuel = self.rib(db, membre.org_id, membre.person_id)
        if iban is None:
            if actuel is not None:
                db.delete(actuel)
                db.commit()
            return None
        if actuel is None:
            actuel = Rib(org_id=membre.org_id, person_id=membre.person_id, iban=iban)
            db.add(actuel)
        actuel.iban = iban
        actuel.bic = normaliser_bic(bic)
        actuel.titulaire = " ".join((titulaire or "").split())[:120] or None
        db.commit()
        db.refresh(actuel)
        return actuel

    # --- Dépenses (§4.2, §4.3) ---

    def _depense(self, db: Session, membre: Membre, depense_id: int, *, modifiable: bool = True) -> Depense:
        depense = db.get(Depense, depense_id)
        if depense is None or depense.org_id != membre.org_id or depense.person_id != membre.person_id:
            raise LookupError("Dépense introuvable.")
        if modifiable and depense.note_id is not None:
            raise ValueError("Cette dépense est déjà envoyée : reprenez la note pour la modifier.")
        return depense

    def _valider_ligne(self, nature: str, montant_centimes: int, jour: date) -> None:
        """Une ligne de pièce : positive, sauf les cotisations d'un bulletin de salaire (431, en moins) et,
        dans une vente, un remboursement repris par HelloAsso (import-auto-pieces.md §4.2) ; le total reste positif."""
        self._valider_saisie(-montant_centimes if nature in (SALAIRE, VENTE) and montant_centimes < 0 else montant_centimes, jour)

    def _valider_saisie(self, montant_centimes: int, jour: date) -> None:
        if montant_centimes <= 0:
            raise ValueError("Le montant doit être supérieur à zéro.")
        if montant_centimes > MONTANT_MAX_CENTIMES:
            raise ValueError("Ce montant semble trop élevé : vérifiez la virgule.")
        if jour > date.today():
            raise ValueError("La date de la dépense ne peut pas être dans le futur.")

    def creer_depense(
        self,
        db: Session,
        membre: Membre,
        *,
        jour: date,
        montant_centimes: int,
        categorie_id: int | None,
        description: str,
        lue_par_ia: bool = False,
    ) -> Depense:
        self._valider_saisie(montant_centimes, jour)
        depense = Depense(
            org_id=membre.org_id,
            person_id=membre.person_id,
            date=jour,
            montant_centimes=montant_centimes,
            categorie_id=self._categorie(db, membre.org_id, categorie_id),
            description=" ".join(description.split())[:200],
            lue_par_ia=lue_par_ia,
        )
        db.add(depense)
        db.commit()
        db.refresh(depense)
        return depense

    def modifier_depense(self, db: Session, membre: Membre, depense_id: int, **champs) -> Depense:
        depense = self._depense(db, membre, depense_id)
        if "categorie_id" in champs:
            depense.categorie_id = self._categorie(db, membre.org_id, champs["categorie_id"])
        if champs.get("jour") is not None:
            depense.date = champs["jour"]
        if champs.get("montant_centimes") is not None:
            depense.montant_centimes = champs["montant_centimes"]
        if champs.get("description") is not None:
            depense.description = " ".join(champs["description"].split())[:200]
        self._valider_saisie(depense.montant_centimes, depense.date)
        db.commit()
        db.refresh(depense)
        return depense

    def supprimer_depense(self, db: Session, membre: Membre, depense_id: int) -> None:
        depense = self._depense(db, membre, depense_id)
        chemins = [p.chemin for p in depense.pieces]
        db.delete(depense)
        db.commit()
        for chemin in chemins:
            self.stockage.delete(membre.org_id, chemin)

    # --- Justificatifs ---

    def ajouter_piece(self, db: Session, membre: Membre, depense_id: int, flux: BinaryIO, nom: str, type_mime: str) -> PieceJustificative:
        depense = self._depense(db, membre, depense_id)
        if type_mime not in TYPES_ACCEPTES:
            raise ValueError("Seules les photos (JPEG, PNG, WebP, HEIC) et les PDF sont acceptés.")
        if len(depense.pieces) >= PIECES_MAX:
            raise ValueError(f"Pas plus de {PIECES_MAX} justificatifs par dépense.")
        extension = Path(nom or "").suffix.lower() or _EXTENSIONS.get(type_mime, "")
        nom_fichier = f"{depense.date.isoformat()} {depense.description or 'ticket'} {depense.id}-{len(depense.pieces) + 1}{extension}"
        dossier = self.stockage.dossier_depenses(membre.org_id, membre.person_id, membre.nom)
        chemin, taille = self.stockage.put(membre.org_id, dossier, nom_fichier, flux)
        piece = PieceJustificative(
            depense_id=depense.id, chemin=chemin, type_mime=type_mime, nom=(nom or "")[:200], taille=taille,
            ordre=len(depense.pieces),
        )
        db.add(piece)
        db.commit()
        db.refresh(piece)
        return piece

    def supprimer_piece(self, db: Session, membre: Membre, piece_id: int) -> None:
        piece = db.get(PieceJustificative, piece_id)
        if piece is None:
            raise LookupError("Justificatif introuvable.")
        self._depense(db, membre, piece.depense_id)
        chemin = piece.chemin
        db.delete(piece)
        db.commit()
        self.stockage.delete(membre.org_id, chemin)

    def _chemin_piece(self, db: Session, membre: Membre, piece: PieceJustificative) -> Path:
        """Le fichier d'un justificatif : dans Docs une fois la dépense
        envoyée, sur le disque avant."""
        if piece.doc_node_id is not None and self.ports.classeur is not None:
            return self.ports.classeur.contenu(db, membre, piece.doc_node_id)
        if piece.drive_id is not None:
            if self.ports.drive is None:
                raise LookupError("Fichier du justificatif introuvable.")
            return self.ports.drive(db, membre.org_id, piece.drive_id, piece.drive_path or "")
        return self.stockage.chemin(membre.org_id, piece.chemin)

    def fichier_piece(self, db: Session, membre: Membre, piece_id: int) -> tuple[Path, str, str]:
        """(chemin, type, nom) : pour la personne elle-même ou un trésorier."""
        piece = db.get(PieceJustificative, piece_id)
        depense = piece.depense if piece is not None else None
        if depense is None or depense.org_id != membre.org_id:
            raise LookupError("Justificatif introuvable.")
        if depense.person_id != membre.person_id and not (membre.est_tresorier or membre.est_superuser):
            raise LookupError("Justificatif introuvable.")
        chemin = self._chemin_piece(db, membre, piece)
        if not chemin.exists():
            raise LookupError("Fichier du justificatif introuvable.")
        return chemin, piece.type_mime, piece.nom

    def archive_justificatifs(self, db: Session, membre: Membre, note_id: int) -> tuple[bytes, str]:
        """Zip des justificatifs d'une note (§7), pour un trésorier ou
        l'auteur : (contenu, nom du fichier), avec le PDF récapitulatif fait
        à la demande (financier.md §8.3 bis)."""
        note = self._note(db, membre.org_id, note_id)
        if note.person_id != membre.person_id and not (membre.est_tresorier or membre.est_superuser):
            raise LookupError("Note de frais introuvable.")
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w", zipfile.ZIP_STORED) as archive:
            recap = self._recapitulatif(db, membre, note)
            if recap is not None:
                archive.writestr(recapitulatif.NOM_FICHIER, recap)
            for depense in note.depenses:
                for piece in depense.pieces:
                    chemin = self._chemin_piece(db, membre, piece)
                    if chemin.exists():
                        # Rangé dans Docs, `chemin` garde le nom du fichier.
                        archive.write(chemin, Path(piece.chemin).name)
        nom = nom_propre(f"{note.envoyee_le.date().isoformat()} {note.titre} ({note.id})", 100)
        return tampon.getvalue(), f"{nom}.zip"

    # --- Lecture du ticket (§12) ---

    @property
    def lecture_disponible(self) -> bool:
        return self.ports.lecteur is not None and self.ports.lecteur.actif

    def lire_ticket(self, db: Session, membre: Membre, contenu: bytes, type_mime: str, nom: str = "") -> dict:
        """Champs pré-remplis ; la catégorie est ramenée à une de celles de
        l'organisation. `nom` : le nom du fichier, indice pour la lecture.
        Lève LectureImpossible."""
        if type_mime not in TYPES_ACCEPTES:
            raise LectureImpossible("Seules les photos et les PDF peuvent être lus.")
        if not self.lecture_disponible:
            raise LectureImpossible("La lecture automatique des tickets n'est pas disponible.")
        if type_mime == "application/pdf" and (not contenu.strip() or contenu.lstrip()[:1] in (b"{", b"<", b"[")):
            # Un fichier mal reçu (vide, ou une réponse JSON/HTML d'un drive) : le dire, au lieu d'un refus muet de la lecture (Seb, 17/12).
            logger.warning("« %s » n'est pas un PDF : %d octets, début %r", nom, len(contenu), contenu[:40])
            raise LectureImpossible(f"Le fichier reçu n'est pas un vrai PDF ({len(contenu)} octets) : ouvrez-le avec le trombone pour vérifier.")
        categories = self.categories(db, membre.org_id)
        lu: TicketLu = self.ports.lecteur.lire(db, membre.org_id, contenu, type_mime, [c.libelle for c in categories], nom=nom)
        par_libelle = {c.libelle.lower(): c for c in categories}
        categorie = par_libelle.get((lu.categorie or "").strip().lower())
        jour, approximative = None, False
        if lu.date and len(lu.date) > 7:
            try:
                jour = date.fromisoformat(lu.date)
            except ValueError:
                jour = None
        if jour is None:
            jour = _date_du_nom(nom)  # « 2026.02.28 Boyer 02.pdf » : la date que la lecture n'a pas donnée
        if jour is None and lu.date:
            try:
                # Un mois seul (« 2026-02 », facture « Février 2026 ») sans date dans le nom du fichier :
                # son dernier jour, et la pièce le signale (Seb, 1er/11).
                jour, approximative = _fin_de_mois(date.fromisoformat(f"{lu.date[:7]}-01")), True
            except ValueError:
                jour = None
        if jour is not None and jour > date.today():
            jour, approximative = None, False
        # Pour comprendre une lecture qui déçoit (Seb, 1er/11 : deux factures sans date), sans garder l'image.
        logger.info("Lecture de « %s » : date lue %r, retenue %s, montant %s, émetteur %r", nom, lu.date, jour, lu.montant_centimes, lu.commercant)
        description = lu.description or lu.commercant or ""
        if lu.commercant and lu.description and lu.commercant.lower() not in lu.description.lower():
            description = f"{lu.description} ({lu.commercant})"
        montant = lu.montant_centimes if lu.montant_centimes and 0 < lu.montant_centimes <= MONTANT_MAX_CENTIMES else None
        return {
            "date": jour.isoformat() if jour else None,
            "date_approximative": approximative,
            "montant_centimes": montant,
            "categorie_id": categorie.id if categorie else None,
            "description": description[:200],
            "commercant": (lu.commercant or "")[:120] or None,
            "sorte": lu.sorte,
            "emetteur_personne": lu.emetteur_personne,
            "client": (lu.client or "")[:120] or None,
            "beneficiaire": (lu.beneficiaire or "")[:120] or None,
            "iban": lu.iban,
            "motif": (lu.motif or "")[:140] or None,
            "numero_facture": " ".join((lu.numero_facture or "").split())[:40] or None,
            "salarie": " ".join((lu.salarie or "").split())[:120] or None,
            "paie": _paie_lue(lu),
            "cheques": [(nom[:120], centimes) for nom, centimes in lu.cheques if 0 < centimes <= MONTANT_MAX_CENTIMES],
            "compte_propose": lu.compte_propose if lu.compte_propose and re.fullmatch(r"[67]\d{2,5}", lu.compte_propose[0]) else None,
        }

    # --- Notes : côté membre (§4.4) ---

    def _note(self, db: Session, org_id: int, note_id: int) -> NoteFrais:
        note = db.get(NoteFrais, note_id)
        if note is None or note.org_id != org_id:
            raise LookupError("Note de frais introuvable.")
        return note

    def envoyer(
        self,
        db: Session,
        membre: Membre,
        *,
        depense_ids: list[int],
        titre: str,
        don: bool,
        rib: dict | None = None,
    ) -> NoteFrais:
        """Crée la note et la transmet aux trésoriers (pas d'étape « créée
        mais pas envoyée », §4.4). `rib` : {titulaire, iban, bic}, enregistré
        aussi dans le Profil."""
        if not depense_ids:
            raise ValueError("Cochez au moins une dépense à envoyer.")
        depenses = [self._depense(db, membre, i) for i in dict.fromkeys(depense_ids)]
        if rib is not None and (rib.get("iban") or "").strip():
            self.definir_rib(db, membre, titulaire=rib.get("titulaire"), iban=rib.get("iban"), bic=rib.get("bic"))
        actuel = self.rib(db, membre.org_id, membre.person_id)
        if not don and actuel is None:
            raise ValueError("Indiquez votre RIB pour être remboursé(e), ou cochez le don à l'association.")
        titre = " ".join((titre or "").split())[:120] or f"Note du {date.today().strftime('%d/%m/%Y')}"
        note = NoteFrais(org_id=membre.org_id, person_id=membre.person_id, titre=titre, statut=ENVOYEE, don=don)
        if actuel is not None and not don:
            note.rib_titulaire, note.rib_iban, note.rib_bic = actuel.titulaire, actuel.iban, actuel.bic
        # Établie par un trésorier pour la personne (§7 ter) : validée en même
        # temps (financier.md §8.3 bis).
        if membre.agissant_id is not None:
            note.statut, note.traitee_le, note.traitee_par = VALIDEE, _maintenant(), membre.agissant_id
        db.add(note)
        db.flush()
        for depense in depenses:
            depense.note_id = note.id
        db.commit()
        db.refresh(note)
        self._ranger(db, membre, note)
        if membre.agissant_id is None:
            self._prevenir_tresoriers(db, membre, note)
        return note

    def reprendre(self, db: Session, membre: Membre, note_id: int) -> None:
        """Tant qu'aucun trésorier n'a validé (ou après un refus) : la note
        disparaît et ses dépenses repassent « À envoyer » ; ses justificatifs
        quittent Docs (corbeille) pour revenir avec les dépenses."""
        note = self._note(db, membre.org_id, note_id)
        if note.person_id != membre.person_id:
            raise LookupError("Note de frais introuvable.")
        if note.statut not in (ENVOYEE, REFUSEE):
            raise ValueError("Cette note est déjà validée : elle ne peut plus être reprise.")
        self._rendre_depenses(db, membre, membre, note)

    def _rendre_depenses(self, db: Session, membre: Membre, auteur: Membre, note: NoteFrais) -> None:
        """La note disparaît, ses dépenses repassent « À envoyer » chez
        l'auteur ; ses justificatifs quittent Docs (corbeille) pour revenir
        avec les dépenses."""
        dossier = self.stockage.dossier_depenses(auteur.org_id, auteur.person_id, auteur.nom)
        rangees = []
        for depense in note.depenses:
            for piece in depense.pieces:
                if piece.doc_node_id is None:
                    continue
                with open(self._chemin_piece(db, membre, piece), "rb") as source:
                    piece.chemin, _ = self.stockage.put(auteur.org_id, dossier, Path(piece.chemin).name, source)
                rangees.append(piece.doc_node_id)
                piece.doc_node_id = None
        db.commit()
        if rangees:
            self._declasser(db, membre, note, rangees)
        for depense in list(note.depenses):
            depense.note_id = None
        db.flush()
        db.delete(note)
        db.commit()

    def espace(self, db: Session, membre: Membre) -> dict:
        """Tout ce qu'affiche « Mes notes de frais »."""
        a_envoyer = db.scalars(
            select(Depense)
            .where(Depense.org_id == membre.org_id, Depense.person_id == membre.person_id, Depense.note_id.is_(None))
            .order_by(Depense.date.desc(), Depense.id.desc())
        )
        notes = db.scalars(
            select(NoteFrais)
            .where(NoteFrais.org_id == membre.org_id, NoteFrais.person_id == membre.person_id, NoteFrais.nature != VENTE)
            .order_by(NoteFrais.envoyee_le.desc(), NoteFrais.id.desc())
        )
        rib = self.rib(db, membre.org_id, membre.person_id)
        return {
            "a_envoyer": [self.depense_dict(d) for d in a_envoyer],
            "notes": [self.note_dict(n) for n in notes],
            "rib": self.rib_dict(rib),
            "categories": [{"id": c.id, "libelle": c.libelle, "code": c.code} for c in self.categories(db, membre.org_id)],
            "planComptable": self.ports.plan is not None,
            "tresoriers": len(self.annuaire.tresoriers(db, membre.org_id)),
            "lecture_disponible": self.lecture_disponible,
        }

    def compteurs(self, db: Session, membre: Membre) -> dict:
        """Pour la ligne du Profil : « 3 à envoyer », « 1 en attente »."""
        a_envoyer = db.scalars(
            select(Depense.id).where(
                Depense.org_id == membre.org_id, Depense.person_id == membre.person_id, Depense.note_id.is_(None)
            )
        ).all()
        en_attente = db.scalars(
            select(NoteFrais.id).where(
                NoteFrais.org_id == membre.org_id,
                NoteFrais.person_id == membre.person_id,
                (NoteFrais.statut == ENVOYEE) | (NoteFrais.statut.in_(EN_PAIEMENT) & NoteFrais.don.is_(False)),
            )
        ).all()
        resultat = {"a_envoyer": len(a_envoyer), "en_attente": len(en_attente)}
        if membre.est_tresorier:
            resultat["a_valider"] = len(
                db.scalars(select(NoteFrais.id).where(NoteFrais.org_id == membre.org_id, NoteFrais.statut == ENVOYEE)).all()
            )
        return resultat

    # --- Notes : côté trésorier (§7) ---

    def _exiger_tresorier(self, membre: Membre) -> None:
        if not (membre.est_tresorier or membre.est_superuser):
            raise PermissionError("Réservé aux trésoriers de l'association.")

    def personnes(self, db: Session, membre: Membre) -> list[Personne]:
        """Pour qui un trésorier peut saisir (Financier › ⋯ « pour quelqu'un »)."""
        self._exiger_tresorier(membre)
        return self.annuaire.toutes(db, membre.org_id)

    # --- Personnes extérieures (§7 quater) ---

    def exterieurs(self, db: Session, membre: Membre) -> list[External]:
        self._exiger_tresorier(membre)
        return list(db.scalars(
            select(External).where(External.org_id == membre.org_id, External.removed_at.is_(None)).order_by(External.name)
        ))

    def _exterieur(self, db: Session, membre: Membre, external_id: int) -> External:
        self._exiger_tresorier(membre)
        external = db.get(External, external_id)
        if external is None or external.org_id != membre.org_id or external.removed_at is not None:
            raise LookupError("Personne extérieure inconnue.")
        return external

    def enregistrer_exterieur(
        self, db: Session, membre: Membre, external_id: int | None, *, nom: str, email: str | None,
        telephone: str | None = None, rib: dict | None = None,
    ) -> Personne:
        """Ajoute (external_id None) ou corrige une personne extérieure : nom,
        mail et téléphone facultatifs, et son RIB pour la payer."""
        nom = " ".join((nom or "").split())[:120]
        if not nom:
            raise ValueError("Indiquez son nom.")
        external = self._exterieur(db, membre, external_id) if external_id else External(org_id=membre.org_id)
        if external_id is None:
            self._exiger_tresorier(membre)
            db.add(external)
        external.name, external.email = nom, (email or "").strip()[:254] or None
        external.phone = " ".join((telephone or "").split())[:30] or None
        db.flush()
        if rib is not None:
            self.definir_rib(db, replace(membre, person_id=externals.person_id(external.id)), **rib)
        db.commit()
        return externals.personne(external)

    def demander_rib(self, db: Session, membre: Membre, external_id: int) -> None:
        """Mail à la personne extérieure pour qu'elle envoie son RIB ; elle
        répond au trésorier, qui le recopie dans sa fiche."""
        external = self._exterieur(db, membre, external_id)
        if not external.email:
            raise ValueError("Ajoutez d'abord son mail.")
        org = self.annuaire.organisation(db, membre.org_id)
        repondre_a = org.email_tresorier or (membre.emails[0] if membre.emails else None) or org.email_contact
        texte = (
            f"Bonjour {external.name},\n\n"
            f"Pour vous payer par virement, {org.nom} a besoin de votre RIB. "
            "Répondez à ce mail en le joignant (photo ou PDF), ou en recopiant votre IBAN.\n\n"
            f"Merci,\n{membre.nom}, {org.nom}"
        )
        self._mail(db, membre.org_id, [external.email], f"{org.nom} : votre RIB pour vous payer", texte, repondre_a)

    def retirer_exterieur(self, db: Session, membre: Membre, external_id: int) -> None:
        """Plus proposée dans « Pour qui ? » ; ses notes gardent son nom."""
        self._exterieur(db, membre, external_id).removed_at = _maintenant()
        db.commit()

    def agir_pour(self, db: Session, membre: Membre, person_id: int) -> Membre:
        """Le trésorier saisit et envoie pour une personne de l'organisation :
        dépenses, RIB et notes sont alors à son nom à elle."""
        self._exiger_tresorier(membre)
        personne = self.annuaire.personnes(db, membre.org_id, {person_id}).get(person_id)
        if personne is None:
            raise LookupError("Personne inconnue dans cette organisation.")
        return replace(
            membre, person_id=personne.person_id, nom=personne.nom, emails=personne.emails, agissant_id=membre.person_id
        )

    def note_tresorerie(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """Une pièce de l'école, pour le trésorier (fiche ouverte depuis la Balance)."""
        self._exiger_tresorier(membre)
        return self._note(db, membre.org_id, note_id)

    def tresorerie(self, db: Session, membre: Membre, filtre: str) -> list[dict]:
        """Une puce de Financier › Pièces (une nature : les notes à valider
        d'abord), ou un des filtres d'avant (a_valider, a_rembourser,
        terminees)."""
        self._exiger_tresorier(membre)
        if filtre not in FILTRES + NATURES:
            raise ValueError("Filtre inconnu.")
        requete = select(NoteFrais).where(NoteFrais.org_id == membre.org_id)
        if filtre in NATURES:
            requete = requete.where(NoteFrais.nature == filtre).order_by(
                (NoteFrais.statut != ENVOYEE), NoteFrais.envoyee_le.desc(), NoteFrais.id.desc()
            )
        elif filtre == "a_valider":
            requete = requete.where(NoteFrais.statut == ENVOYEE).order_by(NoteFrais.envoyee_le)
        elif filtre == "a_rembourser":
            requete = requete.where(NoteFrais.statut.in_(EN_PAIEMENT), NoteFrais.don.is_(False), NoteFrais.nature != VENTE).order_by(NoteFrais.traitee_le)
        elif filtre == "a_trancher":
            requete = requete.where(self._a_trancher()).order_by(NoteFrais.envoyee_le.desc(), NoteFrais.id.desc())
        else:
            requete = requete.where(
                (NoteFrais.statut.in_((REMBOURSEE, REFUSEE))) | ((NoteFrais.statut == VALIDEE) & NoteFrais.don.is_(True))
            ).order_by(NoteFrais.envoyee_le.desc())
        return self.notes_dicts(db, membre, list(db.scalars(requete)))

    @staticmethod
    def _a_trancher():
        """Puce À trancher (Seb, 6/11) : les pièces mises « plus tard » et les
        pièces établies par un trésorier qu'il a refusées."""
        return ((NoteFrais.statut == ENVOYEE) & NoteFrais.deferred_at.is_not(None)) | (
            (NoteFrais.statut == REFUSEE) & NoteFrais.established_by.is_not(None)
        )

    def plus_tard(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """« Plus tard » dans la revue : la pièce reste À valider, passe dans
        À trancher et son fichier dans Docs › Financier › A TRAITER ; la
        question de l'appli (ligne proposée, écart) reste posée sur la fiche."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.statut != ENVOYEE:
            raise ValueError("Cette pièce n'est plus à valider.")
        note.deferred_at = _maintenant()
        db.commit()
        db.refresh(note)
        self._reranger(db, membre, note)
        return note

    def deja_payee(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """« Déjà payée » (§7 septies, Seb 9/11) : la pièce est enregistrée et
        validée sans chercher la ligne du compte ; elle attend dans Rapprocher
        (pas dans Virements) jusqu'à ce qu'une ligne lui soit rattachée."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.statut not in (ENVOYEE, VALIDEE) or note.don:
            raise ValueError("Cette pièce n'est pas à valider ni à payer.")
        if note.bank_operation_id is not None:
            raise ValueError("Cette pièce a déjà sa transaction bancaire.")
        if note.statut == ENVOYEE:
            self._exiger_complete(note)
            note.traitee_le, note.traitee_par = _maintenant(), membre.person_id
        note.statut, note.deferred_at, note.paid_unmatched_at = VALIDEE, None, _maintenant()
        self._numeroter(db, note)
        db.commit()
        db.refresh(note)
        self._reranger(db, membre, note)
        return note

    def regler_ecart(self, db: Session, membre: Membre, note_id: int, choix: str) -> NoteFrais:
        """Une pièce payée par une ligne qui ne fait pas son montant (Seb, 6/11) :
        « il nous rembourse » (refund, on attend la ligne en sens inverse),
        « on lui doit encore » (pay_rest : une pièce À payer du reste, dans
        Virements), « on laisse tomber » (write_off). L'écart cesse d'être
        signalé ; la décision reste écrite sur la pièce et dans le rapprochement."""
        self._exiger_tresorier(membre)
        if choix not in ECARTS:
            raise ValueError("Choix inconnu.")
        note = self._note(db, membre.org_id, note_id)
        ecart = self._ecart(db, note)
        if not ecart:
            raise ValueError("Cette pièce n'a pas d'écart avec la transaction bancaire.")
        if choix == "refund" and ecart < 0 or choix == "pay_rest" and ecart > 0:
            raise ValueError("Ce choix ne va pas avec le sens de l'écart.")
        if choix == "pay_rest":
            reste = NoteFrais(
                org_id=note.org_id, nature=note.nature, statut=VALIDEE, person_id=note.person_id, supplier=note.supplier,
                titre=f"Reste dû : {note.titre}"[:120], established_by=membre.person_id,
                traitee_le=_maintenant(), traitee_par=membre.person_id, parent_note_id=note.id,
            )
            self._recopier_rib(db, reste)
            db.add(reste)
            db.flush()
            premiere = note.depenses[0] if note.depenses else None
            db.add(Depense(
                org_id=note.org_id, person_id=note.person_id, date=premiere.date if premiere else date.today(),
                montant_centimes=-ecart, description=f"Reste dû sur {note.titre}"[:200], note_id=reste.id,
                categorie_id=premiere.categorie_id if premiere else None,
            ))
        note.gap_settlement = choix
        db.commit()
        db.refresh(note)
        return note

    def _ecart(self, db: Session, note: NoteFrais) -> int:
        """Ce que la ligne du compte a payé en plus (> 0) ou en moins (< 0) que
        les pièces qu'elle paie ; 0 sans ligne ou si tout tombe juste."""
        if note.statut != REMBOURSEE or not note.bank_operation_id or not self.ports.banque:
            return 0
        operation = self.ports.banque.operation(db, note.org_id, note.bank_operation_id)
        if operation is None:
            return 0
        payees = db.scalars(select(NoteFrais).where(NoteFrais.org_id == note.org_id, NoteFrais.bank_operation_id == operation.id))
        # Une vente est encaissée par un crédit (> 0), une dépense payée par un débit (< 0).
        encaisse = operation.montant_centimes if note.nature == VENTE else -operation.montant_centimes
        return encaisse - sum(self.total(n) for n in payees)

    def notes_dicts(self, db: Session, membre: Membre, notes: list[NoteFrais]) -> list[dict]:
        """Vu du trésorier : avec les noms, et l'opération du compte qui
        semble payer la pièce (`paiement_propose`)."""
        ids = {n.person_id for n in notes} | {i for n in notes for i in (n.traitee_par, n.prepared_by, n.payer_id, n.suggested_person_id) if i}
        personnes = self.annuaire.personnes(db, membre.org_id, ids - {PERSONNE_A_CHOISIR})
        prises = self._operations_prises(db, membre.org_id)
        resultat = []
        for note in notes:
            ligne = self.note_dict(note, personnes=personnes)
            rattachee = self.ports.banque.operation(db, note.org_id, note.bank_operation_id) if note.bank_operation_id and self.ports.banque else None
            operation = None if rattachee else self.paiement_propose(db, note, prises)
            ligne["paiement_propose"] = operation and self._operation_sans_facture_dict(db, note.org_id, operation)
            ligne["operation"] = rattachee and self._operation_dict(rattachee)
            ligne["operation_id"] = note.bank_operation_id
            ligne["paiements_possibles"] = [] if rattachee or operation else self.paiements_possibles(db, note, prises)
            ligne["detachable"] = rattachee is not None and self._detachable(db, note)
            ligne["especes"] = self._en_especes(note)
            # Saison de la pièce clôturée au Financier : rangée dans la saison en cours.
            ligne["saison_cloturee"] = bool(self.ports.banque) and self.ports.banque.cloturee(db, note.org_id, self._date_docs(note))
            ligne["plus_tard"] = note.deferred_at is not None
            ligne["a_rapprocher"] = note.paid_unmatched_at is not None and note.statut == VALIDEE
            ligne["ecart_centimes"] = self._ecart(db, note)
            ligne["ecart_regle"] = note.gap_settlement
            chemin = self._chemin_docs(db, note)
            # File put on a club drive (financier.md §8.13): its folder there.
            sur_drive = next((p.drive_path for d in note.depenses for p in d.pieces if p.drive_path), None)
            if sur_drive:
                ligne["rangement"] = " › ".join(["Drive", *sur_drive.split("/")[:-1]])
            else:
                ligne["rangement"] = " › ".join(["Financier", *chemin]) if chemin else None
            # À valider : le nom que prendra le fichier à la validation (Seb, 16/12).
            premiere = next(((d, p) for d in note.depenses for p in d.pieces if not p.is_proof), None)
            ligne["nom_propose"] = (
                self._nom_dans_docs(note, *premiere, self._nom_personne(db, note))
                if premiere and note.statut == ENVOYEE and not premiere[1].doc_node_id and not premiere[1].linked else None
            )
            # Le compte de tiers des écritures de la pièce (revue de l'import et fiche, Seb 10/11).
            tiers = self.ports.tiers and note.statut != REFUSEE and self.ports.tiers(db, note.org_id, note.nature, self._nom_tiers(note, personnes))
            ligne["tiers"] = {"numero": tiers[0], "libelle": tiers[1]} if tiers else None
            ligne["meme_facture"] = self._meme_facture(db, note) if note.statut == ENVOYEE and not note.duplicate_of_id else None
            resultat.append(ligne)
        return resultat

    def _meme_facture(self, db: Session, note: NoteFrais) -> dict | None:
        """Doublon probable (Seb, 17/12) : un autre fichier, mais ce qui est lu
        est pareil (même nature, fournisseur, date, montant, et numéro de
        facture quand les deux en ont un), par exemple la même facture
        scannée deux fois. Signalé, jamais bloqué : deux pizzas le même jour
        existent."""
        if note.nature not in (ACHAT, VENTE, SALAIRE) or not note.supplier or not note.depenses:
            return None
        jour, total = self._date_docs(note), self.total(note)
        cle = _sans_accents(note.supplier).strip()
        autres = db.scalars(select(NoteFrais).join(Depense, Depense.note_id == NoteFrais.id).where(
            NoteFrais.org_id == note.org_id, NoteFrais.id != note.id, NoteFrais.statut != REFUSEE,
            NoteFrais.nature == note.nature, Depense.date == jour,
        ).distinct().order_by(NoteFrais.id))
        for autre in autres:
            if (_sans_accents(autre.supplier or "").strip() == cle and self.total(autre) == total
                    and not (note.invoice_number and autre.invoice_number and note.invoice_number != autre.invoice_number)):
                return {"id": autre.id, "titre": autre.titre, "date": jour.isoformat(), "numero_piece": autre.piece_number}
        return None

    @staticmethod
    def _nom_tiers(note: NoteFrais, personnes: dict) -> str:
        if note.nature in SANS_PERSONNE:
            return note.supplier or ""
        personne = personnes.get(note.person_id)
        return personne.nom if personne else (note.supplier or "")

    @staticmethod
    def _operation_dict(operation: OperationBancaire) -> dict:
        return {
            "id": operation.id, "date": operation.date.isoformat(), "libelle": operation.libelle,
            "montant_centimes": operation.montant_centimes, "compte": operation.compte, "compte_plan": operation.compte_plan,
        }

    def _sans_facture(self, db: Session, org_id: int, operation_id: int) -> OperationReceipt | None:
        """Ce qu'on sait d'une transaction sans pièce (§7 octies), s'il y a quelque chose."""
        return db.scalar(select(OperationReceipt).where(
            OperationReceipt.org_id == org_id, OperationReceipt.bank_operation_id == operation_id
        ))

    def _operation_sans_facture_dict(self, db: Session, org_id: int, operation: OperationBancaire) -> dict:
        """L'opération proposée pour une pièce, avec `sans_facture` quand la
        trésorière l'a justifiée sans facture ou qu'elle porte un avis de
        virement : la revue le dit, et demande (« c'est elle ? ») au lieu de
        rattacher toute seule (Seb, 10/11)."""
        su = self._sans_facture(db, org_id, operation.id)
        sans_facture = None
        if su is not None and (su.no_receipt_reason or su.proof_doc_node_id):
            sans_facture = {"raison": su.no_receipt_reason, "avis": su.proof_doc_node_id is not None}
        return {**self._operation_dict(operation), "sans_facture": sans_facture}

    def compteurs_tresorerie(self, db: Session, membre: Membre) -> dict:
        """Badges des puces : ce qui attend une action de qui regarde. Par
        nature, les notes à valider ; Virements, les à payer, les préparés
        pour moi et les envoyés vus sur le compte (financier.md §8.3 bis)."""
        self._exiger_tresorier(membre)
        a_valider = db.scalars(
            select(NoteFrais.nature).where(NoteFrais.org_id == membre.org_id, NoteFrais.statut == ENVOYEE, NoteFrais.deferred_at.is_(None))
        ).all()
        compteurs = {nature: a_valider.count(nature) for nature in NATURES}
        compteurs["a_valider"] = len(a_valider)  # la puce À valider (Seb, 17/12)
        compteurs["a_trancher"] = db.scalar(select(func.count()).select_from(NoteFrais).where(NoteFrais.org_id == membre.org_id, self._a_trancher())) or 0
        en_paiement = db.scalars(
            select(NoteFrais).where(
                NoteFrais.org_id == membre.org_id, NoteFrais.don.is_(False), NoteFrais.statut.in_(EN_PAIEMENT),
                NoteFrais.nature != VENTE,
            )
        ).all()
        prises = self._operations_prises(db, membre.org_id)
        compteurs["virements"] = sum(
            (note.statut == VALIDEE and note.paid_unmatched_at is None)
            or (note.statut == PREPAREE and note.payer_id == membre.person_id)
            or (note.statut == VIREE and self.paiement_propose(db, note, prises) is not None)
            for note in en_paiement
        )
        # Rapprocher (§7 septies) : les paires que l'appli propose, et les pièces « déjà payées » sans ligne.
        a_rapprocher = [n for n in db.scalars(
            select(NoteFrais).where(
                NoteFrais.org_id == membre.org_id, NoteFrais.don.is_(False), NoteFrais.bank_operation_id.is_(None),
                NoteFrais.statut.in_((ENVOYEE,) + EN_PAIEMENT),
            )
        )]
        compteurs["rapprocher"] = sum(
            1 for n in a_rapprocher
            if n.paid_unmatched_at is not None or self.paiement_propose(db, n, prises) is not None or self.paiements_possibles(db, n, prises)
        )
        return compteurs

    def valider(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.statut != ENVOYEE:
            raise ValueError("Cette note n'est plus à valider.")
        if note.nature == FRAIS and note.person_id == membre.person_id and any(
            t.person_id != membre.person_id for t in self.annuaire.tresoriers(db, membre.org_id)
        ):
            raise PermissionError("Un autre trésorier doit valider votre propre note.")
        self._exiger_complete(note)
        note.deferred_at, note.suggested_person_id = None, None
        if note.bank_operation_id is not None:
            # Payée selon la banque (§7 quinquies) : la validation du trésorier la passe Payé, sans rien annoncer.
            self._rattacher(db, membre, note, note.bank_operation_id, prevenir=False)
            return note
        note.statut, note.traitee_le, note.traitee_par = VALIDEE, _maintenant(), membre.person_id
        self._numeroter(db, note)
        db.commit()
        db.refresh(note)
        self._reranger(db, membre, note)
        if note.nature != FRAIS:
            return note
        if note.don:
            self._prevenir_auteur(db, membre, note, "validée (don à l'association)", "Merci pour votre don : votre note de frais a été validée.")
        else:
            self._prevenir_auteur(db, membre, note, "validée", "Votre note de frais a été validée ; le remboursement suivra.")
        return note

    def _numeroter(self, db: Session, note: NoteFrais) -> None:
        """Numéro de pièce à la validation (financier.md §8.7, Seb 10/11) :
        « AC-2025-001 », par saison (septembre → août, l'année du début) et
        par journal ; donné une fois, jamais repris ni réattribué."""
        if note.piece_number:
            return
        jour = self._date_docs(note)
        prefix = f"{JOURNAUX[note.nature]}-{jour.year if jour.month >= 9 else jour.year - 1}-"
        existing = db.scalars(
            select(NoteFrais.piece_number).where(NoteFrais.org_id == note.org_id, NoteFrais.piece_number.like(prefix + "%"))
        )
        last = max((int(n[len(prefix):]) for n in existing if n[len(prefix):].isdigit()), default=0)
        note.piece_number = f"{prefix}{last + 1:03d}"

    def _poser_numero(self, db: Session, note: NoteFrais, numero: str | None) -> None:
        """Le numéro de pièce saisi à la main (Seb, 10/11), facultatif : il
        remplace celui que l'appli donnerait à la validation ; unique dans
        l'école, sans tenir compte des majuscules."""
        numero = " ".join((numero or "").split())[:20]
        if not numero or numero == note.piece_number:
            return
        autre = db.scalar(select(NoteFrais.id).where(
            NoteFrais.org_id == note.org_id, func.lower(NoteFrais.piece_number) == numero.lower(),
            NoteFrais.id != note.id if note.id is not None else True,
        ))
        if autre is not None:
            raise ValueError(f"Le numéro de pièce {numero} est déjà pris.")
        note.piece_number = numero

    @staticmethod
    def _exiger_complete(note: NoteFrais) -> None:
        """Une pièce photographiée en rafale se complète avant d'être validée."""
        if note.nature not in SANS_PERSONNE and note.person_id == PERSONNE_A_CHOISIR:
            raise ValueError("Choisissez d'abord pour qui est cette pièce.")
        if note.nature == SALAIRE:
            if not note.depenses or note.depenses[0].montant_centimes <= 0 or NotesDeFrais.total(note) <= 0:
                raise ValueError("Indiquez d'abord le salaire brut et les cotisations : le net payé doit être positif.")
        elif note.nature == VENTE and note.depenses and NotesDeFrais.total(note) > 0:
            if any(d.montant_centimes == 0 for d in note.depenses):
                raise ValueError("Indiquez d'abord le montant.")
        elif any(d.montant_centimes <= 0 for d in note.depenses):
            raise ValueError("Indiquez d'abord le montant.")

    # --- Établir une dépense : le « + » de Financier › Pièces (financier.md §8.3 bis) ---

    def etablir(
        self,
        db: Session,
        membre: Membre,
        *,
        nature: str | None = None,
        fichier: tuple[bytes, str, str] | None = None,
        person_id: int | None = None,
        fournisseur: str | None = None,
        jour: date | None = None,
        montant_centimes: int | None = None,
        description: str = "",
        valider: bool = False,
        categorie_id: int | None = None,
        batch_id: str | None = None,
        numero_piece: str | None = None,
        lien: dict | None = None,
        lire: bool = True,
        lignes: list[tuple] | None = None,
        deja_lu: dict | None = None,
    ) -> NoteFrais | Preuve:
        """Une pièce établie par un trésorier : une photo (ou un fichier) =
        une note d'une dépense, créée aussitôt. La lecture remplit ce qu'elle
        peut ; le trésorier vérifie, corrige et valide ensuite (rafale).
        Sans `nature`, l'appli la propose d'après la pièce (§7 quinquies) :
        une facture d'un prof de l'école = honoraires, une facture faite par
        ou adressée à une autre personne = sa note de frais, sinon achat. La preuve d'un virement
        n'est pas une dépense : elle est rapprochée de la pièce qu'elle paie
        (`Preuve`). `valider` : tout est saisi, validé en même temps.
        `lien` (Importation automatique de pièces) : le fichier reste où il est, dans un
        dossier du club ({"doc_node_id"} ou {"drive_id", "drive_path"}) ;
        jamais rangé, déplacé ni effacé par l'appli. `lire=False` : pas de
        lecture payante (pièce reconstituée par l'appli, tout est déjà connu).
        Vente (financier.md §8.12) : `lignes` = (catégorie, montant) de chaque
        compte de produits, la première porte le fichier, et un 3e élément
        facultatif : le nom écrit pour cette ligne (un chèque d'une remise) ;
        une pièce lue comme une recette (« vente ») est proposée en Vente, une
        remise qui liste ses chèques, une ligne par chèque."""
        self._exiger_tresorier(membre)
        if lignes:
            categorie_id, montant_centimes = lignes[0][:2]
        if nature is not None and nature not in NATURES:
            raise ValueError("Nature inconnue.")
        lu = deja_lu or {}
        if fichier is not None:
            contenu, nom, type_mime = fichier
            if type_mime not in TYPES_ACCEPTES:
                raise ValueError("Seules les photos (JPEG, PNG, WebP, HEIC) et les PDF sont acceptés.")
            if lire and deja_lu is None and len(contenu) <= 10 * 1024 * 1024 and self.lecture_disponible:
                try:
                    lu = self.lire_ticket(db, membre, contenu, type_mime, nom)
                except LectureImpossible as erreur:
                    logger.warning("Lecture de « %s » impossible : %s", nom, erreur)
                    lu = {}
        if nature is None and lu.get("sorte") == "salaire" and lu.get("paie") and self.paie_active(db, membre.org_id):
            nature = SALAIRE
        if nature == SALAIRE and not lignes and lu.get("paie"):
            # Bulletin lu (financier.md §8.11) : brut, cotisations du salarié et de l'employeur pré-remplis.
            paie = lu["paie"]
            lignes = self.lignes_paie(db, membre.org_id, paie["brut"], paie["salarie"], paie["employeur"])
            categorie_id, montant_centimes = lignes[0]
        if nature is None and lu.get("sorte") == "virement" and lien is None:
            return self._preuve_de_virement(db, membre, lu, fichier)
        if nature is None and lu.get("sorte") == "attestation_paie" and lien is None:
            return self._attestation_paie(db, membre, lu, fichier)
        date_approximative = False
        if jour is None and lu.get("date"):
            jour, date_approximative = date.fromisoformat(lu["date"]), bool(lu.get("date_approximative"))
        jour = jour or date.today()
        montant = montant_centimes if montant_centimes is not None else (lu.get("montant_centimes") or 0)
        if montant or valider:
            self._valider_saisie(montant, jour)
        description = " ".join((description or lu.get("description") or "").split())[:200]
        emetteur = " ".join((lu.get("commercant") or "").split())[:120] or None
        if person_id is not None:
            personne = self._personne_de_l_org(db, membre, person_id)
        elif lu.get("emetteur_personne") is False:
            # Une société facture : la pièce est à celui à qui elle est adressée.
            personne = self._reconnaitre_personne(db, membre, lu.get("client") or "", jour)
        else:
            personne = self._reconnaitre_personne(db, membre, f"{emetteur or ''} {lu.get('description') or ''}", jour)
        proche = None
        if personne is None and person_id is None and lu:
            # Personne reconnue à une lettre près : proposée à la revue, jamais décidée (Seb, 10/11).
            lu_sur = (lu.get("client") or "") if lu.get("emetteur_personne") is False else f"{emetteur or ''} {lu.get('description') or ''}"
            proche = self._personne_proche(db, membre, lu_sur, jour)
        if nature is None and lu.get("sorte") == "vente":
            nature = VENTE
        cheques = lu.get("cheques") or []
        if nature == VENTE and not lignes and montant_centimes is None and len(cheques) > 1 and sum(c for _, c in cheques) == montant:
            # Remise de chèques détaillée (financier.md §8.12) : une ligne par chèque, le nom rapproché
            # d'une fiche de l'appli, le compte de la dernière vente à ce nom (proposition, à vérifier).
            lignes = []
            for nom, centimes in cheques:
                personne_cheque = self._reconnaitre_personne(db, membre, nom, jour) or self._personne_proche(db, membre, nom, jour)
                nom = personne_cheque.nom if personne_cheque is not None else nom
                lignes.append((self._compte_du_cheque(db, membre.org_id, nom), centimes, nom))
            categorie_id, montant = lignes[0][:2]
        if nature is None:
            # Seb, 31/10 : seul un prof de l'école donne des honoraires ; un
            # extérieur qui facture, c'est une note de frais à son nom.
            if personne is not None and personne.role == "prof" and lu.get("emetteur_personne") is not False:
                nature = HONORAIRES
            elif personne is not None or lu.get("emetteur_personne"):
                nature = FRAIS  # une personne a payé ou facturé : on la rembourse
            else:
                nature = ACHAT
        note = NoteFrais(
            org_id=membre.org_id, nature=nature, statut=ENVOYEE, titre="", established_by=membre.person_id,
            batch_id=(batch_id or "")[:36] or None, suggested_person_id=proche.person_id if proche is not None else None,
        )
        if nature in SANS_PERSONNE:
            note.person_id = membre.person_id
            # Une vente : de qui vient l'argent (à qui l'association a facturé), sinon ce que dit la pièce.
            lu_qui = (lu.get("client") or lu.get("description")) if nature == VENTE else lu.get("salarie") if nature == SALAIRE else emetteur
            note.supplier = " ".join((fournisseur or lu_qui or "").split())[:120] or None
        else:
            note.person_id = personne.person_id if personne is not None else PERSONNE_A_CHOISIR
            if personne is None and lu.get("emetteur_personne"):
                note.supplier = emetteur  # le nom lu, pour « Pour qui ? » (ou « + Quelqu'un d'extérieur »)
        note.titre = self._titre(note, jour)
        self._poser_numero(db, note, numero_piece)
        note.invoice_number = lu.get("numero_facture")
        self._recopier_rib(db, note)
        if valider:
            note.statut, note.traitee_le, note.traitee_par = VALIDEE, _maintenant(), membre.person_id
        db.add(note)
        db.flush()
        depense = Depense(
            org_id=membre.org_id, person_id=note.person_id, date=jour, montant_centimes=montant,
            description=(lignes[0][2] if lignes and len(lignes[0]) > 2 and lignes[0][2] else description)[:200],
            lue_par_ia=bool(lu), date_approximative=date_approximative, note_id=note.id,
            categorie_id=self._categorie(
                db, membre.org_id,
                categorie_id if categorie_id is not None else self._categorie_habituelle(db, note) or lu.get("categorie_id"),
            ),
        )
        if depense.categorie_id is None and lu.get("compte_propose"):
            # Aucun compte ne convenait (financier.md §8.2 bis) : celui que la lecture propose, à créer d'un toucher.
            numero, libelle = lu["compte_propose"]
            if numero.startswith("7" if nature == VENTE else "6"):
                depense.suggested_account = f"{numero} {libelle}"[:100]
        db.add(depense)
        for autre in (lignes or [])[1:]:
            autre_categorie, autre_montant = autre[:2]
            self._valider_ligne(nature, autre_montant, jour)
            db.add(Depense(
                org_id=membre.org_id, person_id=note.person_id, date=jour, montant_centimes=autre_montant,
                description=((autre[2] if len(autre) > 2 else None) or description)[:200], lue_par_ia=bool(lu),
                note_id=note.id, categorie_id=self._categorie(db, membre.org_id, autre_categorie),
            ))
        db.flush()
        db.refresh(note)
        if valider:
            self._exiger_complete(note)
            self._numeroter(db, note)  # saisie à la main validée d'un coup : elle aussi a son numéro (Seb, 10/11)
        if fichier is not None and lien is not None:
            depense.pieces.append(PieceJustificative(
                chemin=(fichier[1] or "")[:500], type_mime=fichier[2], nom=(fichier[1] or "")[:200],
                taille=len(fichier[0]), ordre=len(depense.pieces), sha256=hashlib.sha256(fichier[0]).hexdigest(),
                linked=True, doc_node_id=lien.get("doc_node_id"), drive_id=lien.get("drive_id"),
                drive_path=lien.get("drive_path"),
            ))
            db.flush()
            note.duplicate_of_id = self._meme_fichier(db, note)
        elif fichier is not None:
            self._poser_piece(
                membre, depense, io.BytesIO(fichier[0]), fichier[1], fichier[2],
                nom_personne=personne.nom if personne is not None and nature not in SANS_PERSONNE else membre.nom,
            )
            db.flush()
            note.duplicate_of_id = self._meme_fichier(db, note)
        db.commit()
        db.refresh(note)
        self._ranger(db, membre, note)
        self._payee_par_la_banque(db, membre, note)
        return note

    def ajouter_page(self, db: Session, membre: Membre, note_id: int, flux: BinaryIO, nom: str, type_mime: str) -> NoteFrais:
        """« Encore une page de celle-ci » : une page de plus pour la dernière
        dépense de la note (facture de deux pages, ticket de dépôt + cahier)."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.statut in (REFUSEE, REMBOURSEE) or not note.depenses:
            raise ValueError("On n'ajoute plus de page à cette pièce.")
        if type_mime not in TYPES_ACCEPTES:
            raise ValueError("Seules les photos (JPEG, PNG, WebP, HEIC) et les PDF sont acceptés.")
        depense = note.depenses[-1]
        if len(depense.pieces) >= PIECES_MAX:
            raise ValueError(f"Pas plus de {PIECES_MAX} justificatifs par dépense.")
        self._poser_piece(membre, depense, flux, nom, type_mime)
        db.commit()
        db.refresh(note)
        self._ranger(db, membre, note)
        return note

    # --- Preuve d'un virement (§7 quinquies) : pas une dépense, un paiement ---

    def _preuve_de_virement(self, db: Session, membre: Membre, lu: dict, fichier: tuple[bytes, str, str]) -> Preuve:
        """La capture du mail de la banque (« ordre de virement », « virement
        exécuté ») est rapprochée de la pièce qu'elle paie : même montant,
        de préférence le nom du bénéficiaire ou le motif ; la preuve devient
        une page de cette pièce, et l'IBAN lu complète le RIB de la personne
        s'il manque. Vers un compte de l'association : virement interne."""
        org = self.annuaire.organisation(db, membre.org_id)
        preuve = Preuve(
            date=lu.get("date"), montant_centimes=lu.get("montant_centimes") or 0,
            beneficiaire=lu.get("beneficiaire"), motif=lu.get("motif"), iban=lu.get("iban"),
        )
        mots_org = set(re.findall(r"[a-z]{3,}", _sans_accents(org.nom)))
        mots_benef = set(re.findall(r"[a-z]{3,}", _sans_accents(preuve.beneficiaire or "")))
        if mots_org and mots_org <= mots_benef:
            preuve.interne = True
            return preuve
        if not preuve.montant_centimes:
            return preuve
        indices = mots_benef | set(re.findall(r"[a-z]{3,}", _sans_accents(preuve.motif or "")))
        candidates = list(db.scalars(
            select(NoteFrais).where(
                NoteFrais.org_id == membre.org_id, NoteFrais.statut != REFUSEE, NoteFrais.don.is_(False)
            ).order_by(NoteFrais.envoyee_le)
        ))
        # Une pièce qui a déjà sa preuve n'est pas celle de ce virement (Delphine De Luca : trois avis de
        # 156 € pour deux factures de 156 €, le troisième était le solde d'une autre facture).
        candidates = [
            n for n in candidates
            if self.total(n) == preuve.montant_centimes and not any(p.is_proof for d in n.depenses for p in d.pieces)
        ]

        def nommee(n: NoteFrais) -> bool:
            noms = set(re.findall(r"[a-z]{3,}", _sans_accents(f"{self.beneficiaire(db, n)} {n.supplier or ''}")))
            return bool(noms & indices)

        # Deux pièces du même nom et du même montant (Boyer 948 € en novembre
        # et en janvier) : celle déjà rattachée à la ligne de ce virement,
        # sinon une pièce sans ligne, la plus proche de la date de la preuve.
        jour = date.fromisoformat(preuve.date) if preuve.date else None

        def meme_ligne(n: NoteFrais) -> bool:
            ligne = self.ports.banque.operation(db, membre.org_id, n.bank_operation_id) if n.bank_operation_id and self.ports.banque else None
            return ligne is not None and jour is not None and abs((ligne.date - jour).days) <= 3

        def rang(n: NoteFrais) -> tuple:
            ecart = abs((min(d.date for d in n.depenses) - jour).days) if jour and n.depenses else 0
            return (not nommee(n), ecart)

        # Une pièce déjà rattachée à une autre ligne n'est pas celle de ce virement.
        candidates = sorted((n for n in candidates if not n.bank_operation_id or meme_ligne(n)), key=rang)
        note = candidates[0] if candidates and (nommee(candidates[0]) or len(candidates) == 1) else None
        if note is None:
            # Aucune pièce : on montre la ligne du compte, s'il l'a déjà, et l'avis y reste (§7 octies).
            preuve.operation = self._ligne_du_compte(db, membre.org_id, preuve, indices)
            if preuve.operation is not None:
                preuve.gardee = self._garder_avis(db, membre, preuve, fichier)
            return preuve
        preuve.note = note
        if note.depenses:
            depense = note.depenses[-1]
            if len(depense.pieces) < PIECES_MAX:
                self._poser_piece(membre, depense, io.BytesIO(fichier[0]), fichier[1], fichier[2], preuve=True)
        self._rib_depuis_preuve(db, membre, note, preuve)
        db.commit()
        db.refresh(note)
        self._ranger(db, membre, note)
        # La banque décide (Seb, 31/10) : la ligne du compte est là, la pièce est payée.
        self._payee_par_la_banque(db, membre, note, nom_sur=nommee(note))
        return preuve

    def _attestation_paie(self, db: Session, membre: Membre, lu: dict, fichier: tuple[bytes, str, str]) -> Preuve:
        """Un certificat d'enregistrement Urssaf (Chèque emploi associatif) ne
        paie rien (Seb, 17/12) : joint comme justificatif au bulletin de salaire
        du même mois (de préférence au nom du salarié), sans montant compté ni
        écriture ; rangé avec lui. Sans bulletin ce mois-là : pas une pièce."""
        preuve = Preuve(date=lu.get("date"), montant_centimes=0, beneficiaire=lu.get("salarie"), motif=None, iban=None,
                        attestation=True)
        jour = date.fromisoformat(lu["date"]) if lu.get("date") else None
        if jour is None:
            return preuve
        bulletins = [
            n for n in db.scalars(select(NoteFrais).where(
                NoteFrais.org_id == membre.org_id, NoteFrais.nature == SALAIRE, NoteFrais.statut != REFUSEE))
            if any((d.date.year, d.date.month) == (jour.year, jour.month) for d in n.depenses)
        ]
        mots = set(re.findall(r"[a-z]{3,}", _sans_accents(lu.get("salarie") or "")))
        bulletins.sort(key=lambda n: not (mots & set(re.findall(r"[a-z]{3,}", _sans_accents(n.supplier or "")))))
        if not bulletins or (len(bulletins) > 1 and not mots & set(re.findall(r"[a-z]{3,}", _sans_accents(bulletins[0].supplier or "")))):
            return preuve
        note = preuve.note = bulletins[0]
        depense = note.depenses[0]
        if len(depense.pieces) < PIECES_MAX:
            self._poser_piece(membre, depense, io.BytesIO(fichier[0]), fichier[1], fichier[2], preuve=True)
        db.commit()
        db.refresh(note)
        self._ranger(db, membre, note)
        return preuve

    # --- L'avis de virement sans facture, gardé sur la transaction (§7 octies, Seb 10/11) ---

    def _garder_avis(self, db: Session, membre: Membre, preuve: Preuve, fichier: tuple[bytes, str, str]) -> bool:
        """Sans facture connue, l'avis ne se perd pas : il reste sur sa
        transaction bancaire (fichier dans Docs › Financier › VIREMENTS SANS
        FACTURE, vignette dans Rapprocher), adopté par la facture quand elle
        arrive (`_adopter_avis`). Une transaction qui porte déjà un avis n'en
        reçoit pas un second ; déjà justifiée sans facture, l'avis va dans
        ACHATS. Un échec de rangement ne bloque rien."""
        operation = preuve.operation
        if self.ports.classeur is None or operation is None:
            return False
        _, su = self._transaction_sans_piece(db, membre, operation.id)
        if su.proof_doc_node_id is not None:
            db.rollback()
            return False
        contenu, nom, type_mime = fichier
        extension = Path(nom or "").suffix.lower() or _EXTENSIONS.get(type_mime, "")
        su.proof_name = nom_propre(
            f"{operation.date.isoformat()} Virement {preuve.beneficiaire or operation.libelle} {montant_court(-operation.montant_centimes)}", 100
        ) + extension
        su.proof_mime = type_mime
        temporaire = self.stockage.ecrire(membre.org_id, "avis", su.proof_name, contenu)
        try:
            ids = self.ports.classeur.classer(
                db, membre, self._chemin_avis(su, operation), [(self._nom_avis(su), self.stockage.chemin(membre.org_id, temporaire))],
                le=operation.date,
            )
        except Exception:
            db.rollback()
            logger.exception("Transaction bancaire %s : avis de virement non rangé", operation.id)
            return False
        finally:
            self.stockage.delete(membre.org_id, temporaire)
        if not ids:
            db.rollback()
            return False
        su.proof_doc_node_id = ids[0]
        db.commit()
        return True

    @staticmethod
    def _chemin_avis(su: OperationReceipt, operation: OperationBancaire) -> list[str]:
        """Où vit l'avis gardé : VIREMENTS SANS FACTURE, ou ACHATS › mois une
        fois la transaction justifiée sans facture (l'avis tient lieu de pièce)."""
        if su.no_receipt_reason:
            return [DOSSIERS[ACHAT], f"{operation.date:%m.%Y}"]
        return [VIREMENTS_SANS_FACTURE]

    @staticmethod
    def _nom_avis(su: OperationReceipt) -> str:
        nom = su.proof_name or "avis"
        if su.no_receipt_reason:
            return f"{Path(nom).stem} - Sans facture{Path(nom).suffix}"
        return nom

    def _deplacer_avis(self, db: Session, membre: Membre, su: OperationReceipt, operation: OperationBancaire) -> None:
        """Justification posée ou retirée : l'avis suit (ACHATS ⇄ VIREMENTS SANS FACTURE)."""
        if su.proof_doc_node_id is None or self.ports.classeur is None:
            return
        try:
            self.ports.classeur.deplacer(db, membre, self._chemin_avis(su, operation), [(su.proof_doc_node_id, self._nom_avis(su))], le=operation.date)
        except Exception:
            db.rollback()
            logger.exception("Transaction bancaire %s : avis de virement non déplacé", operation.id)

    @staticmethod
    def _avis_dict(su: OperationReceipt | None) -> dict | None:
        if su is None or su.proof_doc_node_id is None:
            return None
        return {"nom": su.proof_name, "type_mime": su.proof_mime}

    def fichier_avis(self, db: Session, membre: Membre, operation_id: int) -> tuple[Path, str, str]:
        """(chemin, type, nom) de l'avis gardé sur une transaction bancaire, pour un trésorier."""
        self._exiger_tresorier(membre)
        su = self._sans_facture(db, membre.org_id, operation_id)
        if su is None or su.proof_doc_node_id is None or self.ports.classeur is None:
            raise LookupError("Pas d'avis de virement sur cette transaction bancaire.")
        return self.ports.classeur.contenu(db, membre, su.proof_doc_node_id), su.proof_mime or "application/octet-stream", su.proof_name or ""

    def _adopter_avis(self, db: Session, membre: Membre, note: NoteFrais, operation_id: int) -> None:
        """La facture arrive après l'avis (Seb, 10/11) : rattachée à la
        transaction, elle adopte l'avis gardé, qui devient sa page
        « - Virement » ; la justification « sans facture » s'efface."""
        su = self._sans_facture(db, note.org_id, operation_id)
        if su is None:
            return
        if su.proof_doc_node_id is not None and self.ports.classeur is not None and note.depenses:
            depense = note.depenses[-1]
            if len(depense.pieces) < PIECES_MAX and not any(p.is_proof for d in note.depenses for p in d.pieces):
                try:
                    chemin = self.ports.classeur.contenu(db, membre, su.proof_doc_node_id)
                    with open(chemin, "rb") as flux:
                        self._poser_piece(membre, depense, flux, su.proof_name or "", su.proof_mime or "application/pdf", preuve=True)
                    self.ports.classeur.retirer(db, membre, [], [su.proof_doc_node_id])
                except Exception:
                    db.rollback()
                    logger.exception("Note de frais %s : avis de virement non adopté", note.id)
                    return
                su.proof_doc_node_id = su.proof_name = su.proof_mime = None
        su.no_receipt_reason = None
        if su.requested_person_id is None and su.proof_doc_node_id is None:
            db.delete(su)
        db.commit()
        db.refresh(note)
        self._ranger(db, membre, note)

    def _ligne_du_compte(self, db: Session, org_id: int, preuve: Preuve, indices: set[str]) -> OperationBancaire | None:
        """Le débit du montant de la preuve autour de sa date, de préférence
        au nom du bénéficiaire, pas déjà rattaché à une pièce."""
        if self.ports.banque is None:
            return None
        reference = date.fromisoformat(preuve.date) if preuve.date else date.today()
        prises = self._operations_prises(db, org_id)
        candidates = [o for o in self.ports.banque.debits(db, org_id, preuve.montant_centimes, reference - timedelta(days=3)) if o.id not in prises]
        if not candidates:
            return None
        return min(
            candidates,
            key=lambda o: (not indices & set(re.findall(r"[a-z]{3,}", _sans_accents(o.libelle))), abs((o.date - reference).days)),
        )

    def _rib_depuis_preuve(self, db: Session, membre: Membre, note: NoteFrais, preuve: Preuve) -> None:
        """L'IBAN du bénéficiaire, lu sur la preuve, remplit le RIB de la
        personne (et de la note) s'il manque. Un IBAN mal lu ne bloque rien."""
        if not preuve.iban or note.nature == ACHAT or note.person_id == PERSONNE_A_CHOISIR:
            return
        try:
            iban = normaliser_iban(preuve.iban)
        except ValueError:
            return
        if iban is None:
            return
        if self.rib(db, note.org_id, note.person_id) is None:
            self.definir_rib(db, replace(membre, person_id=note.person_id), titulaire=preuve.beneficiaire, iban=iban, bic=None)
        if not note.rib_iban:
            note.rib_titulaire, note.rib_iban = (preuve.beneficiaire or "")[:120] or None, iban

    def preuve_dict(self, db: Session, membre: Membre, preuve: Preuve) -> dict:
        """Pour l'écran : la pièce payée avec sa `preuve`, ou la preuve seule
        (`id` null : rien trouvé, ou virement interne)."""
        detail = {
            "date": preuve.date, "montant_centimes": preuve.montant_centimes, "beneficiaire": preuve.beneficiaire,
            "motif": preuve.motif, "interne": preuve.interne,
            "operation": preuve.operation and self._operation_dict(preuve.operation), "gardee": preuve.gardee,
        }
        sorte = "attestation" if preuve.attestation else "virement"
        if preuve.note is None:
            return {"id": None, "sorte": sorte, "preuve": detail}
        return {**self.notes_dicts(db, membre, [preuve.note])[0], "sorte": sorte, "preuve": detail}

    def corriger(self, db: Session, membre: Membre, note_id: int, **champs) -> NoteFrais:
        """Vérifier ou compléter ce que la lecture a rempli, tant que ce n'est
        pas payé : la nature proposée (§7 quinquies, tant que c'est à
        valider), la personne, le fournisseur, la dépense. Une note de frais
        envoyée par la personne, elle, se corrige par son auteur (reprendre)."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.nature == FRAIS and note.established_by is None:
            raise ValueError("Une note de frais se corrige par son auteur : refusez-la avec un motif.")
        if note.statut not in (ENVOYEE, VALIDEE):
            raise ValueError("Cette pièce n'est plus modifiable.")
        if champs.get("nature") is not None and champs["nature"] != note.nature:
            if champs["nature"] not in NATURES:
                raise ValueError("Nature inconnue.")
            if note.statut != ENVOYEE:
                raise ValueError("La nature ne change plus une fois la pièce validée.")
            note.nature = champs["nature"]
            if note.nature in SANS_PERSONNE:
                note.person_id = membre.person_id
            elif champs.get("person_id") is None:
                note.person_id = PERSONNE_A_CHOISIR
            else:
                note.person_id = champs["person_id"]
            note.supplier, note.titre = None, ""
            note.rib_titulaire = note.rib_iban = note.rib_bic = None
        if champs.get("nature") is not None or champs.get("person_id") is not None:
            note.suggested_person_id = None  # la trésorière a tranché
        if note.nature not in SANS_PERSONNE and champs.get("person_id") is not None and champs["person_id"] != note.person_id:
            self._personne_de_l_org(db, membre, champs["person_id"])
            note.person_id = champs["person_id"]
            note.supplier = None  # le nom lu a servi
            note.rib_titulaire = note.rib_iban = note.rib_bic = None
        for depense in note.depenses:
            depense.person_id = note.person_id
        if not note.rib_iban:
            self._recopier_rib(db, note)
        if note.nature in SANS_PERSONNE and champs.get("fournisseur") is not None:
            note.supplier = " ".join(champs["fournisseur"].split())[:120] or None
        if note.nature in A_LIGNES and champs.get("lignes"):
            self._poser_lignes(db, note, champs["lignes"], champs.get("jour"), champs.get("description"))
        elif len(note.depenses) == 1:
            depense = note.depenses[0]
            if champs.get("jour") is not None:
                depense.date, depense.date_approximative = champs["jour"], False
            if champs.get("montant_centimes") is not None:
                depense.montant_centimes = champs["montant_centimes"]
            if champs.get("description") is not None:
                depense.description = " ".join(champs["description"].split())[:200]
            if champs.get("categorie_id") is not None:
                depense.categorie_id = self._categorie(db, note.org_id, champs["categorie_id"])
            self._valider_saisie(depense.montant_centimes, depense.date)
        if champs.get("numero_piece"):
            self._poser_numero(db, note, champs["numero_piece"])
        if champs.get("titre"):
            note.titre = " ".join(champs["titre"].split())[:120]
        elif note.depenses:
            note.titre = self._titre(note, note.depenses[0].date)
        db.commit()
        db.refresh(note)
        self._reranger(db, membre, note)
        self._ranger(db, membre, note)
        return note

    def creer_compte_propose(self, db: Session, membre: Membre, depense_id: int) -> NoteFrais:
        """« Créer le compte » (financier.md §8.2 bis) : le compte que la
        lecture a proposé entre au plan comptable et devient le compte de la ligne."""
        self._exiger_tresorier(membre)
        depense = db.get(Depense, depense_id)
        if depense is None or depense.org_id != membre.org_id or depense.note is None:
            raise LookupError("Dépense introuvable.")
        if not depense.suggested_account or self.ports.creer_compte is None:
            raise ValueError("Aucun compte à créer pour cette ligne.")
        numero, _, libelle = depense.suggested_account.partition(" ")
        self.ports.creer_compte(db, membre.org_id, numero, libelle, depense.note.nature == VENTE)
        categorie = next((c for c in self.categories(db, membre.org_id, ventes=depense.note.nature == VENTE) if c.code == numero), None)
        if categorie is None:
            raise ValueError(f"Le compte {numero} n'a pas pu être ajouté.")
        depense.categorie_id, depense.suggested_account = categorie.id, None
        db.commit()
        note = depense.note
        db.refresh(note)
        self._reranger(db, membre, note)
        return note

    def _poser_lignes(
        self, db: Session, note: NoteFrais, lignes: list[tuple], jour: date | None, description: str | None
    ) -> None:
        """Les lignes d'une vente (financier.md §8.12) ou d'un bulletin de salaire (§8.11) : (catégorie, montant)
        dans l'ordre ; la première dépense garde le fichier, celles en trop
        partent, celles qui manquent s'ajoutent."""
        jour = jour or (note.depenses[0].date if note.depenses else date.today())
        description = " ".join((description if description is not None else (note.depenses[0].description if note.depenses else "")).split())[:200]
        existantes = list(note.depenses)
        for rang, (categorie_id, montant, *nom) in enumerate(lignes):
            self._valider_ligne(note.nature, montant, jour)
            depense = existantes[rang] if rang < len(existantes) else None
            if depense is None:
                depense = Depense(org_id=note.org_id, person_id=note.person_id, note_id=note.id, date=jour, montant_centimes=montant)
                db.add(depense)
            # Le nom d'un chèque (remise détaillée, §8.12), sinon la description commune.
            depense.date, depense.montant_centimes = jour, montant
            depense.description = " ".join((nom[0] if nom and nom[0] else description).split())[:200]
            depense.categorie_id = self._categorie(db, note.org_id, categorie_id)
        for depense in existantes[len(lignes):]:
            if depense.pieces:
                raise ValueError("La première ligne porte le fichier : retirez une autre ligne.")
            db.delete(depense)
        db.flush()
        db.refresh(note)

    @staticmethod
    def dossier_vente(note: NoteFrais) -> str:
        """Le sous-dossier de Financier › VENTES d'une vente (Seb, 19/11) : le
        nom du compte de sa première ligne, en majuscules sans accent
        (« 756 Cotisations » → COTISATIONS), créé à la première vente de ce
        compte ; "" sans compte (directement dans VENTES)."""
        premiere = note.depenses[0] if note.depenses else None
        return nom_dossier(premiere.categorie.libelle) if premiere is not None and premiere.categorie else ""

    def _reranger(self, db: Session, membre: Membre, note: NoteFrais) -> None:
        """Après une correction (date, personne, fournisseur, montant) : les
        justificatifs déjà rangés vont dans le dossier et sous le nom qu'ils
        auraient eus, saison comprise. Un échec n'annule pas la correction.
        Une pièce qui vient d'être validée (ou mise « plus tard ») y est rangée
        pour la première fois (`_ranger`, Seb 16/12)."""
        self._ranger(db, membre, note)
        self.renommer_sur_place(db, note)
        chemin = self._chemin_docs(db, note)
        rangees = [(d, p) for d in note.depenses for p in d.pieces if p.doc_node_id and not p.linked]
        if self.ports.classeur is None or chemin is None or not rangees:
            return
        personne = self._nom_personne(db, note)
        try:
            self.ports.classeur.deplacer(
                db, membre, chemin, [(p.doc_node_id, self._nom_dans_docs(note, d, p, personne)) for d, p in rangees],
                le=self._date_docs(note),
            )
        except Exception:
            db.rollback()
            logger.exception("Note de frais %s : justificatifs non déplacés dans les documents", note.id)

    def dernier_import(self, db: Session, membre: Membre) -> dict | None:
        """Le dernier lot de fichiers importés d'un coup (Seb, 1er/11) : son
        numéro, sa date, ses pièces encore À valider ; None s'il n'y en a pas
        ou s'il ne reste rien à annuler."""
        self._exiger_tresorier(membre)
        derniere = db.scalar(
            select(NoteFrais).where(NoteFrais.org_id == membre.org_id, NoteFrais.batch_id.is_not(None))
            .order_by(NoteFrais.envoyee_le.desc(), NoteFrais.id.desc())
        )
        if derniere is None:
            return None
        notes = list(db.scalars(select(NoteFrais).where(NoteFrais.org_id == membre.org_id, NoteFrais.batch_id == derniere.batch_id)))
        a_valider = [n for n in notes if n.statut == ENVOYEE]
        if not a_valider:
            return None
        return {"batch_id": derniere.batch_id, "le": derniere.envoyee_le.date().isoformat(), "a_valider": len(a_valider), "total": len(notes)}

    def annuler_import(self, db: Session, membre: Membre, batch_id: str) -> int:
        """« Annuler cet import » : tout défaire pour les pièces du lot encore
        À valider ; une pièce déjà validée ne bouge pas. Renvoie le nombre."""
        self._exiger_tresorier(membre)
        ids = list(db.scalars(
            select(NoteFrais.id).where(NoteFrais.org_id == membre.org_id, NoteFrais.batch_id == batch_id, NoteFrais.statut == ENVOYEE)
        ))
        for note_id in ids:
            self.supprimer_note(db, membre, note_id)
        return len(ids)

    def repartir_a_zero(self, db: Session, membre: Membre, debut: date, fin: date, operation_ids: Sequence[int] = ()) -> int:
        """« Repartir à zéro sur cette saison » (financier.md §8.7, Seb 10/11) :
        toutes les pièces datées de la période (quel que soit leur état) sont
        défaites comme « Annuler cette pièce » (fichiers à la corbeille, une
        note envoyée par un membre lui revient), les justifications « sans
        facture » des transactions données sont retirées. Rend le nombre de
        pièces défaites. Les numéros de pièce repartent d'eux-mêmes."""
        self._exiger_tresorier(membre)
        notes = [
            n for n in db.scalars(select(NoteFrais).where(NoteFrais.org_id == membre.org_id))
            if debut <= self._date_docs(n) <= fin
        ]
        for note in notes:
            note.bank_operation_id = None  # la banque garde sa transaction, la pièce part
            db.commit()
            self.supprimer_note(db, membre, note.id)
        if operation_ids:
            for receipt in db.scalars(
                select(OperationReceipt).where(OperationReceipt.org_id == membre.org_id, OperationReceipt.bank_operation_id.in_(list(operation_ids)))
            ):
                if receipt.proof_doc_node_id is not None and self.ports.classeur is not None:
                    self.ports.classeur.retirer(db, membre, [], [receipt.proof_doc_node_id])
                db.delete(receipt)
            db.commit()
        return len(notes)

    def relire(self, db: Session, membre: Membre, note_id: int) -> NoteFrais | Preuve:
        """« Relire le fichier » (Seb, 17/12) : une pièce à valider dont la
        lecture a échoué. Échec de nouveau : LectureImpossible, avec la raison
        (plafond du mois, format…). Lue : la pièce est refaite d'après la
        lecture, comme si le fichier venait d'arriver, et l'ancienne défaite."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.statut != ENVOYEE or note.established_by is None:
            raise ValueError("Seule une pièce à valider peut être relue.")
        piece = next((p for d in note.depenses for p in d.pieces if not p.is_proof), None)
        if piece is None:
            raise ValueError("Cette pièce n'a pas de fichier à relire.")
        contenu = self._chemin_piece(db, membre, piece).read_bytes()
        fichier = (contenu, piece.nom, piece.type_mime)
        lu = self.lire_ticket(db, membre, contenu, piece.type_mime, piece.nom)
        nouvelle = self.etablir(db, membre, fichier=fichier, deja_lu=lu, batch_id=note.batch_id)
        nouvelle_id = nouvelle.id if isinstance(nouvelle, NoteFrais) else getattr(nouvelle.note, "id", None)
        if nouvelle_id is not None and self.ports.on_replaced is not None:
            self.ports.on_replaced(db, note.id, nouvelle_id)
        self.supprimer_note(db, membre, note.id)
        return nouvelle

    def supprimer_note(self, db: Session, membre: Membre, note_id: int) -> None:
        """« Annuler cette pièce », tout défaire (Seb, 31/10) : une pièce
        établie par erreur, quel que soit son état, part à la corbeille avec
        ses justificatifs. Une note envoyée par un membre lui revient (ses
        dépenses repassent « À envoyer », il est prévenu). Payée et rattachée
        à une ligne du compte : la détacher d'abord (la banque a décidé)."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.statut == REMBOURSEE and note.bank_operation_id is not None:
            raise ValueError("Cette pièce est payée : détachez-la d'abord de sa transaction bancaire.")
        if self._en_especes(note):
            note = self._annuler_especes(db, membre, note)  # ses lignes de caisse partent avec elle
        if note.nature == FRAIS and note.established_by is None:
            auteur = self._personne_de_l_org(db, membre, note.person_id)
            titre, total = note.titre, self.total(note)
            self._rendre_depenses(db, membre, replace(membre, person_id=auteur.person_id, nom=auteur.nom), note)
            if auteur.notification_id is not None:
                self._notifier(db, auteur.notification_id, "Note de frais annulée", f"« {titre} » ({euros(total)}) : vos dépenses sont de nouveau à envoyer.")
            return
        rangees = [p.doc_node_id for d in note.depenses for p in d.pieces if p.doc_node_id and not p.linked]
        sur_disque = [p.chemin for d in note.depenses for p in d.pieces if p.doc_node_id is None and not p.linked]
        if rangees:
            self._declasser(db, membre, note, rangees)
        for depense in list(note.depenses):
            db.delete(depense)
        db.delete(note)
        db.flush()
        # Its duplicates no longer point to it: the database may give its number to
        # the next piece (Seb 17/12: « Même fichier que la pièce n° 8 » after « Relire »).
        for autre in db.scalars(select(NoteFrais).where(NoteFrais.org_id == membre.org_id, NoteFrais.duplicate_of_id == note_id)):
            autre.duplicate_of_id = self._meme_fichier(db, autre)
        db.commit()
        for chemin in sur_disque:
            self.stockage.delete(membre.org_id, chemin)

    def _personne_de_l_org(self, db: Session, membre: Membre, person_id: int) -> Personne:
        personne = self.annuaire.personnes(db, membre.org_id, {person_id}).get(person_id)
        if personne is None:
            raise LookupError("Personne inconnue dans cette organisation.")
        return personne

    def _reconnaitre_personne(self, db: Session, membre: Membre, texte: str, le: date | None = None) -> Personne | None:
        """Un nom lu sur la pièce (émetteur d'une note d'honoraires, client
        d'une facture, bénéficiaire d'un virement) rapproché d'une fiche, de
        la saison de la pièce (`le`) ou d'aujourd'hui ; en cas de doute, None."""
        texte = _sans_accents(texte or "")
        if not texte.strip():
            return None
        mots = set(re.findall(r"[a-z]+", texte))
        trouvees = [
            p for p in self.annuaire.toutes(db, membre.org_id, le)
            if (noms := [m for m in re.findall(r"[a-z]+", _sans_accents(p.nom)) if len(m) > 1]) and all(m in mots for m in noms)
        ]
        return trouvees[0] if len(trouvees) == 1 else None

    def _personne_proche(self, db: Session, membre: Membre, texte: str, le: date | None = None) -> Personne | None:
        """Le nom lu à une lettre près (« Guest SOPHIE_REICHARD » pour Sophie
        Reichardt) d'une seule personne de l'école : une proposition, que la
        trésorière confirme ou non (Seb, 10/11) ; deux candidates, aucune."""
        mots = [m for m in re.findall(r"[a-z]+", _sans_accents(texte or "")) if len(m) > 3]
        if not mots:
            return None
        proches = [
            p for p in self.annuaire.toutes(db, membre.org_id, le)
            if (noms := [m for m in re.findall(r"[a-z]+", _sans_accents(p.nom)) if len(m) > 1])
            and all(any(n == m or _a_une_lettre_pres(n, m) for m in mots) for n in noms)
        ]
        return proches[0] if len(proches) == 1 else None

    def accepter_personne(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """« Oui, c'est elle » à la revue : la personne proposée devient celle de
        la pièce ; honoraires si c'est un prof qui a émis la facture (la pièce
        attendait « Pour qui ? »), sinon sa note de frais (elle a payé)."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if not note.suggested_person_id:
            raise ValueError("Aucune personne n'est proposée pour cette pièce.")
        personne = self._personne_de_l_org(db, membre, note.suggested_person_id)
        nature = HONORAIRES if note.person_id == PERSONNE_A_CHOISIR and personne.role == "prof" else FRAIS
        return self.corriger(db, membre, note_id, nature=nature, person_id=personne.person_id)

    @staticmethod
    def _titre(note: NoteFrais, jour: date) -> str:
        if note.nature == HONORAIRES:
            return f"Honoraires {MOIS[jour.month - 1]} {jour.year}"
        if note.nature == ACHAT:
            return note.supplier or "Achat"
        if note.nature == VENTE:
            return note.supplier or "Vente"
        if note.nature == SALAIRE:
            return " ".join(f"Salaire {note.supplier or ''} {MOIS[jour.month - 1]} {jour.year}".split())
        if note.established_by is not None:
            return f"Frais {MOIS[jour.month - 1]} {jour.year}"
        return note.titre

    def _recopier_rib(self, db: Session, note: NoteFrais) -> None:
        """Le RIB à payer, s'il est connu : celui de la personne (honoraires),
        ou celui du dernier achat chez ce fournisseur."""
        if note.rib_iban or note.don or note.nature == VENTE:
            return
        if note.nature in (ACHAT, SALAIRE):
            if not note.supplier:
                return
            precedent = db.scalars(
                select(NoteFrais).where(
                    NoteFrais.org_id == note.org_id, NoteFrais.nature == ACHAT, NoteFrais.supplier == note.supplier,
                    NoteFrais.rib_iban.is_not(None),
                ).order_by(NoteFrais.id.desc())
            ).first()
            if precedent is not None:
                note.rib_titulaire, note.rib_iban, note.rib_bic = precedent.rib_titulaire, precedent.rib_iban, precedent.rib_bic
            return
        rib = self.rib(db, note.org_id, note.person_id)
        if rib is not None:
            note.rib_titulaire, note.rib_iban, note.rib_bic = rib.titulaire, rib.iban, rib.bic

    def _poser_piece(
        self, membre: Membre, depense: Depense, flux: BinaryIO, nom: str, type_mime: str, nom_personne: str = "",
        preuve: bool = False,
    ) -> None:
        """Le fichier attend sur le disque d'être rangé dans Docs (_ranger).
        `nom_personne` nomme le dossier de la personne s'il n'existe pas encore ;
        `preuve` : l'avis du virement qui paie la pièce, pas une facture."""
        extension = Path(nom or "").suffix.lower() or _EXTENSIONS.get(type_mime, "")
        nom_fichier = f"{depense.date.isoformat()} {depense.description or 'ticket'} {depense.id}-{len(depense.pieces) + 1}{extension}"
        dossier = self.stockage.dossier_depenses(membre.org_id, depense.person_id, nom_personne)
        contenu = flux.read()
        chemin, taille = self.stockage.put(membre.org_id, dossier, nom_fichier, io.BytesIO(contenu))
        depense.pieces.append(PieceJustificative(
            chemin=chemin, type_mime=type_mime, nom=(nom or "")[:200], taille=taille, ordre=len(depense.pieces),
            sha256=hashlib.sha256(contenu).hexdigest(), is_proof=preuve,
        ))

    def _meme_fichier(self, db: Session, note: NoteFrais) -> int | None:
        """La première autre pièce (pas refusée) qui porte un fichier au même
        contenu : la revue le dit, la trésorière tranche (Seb, 10/11 : onze
        doublons dans le classeur 2024-25 de la trésorière)."""
        empreintes = {p.sha256 for d in note.depenses for p in d.pieces if p.sha256}
        if not empreintes:
            return None
        return db.scalar(
            select(NoteFrais.id)
            .join(Depense, Depense.note_id == NoteFrais.id)
            .join(PieceJustificative, PieceJustificative.depense_id == Depense.id)
            .where(
                NoteFrais.org_id == note.org_id, NoteFrais.id != note.id, NoteFrais.statut != REFUSEE,
                PieceJustificative.sha256.in_(empreintes),
            )
            .order_by(NoteFrais.id)
            .limit(1)
        )

    # --- Rangement dans Docs (§7 bis, financier.md §8.3 bis) ---

    # --- Emplacement des pièces manuelles (financier.md §8.13) ---

    def _saisons(self, db: Session, org_id: int) -> list[Saison]:
        return sorted(self.ports.saisons(db, org_id), key=lambda x: x.debut) if self.ports.saisons else []

    @staticmethod
    def _saison_du(saisons: list[Saison], jour: date | None) -> int | None:
        """The season that holds this day, else the current one (holds today, else the last)."""
        for quand in (jour, date.today()):
            if quand is not None:
                trouvee = next((x.id for x in reversed(saisons) if x.debut <= quand <= x.fin), None)
                if trouvee is not None:
                    return trouvee
        return saisons[-1].id if saisons else None

    @staticmethod
    def _herite(saisons: list[Saison], places: dict, saison_id: int | None) -> StoragePlace | None:
        """The place of this season, else of the closest earlier season that
        has one (a new season keeps the last setting), else the one set
        without a season (host without seasons)."""
        ordre = [x.id for x in saisons]
        avant = ordre[: ordre.index(saison_id) + 1] if saison_id in ordre else []
        for sid in reversed(avant):
            if sid in places:
                return places[sid]
        return places.get(None)

    def _places(self, db: Session, org_id: int, nature: str) -> dict:
        return {p.season_id: p for p in db.scalars(select(StoragePlace).where(
            StoragePlace.org_id == org_id, StoragePlace.nature == nature))}

    def _place(self, db: Session, org_id: int, nature: str, jour: date | None = None) -> StoragePlace | None:
        saisons = self._saisons(db, org_id)
        saison = self._saison_du(saisons, jour)
        places = self._places(db, org_id, nature)
        if places:
            return self._herite(saisons, places, saison)
        return self._voisin_des_achats(saisons, self._places(db, org_id, ACHAT), saison, nature)

    def _voisin_des_achats(self, saisons, places_achat: dict, saison, nature: str) -> StoragePlace | None:
        """A nature with no place of its own follows the proposed rangement
        when purchases use it (Seb 17/12): its folder next to ACHATS, in the
        same FINANCIER (a rangement made before every nature had a place).
        Not saved: what the treasurer sets herself comes first."""
        achat = self._herite(saisons, places_achat, saison) if places_achat else None
        suffixe = f"/{FINANCIER_FOLDER}/{PROPOSED_PLACES[ACHAT]}"
        if achat is None or achat.target_kind != "drive" or not achat.path.endswith(suffixe) or nature not in PROPOSED_PLACES:
            return None
        chemin = f"{achat.path[: -len(PROPOSED_PLACES[ACHAT])]}{PROPOSED_PLACES[nature]}"
        return StoragePlace(
            org_id=achat.org_id, nature=nature, season_id=achat.season_id, target_kind="drive",
            drive_id=achat.drive_id, path=chemin, by_month=False,
        )

    @staticmethod
    def _valeur(nature: str, place: StoragePlace | None) -> tuple:
        if place is None:
            return ("docs", None, DOSSIERS[nature].lower(), True)
        return (place.target_kind, place.drive_id, place.path.lower(), place.by_month)

    @classmethod
    def _emplacement_dict(cls, nature: str, place: StoragePlace | None) -> dict:
        if place is None:
            return {"nature": nature, "kind": "docs", "drive_id": None, "path": DOSSIERS[nature], "by_month": True, "default": True}
        return {
            "nature": nature, "kind": place.target_kind, "drive_id": place.drive_id, "path": place.path,
            "by_month": place.by_month, "default": cls._valeur(nature, place) == cls._valeur(nature, None),
        }

    def emplacements(self, db: Session, membre: Membre, season_id: int | None = None) -> dict:
        """Where each nature's files go in this season (the current one by
        default); today's folders when nothing is set."""
        self._exiger_tresorier(membre)
        saisons = self._saisons(db, membre.org_id)
        if season_id not in {x.id for x in saisons}:
            season_id = self._saison_du(saisons, None)
        return {
            "seasons": [{"id": x.id, "name": x.nom} for x in reversed(saisons)],
            "season_id": season_id,
            "places": [
                self._emplacement_dict(n, self._herite(saisons, places, season_id) if (places := self._places(db, membre.org_id, n))
                                       else self._voisin_des_achats(saisons, self._places(db, membre.org_id, ACHAT), season_id, n))
                for n in NATURES_RANGEES
                if n != SALAIRE or self.paie_active(db, membre.org_id)  # Paie: only a club with employees
            ],
        }

    def regler_emplacement(
        self, db: Session, membre: Membre, nature: str, kind: str, drive_id: int | None, path: str, by_month: bool = True,
        season_id: int | None = None,
    ) -> dict:
        """Sets one nature's place for one season (and the seasons after it
        that have none). The same as what the season would inherit = no row.
        Files already put somewhere stay there."""
        self._exiger_tresorier(membre)
        if nature not in NATURES_RANGEES:
            raise ValueError("Nature inconnue.")
        if kind not in ("docs", "drive"):
            raise ValueError("Choisissez Docs ou un drive.")
        if kind == "drive" and (drive_id is None or self.ports.deposer is None):
            raise ValueError("Choisissez un drive du club.")
        dossiers = [p.strip() for p in (path or "").split("/") if p.strip()]
        if not dossiers:
            raise ValueError("Choisissez un dossier.")
        saisons = self._saisons(db, membre.org_id)
        if season_id is None:
            season_id = self._saison_du(saisons, None)
        elif season_id not in {x.id for x in saisons}:
            raise ValueError("Saison inconnue.")
        by_month = bool(by_month) if nature == ACHAT else True
        places = self._places(db, membre.org_id, nature)
        place = places.pop(season_id, None)
        herite = self._herite(saisons, places, season_id)
        voulu = (kind, drive_id if kind == "drive" else None, "/".join(dossiers).lower(), by_month)
        if voulu == self._valeur(nature, herite):
            if place is not None:
                db.delete(place)
            db.commit()
            return self._emplacement_dict(nature, herite)
        if place is None:
            place = StoragePlace(org_id=membre.org_id, nature=nature, season_id=season_id)
            db.add(place)
        place.target_kind, place.drive_id = kind, drive_id if kind == "drive" else None
        place.path, place.by_month, place.updated_at = "/".join(dossiers), by_month, _maintenant()
        db.commit()
        return self._emplacement_dict(nature, place)

    def creer_rangement(
        self, db: Session, membre: Membre, drive_id: int, base: str, season_id: int | None = None, by_month: bool = False,
        create_base: bool = False, with_fees: bool = False,
    ) -> dict:
        """« Utiliser le rangement proposé » (financier.md §8.15, Seb 11/12) :
        crée sur le drive, sous `base` › saison › FINANCIER, les dossiers du
        rangement proposé, et y envoie les factures d'achat et les ventes
        saisies avec « + » pour cette saison et les suivantes (le dossier de
        la saison suit la date de la pièce). Rien n'est déplacé."""
        self._exiger_tresorier(membre)
        if self.ports.creer_dossiers is None or self.ports.deposer is None:
            raise ValueError("Connectez d'abord un drive du club.")
        saisons = self._saisons(db, membre.org_id)
        if season_id is None:
            season_id = self._saison_du(saisons, None)
        saison = next((x for x in saisons if x.id == season_id), None)
        if saison is None:
            raise ValueError("Saison inconnue.")
        depart = [p.strip() for p in (base or "").split("/") if p.strip()]
        if any(SEASON_MARK in p for p in depart):
            raise ValueError("Le dossier de départ ne peut pas contenir d'accolades.")
        racine = "/".join([*depart, saison.nom, FINANCIER_FOLDER])
        # Un seul A TRAITER pour toutes les saisons, au-dessus d'elles (Seb, 17/12).
        proposes = [*PROPOSED_FOLDERS[:-1], *([FEES_FOLDER] if with_fees else []), PROPOSED_FOLDERS[-1]]
        dossiers = ["/".join([*depart, A_TRAITER]), *(f"{racine}/{d}" for d in proposes)]
        try:
            self.ports.creer_dossiers(db, membre.org_id, drive_id, dossiers, create_base)
        except (ValueError, LookupError):  # the drive's own answer, already readable
            db.rollback()
            logger.exception("Rangement des pièces : dossiers non créés sur le drive %s", drive_id)
            raise
        except Exception as erreur:
            db.rollback()
            logger.exception("Rangement des pièces : dossiers non créés sur le drive %s", drive_id)
            raise ValueError("Le drive n'a pas répondu : aucun réglage n'a changé.") from erreur
        if self.ports.on_inbox_created is not None:
            self.ports.on_inbox_created(db, membre, drive_id, "/".join([*depart, A_TRAITER]))
        modele = "/".join([*depart, SEASON_MARK, FINANCIER_FOLDER])
        self.regler_emplacement(db, membre, ACHAT, "drive", drive_id, f"{modele}/ACHATS", by_month, season_id)
        self.regler_emplacement(db, membre, VENTE, "drive", drive_id, f"{modele}/VENTES", True, season_id)
        for nature in (SALAIRE, HONORAIRES, FRAIS):
            dossier = FEES_FOLDER if nature == HONORAIRES and with_fees else PROPOSED_PLACES[nature]
            self.regler_emplacement(db, membre, nature, "drive", drive_id, f"{modele}/{dossier}", False, season_id)
        return {"root": racine, "folders": proposes, **self.emplacements(db, membre, season_id)}

    def dossiers_financier(self, db: Session, membre: Membre, chemin: list[str]) -> list[str]:
        """The folders under Financier › `chemin` (current season), to choose a place in Docs."""
        self._exiger_tresorier(membre)
        if self.ports.classeur is None:
            return []
        return self.ports.classeur.sous_dossiers(db, membre, [c for c in chemin if c])

    def _racine(self, db: Session, note: NoteFrais, defaut: bool = False) -> tuple[list[str], StoragePlace | None]:
        """The Docs folders of the note's nature under Financier, and its place
        (None: today's folders)."""
        place = None if defaut else self._place(db, note.org_id, note.nature, self._date_docs(note))
        if place is not None and place.target_kind == "docs":
            return place.path.split("/"), place
        return [DOSSIERS[note.nature]], place

    def _chemin_docs(self, db: Session, note: NoteFrais, defaut: bool = False) -> list[str] | None:
        """Dossiers sous Financier (Seb, 30/10) : ACHATS › mois de la pièce
        (« 08.2026 ») ; HONORAIRES › PRENOM NOM du prof › la note ; Notes de
        frais › personne › la note, datée de la pièce, pas du jour où on l'a
        établie (Seb, 10/11 : c'est l'usage comptable, et c'est le classeur de la
        trésorière). None : pas encore rangeable (honoraires dont on ne sait pas
        encore pour qui)."""
        if note.deferred_at is not None or (note.statut == REFUSEE and note.established_by is not None):
            return [A_TRAITER]
        racine, place = self._racine(db, note, defaut)
        if note.nature == ACHAT:
            if place is not None and not place.by_month:
                return racine
            return [*racine, f"{self._date_docs(note):%m.%Y}"]
        if note.nature == VENTE:
            dossier = self.dossier_vente(note)
            return [*racine, dossier] if dossier else racine
        if note.nature == SALAIRE:
            if place is not None and not place.by_month:
                return racine
            return [*racine, f"{self._date_docs(note):%m.%Y}"]
        if note.person_id == PERSONNE_A_CHOISIR:
            return None
        personne = self.annuaire.personnes(db, note.org_id, {note.person_id}).get(note.person_id)
        if note.nature == HONORAIRES:
            return [
                *racine,
                nom_dossier(personne.nom if personne else "?"),
                f"{self._date_docs(note).isoformat()} {nom_propre(note.titre)} ({note.id})",
            ]
        return [
            *racine,
            self.stockage.dossier_personne(note.org_id, note.person_id, personne.nom if personne else "?"),
            f"{self._date_docs(note).isoformat()} {nom_propre(note.titre)} ({note.id})",
        ]

    @staticmethod
    def _date_docs(note: NoteFrais) -> date:
        """La date qui choisit la saison où ranger : celle de la pièce (la
        première dépense), pas celle du paiement ; une charge appartient à
        l'exercice de sa facture."""
        return min((d.date for d in note.depenses), default=note.envoyee_le.date())

    def _nom_dans_docs(self, note: NoteFrais, depense: Depense, piece: PieceJustificative, personne: str = "") -> str:
        """Le nom du fichier dans Docs, trié par la date de la pièce (Seb,
        10 novembre 2026, d'après les dossiers de la trésorière) : achat
        « 2025-02-09 Facture Amazon 39,90.jpg », honoraires « 2025-01-31
        Facture Hono Marysa Thomas.pdf », note de frais « 2025-06-12 Ticket Jacques
        Pesenti 54,17.jpg » (un nom par ticket) ; l'avis du virement qui la
        paie : le même nom + « - Virement »."""
        extension = Path(piece.chemin).suffix
        jour = depense.date.isoformat()
        if note.nature == ACHAT:
            base = f"{jour} Facture {note.supplier or 'Achat'} {montant_court(depense.montant_centimes)}"
        elif note.nature == VENTE:
            base = f"{jour} Vente {note.supplier or ''} {montant_court(self.total(note))}"
        elif note.nature == SALAIRE:
            base = f"{jour} Bulletin de salaire {note.supplier or ''}"
        elif note.nature == HONORAIRES:
            base = f"{jour} Facture Hono {personne or note.titre}"
        else:
            base = f"{jour} Ticket {personne} {montant_court(depense.montant_centimes)}"
        if piece.is_proof:
            base += " - Virement"
        return nom_propre(base, 100) + extension

    def renommer_sur_place(self, db: Session, note: NoteFrais) -> None:
        """Un justificatif relié (Importation automatique de pièces, §4) reste
        dans son dossier, renommé au nom de Pièces : le nouveau nom montre que
        le fichier est traité (Seb, 21/11). Refait après une correction. Un
        échec n'empêche rien : le fichier garde son nom."""
        if self.ports.renommer is None:
            return
        personne = None
        for depense in note.depenses:
            for piece in depense.pieces:
                if not piece.linked:
                    continue
                personne = self._nom_personne(db, note) if personne is None else personne
                nom = self._nom_dans_docs(note, depense, piece, personne)
                if nom == piece.nom:
                    continue
                lien = {"doc_node_id": piece.doc_node_id, "drive_id": piece.drive_id, "drive_path": piece.drive_path}
                try:
                    nouveau = self.ports.renommer(db, note.org_id, lien, nom)
                except Exception:
                    db.rollback()
                    logger.exception("Pièce %s : fichier relié non renommé", note.id)
                    continue
                if nouveau is None:
                    continue
                piece.drive_path = nouveau.get("drive_path") or piece.drive_path
                piece.nom = (nouveau.get("name") or nom)[:200]
                db.commit()

    def _nom_personne(self, db: Session, note: NoteFrais) -> str:
        """Le nom de la personne de la note (prof, membre), pour le nom des fichiers."""
        if note.nature in SANS_PERSONNE or note.person_id == PERSONNE_A_CHOISIR:
            return ""
        personne = self.annuaire.personnes(db, note.org_id, {note.person_id}).get(note.person_id)
        return personne.nom if personne else ""

    def _ranger(self, db: Session, membre: Membre, note: NoteFrais) -> None:
        """Range dans Docs les justificatifs de la note encore sur le disque,
        puis les retire du disque : un seul endroit, qui ne bouge plus. Un
        échec n'annule pas l'action : les fichiers restent sur le disque.
        Seb, 16/12 : rien n'est rangé tant que la pièce est À valider ; la
        fiche montre le nom et le dossier proposés, le fichier est renommé et
        rangé à la validation (une pièce mise « plus tard » va dans A TRAITER)."""
        if note.statut == ENVOYEE and note.deferred_at is None:
            return
        classeur = self.ports.classeur
        chemin = self._chemin_docs(db, note)
        a_ranger = [(d, p) for d in note.depenses for p in d.pieces if p.doc_node_id is None and not p.linked]
        if chemin is None or not a_ranger:
            return
        personne = self._nom_personne(db, note)
        if chemin != [A_TRAITER] and self._ranger_sur_drive(db, note, chemin, a_ranger, personne):
            self._filed(db, note)
            return
        a_ranger = [(d, p) for d, p in a_ranger if not p.linked]
        if classeur is None or not a_ranger:
            return
        _, place = self._racine(db, note)
        if place is not None and place.target_kind == "drive":
            chemin = self._chemin_docs(db, note, defaut=True)  # drive unreachable: today's folder in Docs
        fichiers = [(self._nom_dans_docs(note, d, p, personne), self.stockage.chemin(note.org_id, p.chemin)) for d, p in a_ranger]
        try:
            ids = classeur.classer(db, membre, chemin, fichiers, le=self._date_docs(note))
        except Exception:
            db.rollback()
            logger.exception("Note de frais %s : rangement dans les documents impossible", note.id)
            return
        if len(ids) != len(a_ranger):
            return
        anciens = []
        for (_, piece), (nom, _), node_id in zip(a_ranger, fichiers, ids):
            anciens.append(piece.chemin)
            piece.doc_node_id, piece.chemin = node_id, nom
        db.commit()
        for ancien in anciens:
            self.stockage.delete(note.org_id, ancien)
        self._filed(db, note)

    def _filed(self, db: Session, note: NoteFrais) -> None:
        """The files are filed: the auto import removes the originals from its
        source folder (`on_filed`). A failure changes nothing."""
        if self.ports.on_filed is None:
            return
        try:
            self.ports.on_filed(db, note)
        except Exception:
            db.rollback()
            logger.exception("Pièce %s : fichier source non retiré", note.id)

    def _ranger_sur_drive(self, db: Session, note: NoteFrais, chemin: list[str], a_ranger: list, personne: str) -> bool:
        """Puts the files on the club drive chosen for this nature (financier.md
        §8.13): its folder › season › the usual sub-folders. They are then
        linked, like Import auto pièces: the app never moves nor deletes them.
        False: no drive for this nature, or it failed (then Docs)."""
        _, place = self._racine(db, note)
        if place is None or place.target_kind != "drive" or self.ports.deposer is None or place.drive_id is None:
            return False
        sous_dossiers = chemin[len(self._racine(db, note, defaut=True)[0]):]
        deposes = []
        try:
            for d, p in a_ranger:
                nom = self._nom_dans_docs(note, d, p, personne)
                contenu = self.stockage.chemin(note.org_id, p.chemin).read_bytes()
                chemin_drive = self.ports.deposer(
                    db, note.org_id, place.drive_id, place.path, sous_dossiers, nom, contenu, p.type_mime,
                    self._date_docs(note),
                )
                deposes.append((p, nom, chemin_drive))
        except Exception:
            logger.exception("Note de frais %s : dépôt sur le drive impossible, rangée dans Docs", note.id)
            if not deposes:
                return False
        anciens = []
        for piece, nom, chemin_drive in deposes:
            anciens.append(piece.chemin)
            piece.linked, piece.drive_id, piece.drive_path, piece.chemin = True, place.drive_id, chemin_drive, nom
        db.commit()
        for ancien in anciens:
            self.stockage.delete(note.org_id, ancien)
        return len(deposes) == len(a_ranger)

    def _declasser(self, db: Session, membre: Membre, note: NoteFrais, node_ids: list[int]) -> None:
        """Note reprise ou supprimée : son dossier (ou, dans Achats, ses
        fichiers) part à la corbeille des documents."""
        chemin = self._chemin_docs(db, note)
        if self.ports.classeur is None or chemin is None:
            return
        try:
            par_fichier = note.nature in SANS_PERSONNE or chemin == [A_TRAITER]
            self.ports.classeur.retirer(db, membre, chemin, node_ids if par_fichier else (), le=self._date_docs(note))
        except Exception:
            db.rollback()
            logger.exception("Note de frais %s : retrait des documents impossible", note.id)

    def _recapitulatif(self, db: Session, membre: Membre, note: NoteFrais) -> bytes | None:
        """Le PDF récapitulatif de la note. Un échec ne bloque rien."""
        try:
            ids = {note.person_id} | {i for i in (note.traitee_par, note.remboursee_par) if i}
            personnes = self.annuaire.personnes(db, note.org_id, ids - {PERSONNE_A_CHOISIR})
            nom = lambda i: personnes[i].nom if i in personnes else None  # noqa: E731
            pieces = {
                d.id: [recapitulatif.Piece(p.nom or Path(p.chemin).name, self._chemin_piece(db, membre, p), p.type_mime) for p in d.pieces]
                for d in note.depenses
            }
            return recapitulatif.generer(
                organisation=self.annuaire.organisation(db, note.org_id).nom,
                note=note,
                auteur=(note.supplier if note.nature == ACHAT else nom(note.person_id)) or "?",
                traitee_par=nom(note.traitee_par) if note.traitee_par else None,
                remboursee_par=nom(note.remboursee_par) if note.remboursee_par else None,
                statut=self.libelle_statut(note),
                pieces_par_depense=pieces,
            )
        except Exception:
            logger.exception("Note de frais %s : récapitulatif PDF impossible", note.id)
            return None

    def refuser(self, db: Session, membre: Membre, note_id: int, motif: str) -> NoteFrais:
        self._exiger_tresorier(membre)
        motif = (motif or "").strip()
        if not motif:
            raise ValueError("Indiquez pourquoi la note est refusée.")
        note = self._note(db, membre.org_id, note_id)
        if note.statut != ENVOYEE:
            raise ValueError("Cette note n'est plus à valider.")
        note.statut, note.motif_refus = REFUSEE, motif[:2000]
        note.traitee_le, note.traitee_par, note.deferred_at = _maintenant(), membre.person_id, None
        db.commit()
        db.refresh(note)
        self._reranger(db, membre, note)  # pièce établie refusée : Docs › A TRAITER (Seb, 6/11)
        if note.nature == FRAIS:
            self._prevenir_auteur(
                db, membre, note, "refusée",
                f"Votre note de frais a été refusée. Motif : {motif}\nVous pouvez la reprendre pour la corriger et la renvoyer.",
            )
        return note

    def rembourser(self, db: Session, membre: Membre, note_ids: list[int]) -> list[NoteFrais]:
        """Payé sans voir l'opération sur le compte (avant les Virements,
        financier.md §8.3 bis ; gardé pour l'assistant et les anciens écrans)."""
        self._exiger_tresorier(membre)
        notes = [self._note(db, membre.org_id, i) for i in dict.fromkeys(note_ids)]
        if not notes:
            raise ValueError("Cochez au moins une note.")
        for note in notes:
            if note.statut not in EN_PAIEMENT or note.don:
                raise ValueError(f"« {note.titre} » n'est pas à rembourser.")
        for note in notes:
            note.statut, note.remboursee_le, note.remboursee_par = REMBOURSEE, _maintenant(), membre.person_id
        db.commit()
        for note in notes:
            db.refresh(note)
            self._apres_paiement(db, membre, note)
        return notes

    def _apres_paiement(self, db: Session, membre: Membre, note: NoteFrais, *, prevenir: bool = True) -> None:
        # Pas de PDF récapitulatif rangé dans Docs : on n'y met que les fichiers qu'on nous donne (Seb, 10/11).
        if not prevenir:
            return
        # Celle qui a préparé le virement est prévenue qu'il est passé.
        if note.prepared_by and note.prepared_by != membre.person_id:
            prepare = self.annuaire.personnes(db, note.org_id, {note.prepared_by}).get(note.prepared_by)
            if prepare is not None and prepare.notification_id is not None:
                self._notifier(db, prepare.notification_id, "Payé", f"{self.beneficiaire(db, note)}, {euros(self.total(note))}")
        if note.nature == HONORAIRES and note.person_id != PERSONNE_A_CHOISIR:
            prof = self.annuaire.personnes(db, note.org_id, {note.person_id}).get(note.person_id)
            if prof is not None and prof.notification_id is not None:
                self._notifier(db, prof.notification_id, "Honoraires payés", f"« {note.titre} » : {euros(self.total(note))} par virement.")
            elif prof is not None and externals.is_external(prof.person_id) and prof.emails:
                # Un extérieur n'a pas l'appli : un mail.
                org = self.annuaire.organisation(db, note.org_id)
                self._mail(
                    db, note.org_id, list(prof.emails), f"Honoraires payés : {note.titre}",
                    f"Bonjour {prof.nom},\n\n« {note.titre} » : {euros(self.total(note))} par virement.\n\n{org.nom}",
                    org.email_tresorier or org.email_contact,
                )
        if note.nature == FRAIS:
            self._prevenir_auteur(
                db, membre, note, "remboursée",
                f"Votre note de frais a été remboursée : {euros(self.total(note))} par virement.",
            )

    # --- Virements (financier.md §8.3 bis) : l'appli ne paie pas, elle aide ---

    def payeurs(self, db: Session, membre: Membre) -> list[Personne]:
        """Réglage « Qui paie » ; personne de choisi : les trésoriers."""
        self._exiger_tresorier(membre)
        ids = set(db.scalars(select(Payer.person_id).where(Payer.org_id == membre.org_id)))
        if not ids:
            return self.annuaire.tresoriers(db, membre.org_id)
        return sorted(self.annuaire.personnes(db, membre.org_id, ids).values(), key=lambda p: p.nom.casefold())

    def definir_payeurs(self, db: Session, membre: Membre, person_ids: list[int]) -> list[Personne]:
        self._exiger_tresorier(membre)
        ids = set(person_ids)
        connues = self.annuaire.personnes(db, membre.org_id, ids)
        if ids - connues.keys():
            raise LookupError("Personne inconnue dans cette organisation.")
        for ancien in db.scalars(select(Payer).where(Payer.org_id == membre.org_id)):
            db.delete(ancien)
        for person_id in ids:
            db.add(Payer(org_id=membre.org_id, person_id=person_id))
        db.commit()
        return self.payeurs(db, membre)

    def definir_rib_note(self, db: Session, membre: Membre, note_id: int, *, titulaire: str | None, iban: str | None, bic: str | None) -> NoteFrais:
        """RIB à payer, saisi ou corrigé par un trésorier ; celui d'une personne
        est aussi gardé sur sa fiche (Profil › Mon RIB)."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.don or note.statut not in (ENVOYEE, VALIDEE, PREPAREE):
            raise ValueError("Ce virement n'est plus à préparer.")
        iban = normaliser_iban(iban)
        if iban is None:
            raise ValueError("Indiquez l'IBAN.")
        note.rib_iban, note.rib_bic = iban, normaliser_bic(bic)
        note.rib_titulaire = " ".join((titulaire or "").split())[:120] or None
        if note.nature != ACHAT and note.person_id != PERSONNE_A_CHOISIR:
            personne = self._personne_de_l_org(db, membre, note.person_id)
            self.definir_rib(
                db, replace(membre, person_id=personne.person_id, nom=personne.nom),
                titulaire=note.rib_titulaire, iban=iban, bic=note.rib_bic,
            )
        db.commit()
        db.refresh(note)
        return note

    def _a_virer(self, db: Session, membre: Membre, note_id: int, etats: tuple[str, ...]) -> NoteFrais:
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.don or note.statut not in etats:
            raise ValueError("Ce virement n'est pas à faire.")
        if not note.rib_iban:
            raise ValueError("Il manque le RIB.")
        return note

    def preparer(self, db: Session, membre: Membre, note_id: int, payeur_id: int) -> NoteFrais:
        """« Faire payer par … » : prévenue par une notification qui ouvre
        l'aide au virement."""
        note = self._a_virer(db, membre, note_id, (VALIDEE, PREPAREE))
        payeur = next((p for p in self.payeurs(db, membre) if p.person_id == payeur_id), None)
        if payeur is None:
            raise ValueError("Cette personne n'est pas dans « Qui paie ».")
        note.statut, note.prepared_at, note.prepared_by, note.payer_id = PREPAREE, _maintenant(), membre.person_id, payeur_id
        db.commit()
        db.refresh(note)
        if payeur_id != membre.person_id and payeur.notification_id is not None:
            self._notifier(db, payeur.notification_id, "Virement à faire", f"{self.beneficiaire(db, note)}, {euros(self.total(note))}")
        return note

    def virement_fait(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """« J'ai fait le virement » : Envoyé, jusqu'à ce qu'on le voie sur le compte."""
        note = self._a_virer(db, membre, note_id, (VALIDEE, PREPAREE))
        note.statut, note.transfer_sent_at, note.transfer_sent_by = VIREE, _maintenant(), membre.person_id
        db.commit()
        db.refresh(note)
        return note

    def beneficiaire(self, db: Session, note: NoteFrais) -> str:
        if note.rib_titulaire:
            return note.rib_titulaire
        if note.nature in SANS_PERSONNE:
            return note.supplier or ("Fournisseur" if note.nature == ACHAT else "")
        personne = self.annuaire.personnes(db, note.org_id, {note.person_id}).get(note.person_id)
        return personne.nom if personne else "?"

    def libelle_virement(self, db: Session, note: NoteFrais) -> str:
        """Libellé proposé dans l'aide au virement (« Contretemps honoraires oct 2026 »)."""
        org = self.annuaire.organisation(db, note.org_id).nom
        jour = note.depenses[0].date if note.depenses else note.envoyee_le.date()
        mois = f"{MOIS_COURTS[jour.month - 1]} {jour.year}"
        quoi = {FRAIS: "note de frais", HONORAIRES: "honoraires", ACHAT: f"facture {note.supplier or ''}".strip()}[note.nature]
        # Sans accents : le libellé d'un virement SEPA n'en prend pas partout.
        texte = "".join(c for c in unicodedata.normalize("NFD", f"{org} {quoi} {mois}") if not unicodedata.combining(c))
        return " ".join(texte.split())[:140]

    def virements(self, db: Session, membre: Membre) -> list[dict]:
        """Puce Virements : à payer, préparés, envoyés, et payés depuis moins
        de 60 jours ; toutes natures."""
        self._exiger_tresorier(membre)
        depuis = _maintenant() - timedelta(days=60)
        notes = list(db.scalars(
            select(NoteFrais).where(
                NoteFrais.org_id == membre.org_id, NoteFrais.don.is_(False), NoteFrais.nature != VENTE,
                # Une pièce « déjà payée » (§7 septies) n'est pas à payer : elle attend dans Rapprocher.
                (NoteFrais.statut.in_(EN_PAIEMENT) & NoteFrais.paid_unmatched_at.is_(None))
                | ((NoteFrais.statut == REMBOURSEE) & (NoteFrais.remboursee_le >= depuis)),
            ).order_by(NoteFrais.traitee_le, NoteFrais.id)
        ))
        resultat = self.notes_dicts(db, membre, notes)
        for note, ligne in zip(notes, resultat):
            ligne["beneficiaire"] = self.beneficiaire(db, note)
            ligne["libelle_virement"] = self.libelle_virement(db, note)
        return resultat

    # --- Vu sur le compte (financier.md §8.3 bis, rapprochement) ---

    def _operations_prises(self, db: Session, org_id: int) -> set[int]:
        return set(db.scalars(
            select(NoteFrais.bank_operation_id).where(NoteFrais.org_id == org_id, NoteFrais.bank_operation_id.is_not(None))
        ))

    def paiement_propose(self, db: Session, note: NoteFrais, prises: set[int]) -> OperationBancaire | None:
        """Le débit du même montant, après l'envoi du virement (ou autour de la
        date de la dépense : achat payé par carte, virement fait avant la
        facture), de préférence au nom du bénéficiaire. Proposé, jamais
        rattaché sans confirmation."""
        banque, total = self.ports.banque, self.total(note)
        if banque is None or total <= 0 or note.don or note.statut not in (ENVOYEE,) + EN_PAIEMENT:
            return None
        if note.nature == VENTE:
            # L'encaissement (financier.md §8.12) : un crédit du même montant, à date proche.
            reference = min((d.date for d in note.depenses), default=note.envoyee_le.date())
            candidates = [o for o in banque.credits(db, note.org_id, total, reference - timedelta(days=15)) if o.id not in prises]
            if not candidates:
                return None
            return min(candidates, key=lambda o: (not self._au_nom_de(db, note, o), abs((o.date - reference).days)))
        if note.statut == VIREE and note.transfer_sent_at is not None:
            reference = note.transfer_sent_at.date()
            depuis = reference - timedelta(days=3)
        else:
            reference = min((d.date for d in note.depenses), default=note.envoyee_le.date())
            depuis = reference - timedelta(days=45)
        candidates = [o for o in banque.debits(db, note.org_id, total, depuis) if o.id not in prises]
        if not candidates:
            return None
        return min(candidates, key=lambda o: (not self._au_nom_de(db, note, o), abs((o.date - reference).days)))

    def paiements_possibles(self, db: Session, note: NoteFrais, prises: set[int]) -> list[dict]:
        """Aucune ligne du montant exact (Seb, 1er/11) : les débits au nom de
        la personne (ou du fournisseur) pas encore rattachés, avec l'écart ;
        et si la ligne fait la somme de cette pièce et d'autres pièces de la
        même personne encore à payer, ces pièces (« paie aussi »). Jamais
        rattaché sans « C'est ce paiement »."""
        banque, total = self.ports.banque, self.total(note)
        if banque is None or total <= 0 or note.don or note.statut not in (ENVOYEE,) + EN_PAIEMENT:
            return []
        reference = min((d.date for d in note.depenses), default=note.envoyee_le.date())
        if note.nature == VENTE:
            # Un crédit au même nom, à un autre montant : l'écart est montré, jamais corrigé (§8.12).
            credits = [
                o for o in banque.tous_credits(db, note.org_id, reference - timedelta(days=15))
                if o.id not in prises and o.montant_centimes != total and self._au_nom_de(db, note, o)
            ]
            return [
                {"operation": self._operation_dict(o), "ecart_centimes": o.montant_centimes - total, "aussi": []}
                for o in sorted(credits, key=lambda o: (abs(o.montant_centimes - total), abs((o.date - reference).days)))[:3]
            ]
        candidates = [
            o for o in banque.tous_debits(db, note.org_id, reference - timedelta(days=45))
            if o.id not in prises and -o.montant_centimes != total and self._au_nom_de(db, note, o)
        ]
        if not candidates:
            return []
        autres = [
            n for n in db.scalars(
                select(NoteFrais).where(
                    NoteFrais.org_id == note.org_id, NoteFrais.id != note.id, NoteFrais.bank_operation_id.is_(None),
                    NoteFrais.statut.in_((ENVOYEE,) + EN_PAIEMENT), NoteFrais.don.is_(False),
                )
            )
            if n.nature == note.nature and (n.person_id == note.person_id if note.nature != ACHAT else n.supplier == note.supplier)
        ]
        resultat = []
        for operation in sorted(candidates, key=lambda o: (abs(-o.montant_centimes - total), abs((o.date - reference).days)))[:3]:
            ecart = -operation.montant_centimes - total
            aussi = self._completent(autres, ecart) if ecart > 0 else []
            resultat.append({
                "operation": self._operation_dict(operation), "ecart_centimes": ecart,
                "aussi": [{"id": n.id, "titre": n.titre, "total_centimes": self.total(n)} for n in aussi],
            })
        return resultat

    def _completent(self, notes: list[NoteFrais], ecart: int) -> list[NoteFrais]:
        """Les pièces (une, sinon deux) dont le total fait exactement l'écart."""
        totaux = [(n, self.total(n)) for n in notes if self.total(n) > 0]
        for n, t in totaux:
            if t == ecart:
                return [n]
        for i, (a, ta) in enumerate(totaux):
            for b, tb in totaux[i + 1:]:
                if ta + tb == ecart:
                    return [a, b]
        return []

    def _au_nom_de(self, db: Session, note: NoteFrais, operation: OperationBancaire) -> bool:
        """Le libellé de la ligne du compte porte le nom du bénéficiaire (ou du
        fournisseur), ou le numéro de la facture ou de la pièce (Seb, 20/11)."""
        noms = set(re.findall(r"[a-z]{3,}", _sans_accents(f"{self.beneficiaire(db, note)} {note.supplier or ''}")))
        if noms & set(re.findall(r"[a-z]{3,}", _sans_accents(operation.libelle))):
            return True
        libelle = re.sub(r"[^a-z0-9]", "", _sans_accents(operation.libelle))
        references = [re.sub(r"[^a-z0-9]", "", _sans_accents(r or "")) for r in (note.invoice_number, note.piece_number)]
        # Un vrai numéro : un chiffre, et une lettre ou au moins 6 chiffres (« 2025 » seul ne suffit pas).
        return any(
            r in libelle for r in references
            if re.search(r"\d", r) and (re.search(r"[a-z]", r) and len(r) >= 4 or len(r) >= 6)
        )

    def _payee_par_la_banque(self, db: Session, membre: Membre, note: NoteFrais, *, nom_sur: bool = False) -> bool:
        """« La banque décide » (Seb, 31/10) : une ligne du compte du même
        montant **et** au même nom (ou une preuve de virement qui le porte,
        `nom_sur`) est rattachée à la pièce sans rien demander ; le montant
        seul reste une proposition (« C'est payé »). Chaque pièce garde la
        validation d'un trésorier (Seb, 31/10 soir) : une pièce À valider
        reste À valider, ligne rattachée, et passe Payé quand il la valide ;
        une pièce déjà validée (envoyée par un membre, virement fait) passe Payé."""
        if note.statut not in (ENVOYEE,) + EN_PAIEMENT or note.don or note.bank_operation_id is not None:
            return False
        if note.nature == VENTE:
            return False  # une vente n'est rattachée que d'un toucher (financier.md §8.12)
        if any(d.montant_centimes <= 0 for d in note.depenses):
            return False
        operation = self.paiement_propose(db, note, self._operations_prises(db, membre.org_id))
        if operation is None or not (nom_sur or self._au_nom_de(db, note, operation)):
            return False
        if self.ports.banque.cloturee(db, note.org_id, operation.date):
            return False
        # Transaction déjà justifiée sans facture, ou qui porte un avis : l'appli propose, la trésorière dit « c'est elle » (Seb, 10/11).
        if self._operation_sans_facture_dict(db, note.org_id, operation)["sans_facture"] is not None:
            return False
        if note.statut == ENVOYEE:
            note.bank_operation_id = operation.id
            db.commit()
            return True
        self._rattacher(db, membre, note, operation.id, prevenir=True)
        return True

    def _rattacher(self, db: Session, membre: Membre, note: NoteFrais, operation_id: int, *, prevenir: bool) -> None:
        if note.statut == ENVOYEE:
            note.traitee_le, note.traitee_par = _maintenant(), membre.person_id
        self._numeroter(db, note)
        note.statut, note.remboursee_le, note.remboursee_par = REMBOURSEE, _maintenant(), membre.person_id
        note.bank_operation_id, note.deferred_at, note.paid_unmatched_at = operation_id, None, None
        db.commit()
        db.refresh(note)
        # La pièce donne ses comptes à la ligne de banque (Seb, 20/11 ; vente §8.12, salaire §8.11), sauf si
        # un compte y est déjà confirmé ou si les pièces ne font pas le montant (acompte, écart) : rien n'est écrit.
        self.ports.banque.ventiler(db, note.org_id, operation_id, self._lignes_operation(db, note.org_id, operation_id), membre.person_id)
        self._adopter_avis(db, membre, note, operation_id)
        self._reranger(db, membre, note)
        self._apres_paiement(db, membre, note, prevenir=prevenir)

    def payer(self, db: Session, membre: Membre, note_id: int, operation_id: int, aussi: Sequence[int] = (), *, manuel: bool = False) -> NoteFrais:
        """Confirmer l'opération vue sur le compte : la pièce y est rattachée
        et passe Payé (aussi tout droit depuis À valider : déjà payé). Autre
        montant (Seb, 1er/11) : accepté si la ligne porte le nom de la
        personne, l'écart reste visible ; `aussi` : les autres pièces payées
        par le même virement, rattachées en même temps. `manuel` (lettrage à
        la main, Seb 10/11) : le trésorier a choisi lui-même la transaction,
        n'importe quel débit libre est accepté, l'écart reste à régler."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        notes = [note] + [self._note(db, membre.org_id, i) for i in aussi]
        if any(n.don or n.statut not in (ENVOYEE,) + EN_PAIEMENT for n in notes):
            raise ValueError("Cette pièce n'est pas à payer.")
        operation = self.ports.banque.operation(db, membre.org_id, operation_id) if self.ports.banque else None
        if operation is None:
            raise LookupError("Opération introuvable sur les comptes.")
        if self.ports.banque.cloturee(db, membre.org_id, operation.date):
            raise ValueError("Saison clôturée : cette transaction bancaire est validée, rouvrez la saison (Financier › Bilan › Préparer, étape 7) pour y rattacher une pièce.")
        vente = note.nature == VENTE
        if any((n.nature == VENTE) != vente for n in notes):
            raise ValueError("Une vente ne se rattache pas avec une dépense.")
        if vente and operation.montant_centimes <= 0:
            raise ValueError("Cette transaction bancaire est un débit : elle n'encaisse pas une vente.")
        if not vente and operation.montant_centimes >= 0:
            raise ValueError("Cette transaction bancaire est un crédit : elle ne paie pas une pièce.")
        encaisse = operation.montant_centimes if vente else -operation.montant_centimes
        if not manuel and encaisse != sum(self.total(n) for n in notes) and not self._au_nom_de(db, note, operation):
            raise ValueError("Le montant de l'opération n'est pas celui de la pièce.")
        if operation_id in self._operations_prises(db, membre.org_id):
            raise ValueError("Cette opération est déjà rattachée à une autre pièce.")
        for n in notes:
            deja_payee = n.statut == ENVOYEE
            if deja_payee:
                self._exiger_complete(n)
            # Payée avant d'être dans l'appli (§7 quinquies) : rien à annoncer.
            self._rattacher(db, membre, n, operation_id, prevenir=not deja_payee)
        return note

    def prendre_le_compte(self, db: Session, membre: Membre, note_id: int, code: str) -> NoteFrais:
        """« Garder le compte de la transaction » (Bilan › Préparer, Seb 20/11) :
        la pièce rattachée prend le compte confirmé sur sa ligne de banque,
        même payée, tant que la saison de la ligne n'est pas clôturée."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.nature in A_LIGNES or note.bank_operation_id is None:
            raise ValueError("Cette pièce n'a pas un seul compte.")
        if not self._detachable(db, note):
            raise ValueError("La saison de cette ligne est clôturée.")
        categorie = next((c for c in self.categories(db, membre.org_id) if c.code == code), None)
        if categorie is None:
            raise ValueError("Ce compte n'est pas un compte de dépenses : gardez celui de la pièce.")
        for depense in note.depenses:
            depense.categorie_id = categorie.id
        db.commit()
        db.refresh(note)
        return note

    def revenir(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """« Revenir en arrière » (Seb, 31/10), une étape, trésorier seul :
        Envoyé → À payer, Préparé → À payer, À payer → À valider. Payée et
        rattachée à la ligne du compte : Détacher d'abord ; la banque a décidé."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.statut == VIREE:
            note.statut, note.transfer_sent_at, note.transfer_sent_by = VALIDEE, None, None
        elif note.statut == PREPAREE:
            note.statut, note.prepared_at, note.prepared_by, note.payer_id = VALIDEE, None, None, None
        elif note.statut == VALIDEE:
            note.statut, note.traitee_le, note.traitee_par, note.paid_unmatched_at = ENVOYEE, None, None, None
        elif note.statut == REMBOURSEE:
            raise ValueError("Cette pièce est payée : détachez-la d'abord de sa transaction bancaire.")
        else:
            raise ValueError("Rien à défaire sur cette pièce.")
        db.commit()
        db.refresh(note)
        return note

    def _detachable(self, db: Session, note: NoteFrais) -> bool:
        """Tant que la pièce n'est pas validée, ou que la saison de la ligne n'est pas clôturée."""
        banque = self.ports.banque
        if banque is None or note.bank_operation_id is None:
            return False
        if note.statut == ENVOYEE:
            return True
        operation = banque.operation(db, note.org_id, note.bank_operation_id)
        return operation is not None and not banque.cloturee(db, note.org_id, operation.date)

    def detacher(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """« Pas cette ligne » (§7 quinquies) : la pièce rend la ligne du
        compte et revient là où elle était : À valider si elle y est encore,
        Envoyé si le virement avait été fait, sinon À valider (pièce établie)
        ou À payer. Impossible une fois la saison clôturée : la banque a décidé."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if self._en_especes(note):
            return self._annuler_especes(db, membre, note)
        if note.statut not in (ENVOYEE, REMBOURSEE) or note.bank_operation_id is None:
            raise ValueError("Cette pièce n'est pas rattachée à une transaction bancaire.")
        if not self._detachable(db, note):
            raise ValueError("La saison de cette ligne est clôturée : on ne la détache plus.")
        self.ports.banque.deventiler(db, note.org_id, note.bank_operation_id, self._lignes_operation(db, note.org_id, note.bank_operation_id))
        if note.statut == ENVOYEE:
            pass
        elif note.nature == VENTE:
            note.statut = VALIDEE  # À encaisser
        elif note.transfer_sent_at is not None:
            note.statut = VIREE
        elif note.established_by is not None:
            note.statut, note.traitee_le, note.traitee_par = ENVOYEE, None, None
        else:
            note.statut = VALIDEE
        note.remboursee_le, note.remboursee_par, note.bank_operation_id = None, None, None
        db.commit()
        db.refresh(note)
        return note

    # --- Encaisser une vente (financier.md §8.12) ---

    @staticmethod
    def _lignes_vente(note: NoteFrais) -> list[tuple[str, int]]:
        """(numéro du compte, centimes) par compte, dans l'ordre des lignes ;
        "" sans compte. Les chèques d'une remise sur le même compte s'additionnent."""
        par_compte: dict[str, int] = {}
        for d in note.depenses:
            numero = (d.categorie.code or "") if d.categorie else ""
            par_compte[numero] = par_compte.get(numero, 0) + d.montant_centimes
        return list(par_compte.items())

    def _compte_du_cheque(self, db: Session, org_id: int, nom: str) -> int | None:
        """Le compte d'un chèque d'une remise : celui de la dernière ligne de
        vente au même nom, sinon celui de la dernière vente."""
        requete = (
            select(Depense.categorie_id).join(NoteFrais, Depense.note_id == NoteFrais.id)
            .where(NoteFrais.org_id == org_id, NoteFrais.nature == VENTE, Depense.categorie_id.is_not(None))
            .order_by(Depense.id.desc()).limit(1)
        )
        return db.scalar(requete.where(func.lower(Depense.description) == nom.lower())) or db.scalar(requete)

    @classmethod
    def _lignes_banque(cls, note: NoteFrais) -> list[tuple[str, int]]:
        """Les lignes comme la banque les voit : une vente encaisse (+), une
        dépense sort (-) ; un salaire sort aussi (641 et 645 en moins, 431 en
        plus : la somme fait le débit du net payé)."""
        lignes = cls._lignes_vente(note)
        return lignes if note.nature == VENTE else [(numero, -montant) for numero, montant in lignes]

    def _lignes_operation(self, db: Session, org_id: int, operation_id: int) -> list[tuple[str, int]]:
        """Les comptes de toutes les pièces payées par la même ligne de banque
        (un virement pour deux factures), additionnés par compte."""
        par_compte: dict[str, int] = {}
        for n in db.scalars(select(NoteFrais).where(NoteFrais.org_id == org_id, NoteFrais.bank_operation_id == operation_id)):
            for numero, montant in self._lignes_banque(n):
                par_compte[numero] = par_compte.get(numero, 0) + montant
        return list(par_compte.items())

    @staticmethod
    def _en_especes(note: NoteFrais) -> bool:
        return note.nature == VENTE and note.statut == REMBOURSEE and note.bank_operation_id is None

    def _jour_et_libelle_caisse(self, note: NoteFrais) -> tuple[date, str]:
        # Le numéro de pièce rend le libellé unique : il retrouve les lignes pour les défaire.
        return self._date_docs(note), f"{note.piece_number} {note.supplier or 'Vente'}"

    def encaisser_especes(self, db: Session, membre: Membre, note_id: int) -> NoteFrais:
        """« Encaissée en espèces » : la vente passe Encaissée et entre dans la
        caisse (§8.5), une ligne par compte, au jour de la vente."""
        self._exiger_tresorier(membre)
        note = self._note(db, membre.org_id, note_id)
        if note.nature != VENTE or note.statut not in (ENVOYEE, VALIDEE) or note.bank_operation_id is not None:
            raise ValueError("Cette vente n'est pas à encaisser.")
        self._exiger_complete(note)
        if self.ports.banque is None:
            raise ValueError("Pas de caisse sans le module Financier.")
        if self.ports.banque.cloturee(db, note.org_id, self._date_docs(note)):
            raise ValueError("Saison clôturée : rouvrez-la pour encaisser cette vente.")
        if note.statut == ENVOYEE:
            note.traitee_le, note.traitee_par = _maintenant(), membre.person_id
        self._numeroter(db, note)
        note.statut, note.remboursee_le, note.remboursee_par, note.deferred_at = REMBOURSEE, _maintenant(), membre.person_id, None
        jour, libelle = self._jour_et_libelle_caisse(note)
        self.ports.banque.entrer_en_caisse(db, note.org_id, jour, libelle, self._lignes_vente(note), membre.person_id)
        db.commit()
        db.refresh(note)
        self._reranger(db, membre, note)
        return note

    def _annuler_especes(self, db: Session, membre: Membre, note: NoteFrais) -> NoteFrais:
        jour, libelle = self._jour_et_libelle_caisse(note)
        if self.ports.banque.cloturee(db, note.org_id, jour):
            raise ValueError("La saison de cette vente est clôturée : on ne la détache plus.")
        self.ports.banque.sortir_de_caisse(db, note.org_id, jour, libelle)
        note.statut, note.remboursee_le, note.remboursee_par = VALIDEE, None, None
        db.commit()
        db.refresh(note)
        return note

    def lignes_export(self, db: Session, membre: Membre, debut: date | None, fin: date | None, nature: str = FRAIS) -> list[dict]:
        """Une ligne par dépense des notes de cette nature (§7), pour Excel."""
        self._exiger_tresorier(membre)
        notes = list(db.scalars(
            select(NoteFrais).where(NoteFrais.org_id == membre.org_id, NoteFrais.nature == nature).order_by(NoteFrais.envoyee_le)
        ))
        personnes = self.annuaire.personnes(db, membre.org_id, {n.person_id for n in notes} - {PERSONNE_A_CHOISIR})
        lignes = []
        for note in notes:
            for depense in note.depenses:
                if (debut and depense.date < debut) or (fin and depense.date > fin):
                    continue
                personne = personnes.get(note.person_id)
                lignes.append({
                    "date": depense.date,
                    "personne": (note.supplier or "") if note.nature in SANS_PERSONNE else (personne.nom if personne else ""),
                    "categorie": depense.categorie.libelle if depense.categorie else "",
                    "description": depense.description,
                    "montant": depense.montant_centimes / 100,
                    "justificatif": "oui" if depense.pieces else "non",
                    "note": note.titre,
                    "statut": self.libelle_statut(note),
                    "envoyee_le": note.envoyee_le.date(),
                })
        return lignes

    def rapprochement(self, db: Session, membre: Membre, debut: date, fin: date) -> dict:
        """L'état des pièces de la période face aux lignes du compte (§7
        sexies, Seb 6/11 : la preuve pour le validateur, à tout moment) :
        `rattachees` (payées, avec la ligne qui les paie et l'écart quand la
        ligne ne fait pas le même montant), `sans_paiement` (ce qui attend,
        avec son état), `lignes_sans_piece` (les débits de la période sans
        pièce). Une pièce est de la période par sa date, sinon par celle de
        son paiement."""
        self._exiger_tresorier(membre)
        # Les ventes et leurs crédits aussi (financier.md §8.12) ; une vente encaissée en espèces n'attend rien.
        notes = [n for n in db.scalars(select(NoteFrais).where(
            NoteFrais.org_id == membre.org_id, NoteFrais.statut != REFUSEE,
        )) if not self._en_especes(n)]
        personnes = self.annuaire.personnes(db, membre.org_id, {n.person_id for n in notes} - {PERSONNE_A_CHOISIR})
        banque = self.ports.banque
        lignes = {}
        for note in notes:
            if note.bank_operation_id and banque and note.bank_operation_id not in lignes:
                lignes[note.bank_operation_id] = banque.operation(db, membre.org_id, note.bank_operation_id)
        natures = {FRAIS: "Note de frais", HONORAIRES: "Honoraires", ACHAT: "Achat", VENTE: "Vente"}
        etats = {ENVOYEE: "À valider", VALIDEE: "À payer", PREPAREE: "Préparé", VIREE: "Envoyé", REMBOURSEE: "Payée hors banque"}
        prises = self._operations_prises(db, membre.org_id)

        def jour(note: NoteFrais) -> date:
            return min((d.date for d in note.depenses), default=note.envoyee_le.date())

        def qui(note: NoteFrais) -> str:
            if note.nature in SANS_PERSONNE:
                return note.supplier or ""
            personne = personnes.get(note.person_id)
            return personne.nom if personne else (f"{note.supplier} ?" if note.supplier else "Pour qui ?")

        rattachees, sans_paiement, par_ligne = [], [], {}
        for note in sorted(notes, key=jour):
            ligne = lignes.get(note.bank_operation_id) if note.statut == REMBOURSEE else None
            # Ce qui attend son paiement reste à rapprocher, même d'avant la période (Seb, 10/11).
            dans_periode = jour(note) <= fin if ligne is None else debut <= jour(note) <= fin or debut <= ligne.date <= fin
            if not dans_periode:
                continue
            piece = {
                "id": note.id, "date": jour(note), "nature": natures.get(note.nature, note.nature), "qui": qui(note),
                "montant_centimes": self.total(note), "titre": note.titre, "statut": note.statut, "nature_code": note.nature,
                # Le fichier qu'ouvre le trombone (repères pièce / transaction, Seb 17/12).
                "fichier_id": next((p.id for d in note.depenses for p in d.pieces if not p.is_proof), None),
            }
            if ligne is not None:
                piece["ligne"] = {"id": ligne.id, "date": ligne.date, "libelle": ligne.libelle, "montant_centimes": ligne.montant_centimes, "compte": ligne.compte}
                piece["ecart_centimes"], piece["ecart_regle"] = 0, note.gap_settlement
                par_ligne.setdefault(ligne.id, []).append(piece)
                rattachees.append(piece)
            else:
                piece["etat"] = (
                    "Don" if note.don else "À trancher" if note.deferred_at
                    else "À rapprocher" if note.paid_unmatched_at and note.statut == VALIDEE
                    else "À encaisser" if note.nature == VENTE and note.statut == VALIDEE else etats.get(note.statut, note.statut)
                )
                piece["a_rapprocher"] = bool(note.paid_unmatched_at) and note.statut == VALIDEE
                # La paire que l'appli propose (§7 septies) : même montant (sûre si même nom), sinon même nom avec l'écart.
                proposee = None if note.don else self.paiement_propose(db, note, prises)
                if proposee is not None:
                    piece["paire"] = {
                        "operation": self._operation_sans_facture_dict(db, membre.org_id, proposee), "ecart_centimes": 0, "aussi": [],
                        "sure": self._au_nom_de(db, note, proposee),
                    }
                elif not note.don:
                    possibles = self.paiements_possibles(db, note, prises)
                    if possibles:
                        piece["paire"] = {**possibles[0], "sure": False}
                sans_paiement.append(piece)
        # Une ligne qui ne fait pas le montant de ses pièces : l'écart, sur la première.
        for pieces in par_ligne.values():
            montant = pieces[0]["ligne"]["montant_centimes"]
            ecart = (montant if pieces[0]["nature_code"] == VENTE else -montant) - sum(p["montant_centimes"] for p in pieces)
            pieces[0]["ecart_centimes"] = ecart
        rattachees_ids = {n.bank_operation_id for n in notes if n.bank_operation_id}
        # Ce qu'on sait des transactions sans pièce (§7 octies) : justifiée sans facture, justificatif demandé.
        sues = {r.bank_operation_id: r for r in db.scalars(select(OperationReceipt).where(OperationReceipt.org_id == membre.org_id))}
        demandees = self.annuaire.personnes(db, membre.org_id, {r.requested_person_id for r in sues.values() if r.requested_person_id})
        sans_piece, justifiees = [], []
        for o in (banque.tous_debits(db, membre.org_id, debut) if banque else []):
            if o.date > fin or o.id in rattachees_ids:
                continue
            ligne = {"id": o.id, "date": o.date, "libelle": o.libelle, "montant_centimes": o.montant_centimes, "compte": o.compte}
            su = sues.get(o.id)
            ligne["avis"] = self._avis_dict(su)
            if su is not None and su.no_receipt_reason:
                justifiees.append({**ligne, "raison": su.no_receipt_reason})
                continue
            if su is not None and su.requested_person_id:
                personne = demandees.get(su.requested_person_id)
                ligne["demande"] = {"personne": personne.nom if personne else "?", "le": su.requested_at.date()}
            sans_piece.append(ligne)
        # Les crédits sans vente, dès que l'école saisit des ventes (rien ne change pour les autres).
        credits = []
        if banque and any(n.nature == VENTE for n in notes):
            credits = [
                {"id": o.id, "date": o.date, "libelle": o.libelle, "montant_centimes": o.montant_centimes, "compte": o.compte}
                for o in banque.tous_credits(db, membre.org_id, debut) if o.date <= fin and o.id not in rattachees_ids
            ]
        paires = [p for p in sans_paiement if p.get("paire")]
        sans_paiement = [p for p in sans_paiement if not p.get("paire")]
        return {
            "debut": debut, "fin": fin, "rattachees": rattachees, "paires": paires,
            "sans_paiement": sans_paiement, "lignes_sans_piece": sans_piece, "justifiees": justifiees,
            "credits_sans_vente": credits,
        }

    # --- Transactions bancaires sans pièce (§7 octies, Seb 10/11) ---

    def _transaction_sans_piece(self, db: Session, membre: Membre, operation_id: int) -> tuple[OperationBancaire, OperationReceipt]:
        self._exiger_tresorier(membre)
        operation = self.ports.banque.operation(db, membre.org_id, operation_id) if self.ports.banque else None
        if operation is None:
            raise LookupError("Transaction bancaire inconnue.")
        if operation_id in self._operations_prises(db, membre.org_id):
            raise ValueError("Cette transaction bancaire a déjà sa pièce.")
        su = db.scalar(select(OperationReceipt).where(
            OperationReceipt.org_id == membre.org_id, OperationReceipt.bank_operation_id == operation_id
        ))
        if su is None:
            su = OperationReceipt(org_id=membre.org_id, bank_operation_id=operation_id)
            db.add(su)
        return operation, su

    def justifier_sans_facture(self, db: Session, membre: Membre, operation_id: int, raison: str) -> None:
        """« Justifier sans facture » : la transaction sort des transactions sans
        pièce avec sa raison (frais bancaires, prélèvement SACEM…) ; elle
        n'aura pas de pièce."""
        raison = " ".join(raison.split())
        if not raison:
            raise ValueError("Dites en quelques mots pourquoi il n'y a pas de facture.")
        operation, su = self._transaction_sans_piece(db, membre, operation_id)
        su.no_receipt_reason = raison[:200]
        db.commit()
        self._deplacer_avis(db, membre, su, operation)

    def retirer_justification(self, db: Session, membre: Membre, operation_id: int) -> None:
        """Annule « Justifier sans facture » : la transaction revient dans les sans pièce."""
        operation, su = self._transaction_sans_piece(db, membre, operation_id)
        su.no_receipt_reason = None
        if su.requested_person_id is None and su.proof_doc_node_id is None:
            db.delete(su)
        db.commit()
        self._deplacer_avis(db, membre, su, operation)

    def demander_justificatif(self, db: Session, membre: Membre, operation_id: int, person_id: int) -> None:
        """« Demander le justificatif » : la personne reçoit une notification et
        un mail avec la transaction (date, libellé, montant) et où envoyer la
        facture ; la transaction affiche « demandé à … le … » jusqu'à ce
        qu'une pièce lui soit rattachée."""
        operation, su = self._transaction_sans_piece(db, membre, operation_id)
        personne = self.annuaire.personnes(db, membre.org_id, {person_id}).get(person_id)
        if personne is None:
            raise LookupError("Personne inconnue.")
        su.requested_person_id, su.requested_at, su.requested_by = person_id, _maintenant(), membre.person_id
        db.commit()
        org = self.annuaire.organisation(db, membre.org_id)
        montant = euros(-operation.montant_centimes)
        resume = f"{operation.date:%d/%m/%Y}, {operation.libelle}, {montant}"
        if personne.notification_id is not None:
            self._notifier(db, personne.notification_id, "Facture à envoyer", resume)
        if personne.emails:
            texte = (
                f"Bonjour {personne.nom},\n\n{membre.nom} cherche la facture d'une transaction bancaire de {org.nom} :\n"
                f"{resume}.\n\nSi c'est vous qui avez payé, envoyez la facture (photo ou PDF) depuis l'application "
                f"{org.nom}, Profil, Mes notes de frais, « Saisir une dépense ».\n{org.adresse_web}/\n"
            )
            self._mail(db, membre.org_id, list(personne.emails), f"Facture à envoyer : {montant} du {operation.date:%d/%m/%Y}", texte, membre.emails[0] if membre.emails else None)

    # --- Présentation ---

    @staticmethod
    def total(note: NoteFrais) -> int:
        return sum(d.montant_centimes for d in note.depenses)

    @staticmethod
    def libelle_statut(note: NoteFrais) -> str:
        """Côté membre (§5) ; Financier › Pièces a ses propres badges."""
        if note.statut == VALIDEE and note.don:
            return "Don validé"
        return {
            ENVOYEE: "En attente", VALIDEE: "Validée", REFUSEE: "Refusée", PREPAREE: "Validée",
            VIREE: "Virement envoyé", REMBOURSEE: "Remboursée",
        }[note.statut]

    @staticmethod
    def depense_dict(depense: Depense) -> dict:
        return {
            "id": depense.id,
            "date": depense.date.isoformat(),
            "montant_centimes": depense.montant_centimes,
            "categorie": {"id": depense.categorie.id, "libelle": depense.categorie.libelle, "code": depense.categorie.code} if depense.categorie else None,
            "description": depense.description,
            "sans_justificatif": not depense.pieces,
            "lue_par_ia": depense.lue_par_ia,
            "date_approximative": depense.date_approximative,
            # Le compte que la lecture propose de créer, tant qu'aucun n'est choisi (financier.md §8.2 bis).
            "compte_propose": depense.suggested_account if depense.categorie_id is None else None,
            "pieces": [{"id": p.id, "type_mime": p.type_mime, "nom": p.nom, "preuve": p.is_proof} for p in depense.pieces],
        }

    @staticmethod
    def rib_dict(rib: Rib | None) -> dict | None:
        if rib is None:
            return None
        return {"titulaire": rib.titulaire, "iban": rib.iban, "bic": rib.bic}

    def note_dict(self, note: NoteFrais, *, personnes: dict[int, Personne] | None = None) -> dict:
        resultat = {
            "id": note.id,
            "titre": note.titre,
            "nature": note.nature,
            "etablie": note.established_by is not None,
            "fournisseur": note.supplier,
            "numero_piece": note.piece_number,
            "statut": note.statut,
            "libelle_statut": self.libelle_statut(note),
            "don": note.don,
            "total_centimes": self.total(note),
            "envoyee_le": note.envoyee_le.isoformat(),
            "traitee_le": note.traitee_le.isoformat() if note.traitee_le else None,
            "remboursee_le": note.remboursee_le.isoformat() if note.remboursee_le else None,
            "motif_refus": note.motif_refus,
            "doublon_de": note.duplicate_of_id,
            "solde_de": note.parent_note_id,
            "depenses": [self.depense_dict(d) for d in note.depenses],
            "rib": None if note.don or not note.rib_iban else {
                "titulaire": note.rib_titulaire, "iban": note.rib_iban, "bic": note.rib_bic,
            },
        }
        if personnes is not None:
            auteur = personnes.get(note.person_id)
            par = personnes.get(note.traitee_par) if note.traitee_par else None
            resultat["personne"] = (
                None if note.person_id == PERSONNE_A_CHOISIR
                else {"person_id": note.person_id, "nom": auteur.nom if auteur else "?", "role": auteur.role if auteur else ""}
            )
            resultat["traitee_par"] = par.nom if par else None
            proposee = personnes.get(note.suggested_person_id) if note.suggested_person_id else None
            resultat["personne_proposee"] = {"person_id": proposee.person_id, "nom": proposee.nom, "role": proposee.role} if proposee else None
            for cle, person_id in (("prepare_par", note.prepared_by), ("payeur", note.payer_id)):
                quelqu_un = personnes.get(person_id) if person_id else None
                resultat[cle] = {"person_id": person_id, "nom": quelqu_un.nom} if quelqu_un else None
            resultat["prepare_le"] = note.prepared_at.isoformat() if note.prepared_at else None
            resultat["vire_le"] = note.transfer_sent_at.isoformat() if note.transfer_sent_at else None
        return resultat

    # --- Alertes (§9) ---

    def _prevenir_tresoriers(self, db: Session, membre: Membre, note: NoteFrais) -> None:
        """Mail à l'adresse de trésorerie (sinon à chaque trésorier), sauf
        si l'auteur a lui-même cette adresse : alors aux autres trésoriers.
        Notification dans l'appli : chaque trésorier sauf l'auteur."""
        annuaire = self.annuaire
        org = annuaire.organisation(db, membre.org_id)
        autres = [t for t in annuaire.tresoriers(db, membre.org_id) if t.person_id != membre.person_id]
        siennes = {e.lower() for e in membre.emails}
        if org.email_tresorier and org.email_tresorier.lower() not in siennes:
            destinataires = [org.email_tresorier]
        else:
            destinataires = list(dict.fromkeys(e for t in autres for e in t.emails if e.lower() not in siennes))
        total = euros(self.total(note))
        nb = len(note.depenses)
        resume = f"{membre.nom} : « {note.titre} », {nb} dépense{'s' if nb > 1 else ''}, {total}"
        if note.don:
            resume += " (don à l'association)"
        for tresorier in autres:
            if tresorier.notification_id is not None:
                self._notifier(db, tresorier.notification_id, "Nouvelle note de frais", resume)
        if destinataires:
            lien = f"{org.adresse_web}/"
            texte = (
                f"Bonjour,\n\n{membre.nom} vient d'envoyer une note de frais.\n\n"
                f"{note.titre}\n{nb} dépense{'s' if nb > 1 else ''}, total {total}"
                f"{' (don à l’association)' if note.don else ''}\n\n"
                f"Pour la valider : onglet Financier de l'application {org.nom}.\n{lien}\n\n"
                f"Répondre à ce mail écrit directement à {membre.nom}.\n"
            )
            self._mail(db, membre.org_id, destinataires, f"Note de frais de {membre.nom} : {total}", texte, membre.emails[0] if membre.emails else None)

    def _prevenir_auteur(self, db: Session, tresorier: Membre, note: NoteFrais, etat: str, message: str) -> None:
        annuaire = self.annuaire
        org = annuaire.organisation(db, note.org_id)
        auteur = annuaire.personnes(db, note.org_id, {note.person_id}).get(note.person_id)
        if auteur is None:
            return
        titre = f"Note de frais {etat}"
        if auteur.notification_id is not None:
            self._notifier(db, auteur.notification_id, titre, f"« {note.titre} » : {message.splitlines()[0]}")
        if auteur.emails and auteur.person_id != tresorier.person_id:
            repondre_a = org.email_tresorier or (tresorier.emails[0] if tresorier.emails else None) or org.email_contact
            texte = f"Bonjour {auteur.nom},\n\n{message}\n\nNote : {note.titre} ({euros(self.total(note))})\n"
            if not externals.is_external(auteur.person_id):  # un extérieur n'a pas l'appli
                texte += f"Détail dans l'application {org.nom}, Profil, Mes notes de frais.\n{org.adresse_web}/\n"
            self._mail(db, note.org_id, list(auteur.emails), f"{titre} : {note.titre}", texte, repondre_a)

    def _notifier(self, db: Session, notification_id: int, titre: str, corps: str) -> None:
        try:
            self.ports.notifieur.notifier(db, notification_id, titre, corps)
        except Exception:  # noqa: BLE001 - une alerte ne fait jamais échouer l'action
            logger.exception("Notification de note de frais non envoyée")

    def _mail(self, db: Session, org_id: int, a: list[str], sujet: str, texte: str, repondre_a: str | None) -> None:
        corps_html = "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in texte.split("\n\n"))
        try:
            self.ports.messager.envoyer(db, org_id, a, sujet, texte, corps_html, repondre_a)
        except Exception:  # noqa: BLE001
            logger.exception("Mail de note de frais non envoyé")
