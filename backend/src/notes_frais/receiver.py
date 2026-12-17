"""Routes REST du module notes de frais (/notes-frais/...). Qui appelle est
fourni par l'appli hôte (`membre_courant`, une dépendance FastAPI qui
renvoie un `Membre`) ; les droits sont vérifiés par le service.
"""

from __future__ import annotations

import io
import json
from urllib.parse import quote
from collections.abc import Callable
import datetime as dt

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from openpyxl import Workbook
from openpyxl.styles import Font
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from db import get_db

from .ports import LectureImpossible, Membre
from . import rapprochement
from .service import NotesDeFrais, Preuve

TAILLE_MAX_LECTURE = 10 * 1024 * 1024
TAILLE_MAX_PIECE = 20 * 1024 * 1024


class DepenseEntree(BaseModel):
    date: dt.date
    montant_centimes: int = Field(gt=0)
    categorie_id: int | None = None
    description: str = ""
    lue_par_ia: bool = False


class DepenseModification(BaseModel):
    date: dt.date | None = None
    montant_centimes: int | None = Field(default=None, gt=0)
    categorie_id: int | None = None
    description: str | None = None


class JustificationEntree(BaseModel):
    raison: str


class DemandeEntree(BaseModel):
    person_id: int


class RibEntree(BaseModel):
    titulaire: str | None = None
    iban: str | None = None
    bic: str | None = None


class ExterieurEntree(BaseModel):
    nom: str
    email: str | None = None
    telephone: str | None = None
    rib: RibEntree | None = None


class EnvoiEntree(BaseModel):
    depense_ids: list[int]
    titre: str = ""
    don: bool = False
    rib: RibEntree | None = None


class RefusEntree(BaseModel):
    motif: str


class RemboursementEntree(BaseModel):
    note_ids: list[int]


class LigneVente(BaseModel):
    categorie_id: int | None = None
    montant_centimes: int = Field(gt=0)
    nom: str | None = Field(default=None, max_length=200)  # le nom d'un chèque d'une remise (financier.md §8.12)


class PaieEntree(BaseModel):
    """Un bulletin de salaire (financier.md §8.11), en centimes."""

    brut: int = Field(gt=0)
    salarie: int = Field(ge=0)  # cotisations du salarié
    employeur: int = Field(ge=0)  # cotisations de l'employeur


class CompteEntree(BaseModel):
    code: str = Field(min_length=1, max_length=10)


class PaieReglage(BaseModel):
    active: bool


class CorrectionEntree(BaseModel):
    nature: str | None = None
    paie: PaieEntree | None = None  # un bulletin de salaire : ses lignes 641 / 645 / 431
    lignes: list[LigneVente] | None = None  # une vente : ses comptes et montants (financier.md §8.12)
    person_id: int | None = None
    fournisseur: str | None = None
    date: dt.date | None = None
    montant_centimes: int | None = Field(default=None, gt=0)
    description: str | None = None
    titre: str | None = None
    categorie_id: int | None = None
    numero_piece: str | None = None


class PreparationEntree(BaseModel):
    payeur_id: int


class EcartEntree(BaseModel):
    choix: str  # refund | pay_rest | write_off


class PaiementEntree(BaseModel):
    operation_id: int
    aussi: list[int] = []  # les autres pièces payées par le même virement
    manuel: bool = False  # transaction choisie à la main : tout débit libre, l'écart reste à régler


class PayeursEntree(BaseModel):
    person_ids: list[int]


class EmplacementEntree(BaseModel):
    kind: str = Field(pattern="^(docs|drive)$")
    drive_id: int | None = None
    path: str = Field(min_length=1, max_length=1000)
    by_month: bool = True
    season_id: int | None = None


class RangementEntree(BaseModel):
    drive_id: int
    base: str = Field(default="", max_length=600)
    season_id: int | None = None
    by_month: bool = False
    create_base: bool = False  # create the starting folder if it is missing (Seb, 17/12)
    with_fees: bool = False  # optional HONORAIRES folder (Seb, 17/12)


class CategoriesEntree(BaseModel):
    libelles: list[str]


def _http(erreur: Exception) -> HTTPException:
    if isinstance(erreur, LookupError):
        return HTTPException(status_code=404, detail=str(erreur))
    if isinstance(erreur, PermissionError):
        return HTTPException(status_code=403, detail=str(erreur))
    return HTTPException(status_code=400, detail=str(erreur))


# Un trésorier qui saisit pour quelqu'un (Financier › ⋯) envoie l'id de la
# personne dans cet en-tête : il agit alors en son nom (service.agir_pour).
ENTETE_POUR = "X-Pour-Personne"


class NotesDeFraisReceiver:
    def __init__(self, client: NotesDeFrais, app: FastAPI, membre_courant: Callable[..., Membre]) -> None:
        self.client = client
        self.app = app
        self.membre_courant = membre_courant
        self._routes()

    def _routes(self) -> None:  # noqa: C901 - une fonction par route, comme documents/receiver.py
        app, nf = self.app, self.client
        db_dep = Depends(get_db)

        def appeler(fonction, *args, **kwargs):
            try:
                return fonction(*args, **kwargs)
            except (LookupError, PermissionError, ValueError) as erreur:
                raise _http(erreur) from erreur

        def membre_ou_personne(request: Request, db: Session = db_dep, m: Membre = Depends(self.membre_courant)) -> Membre:
            pour = request.headers.get(ENTETE_POUR, "")
            return appeler(nf.agir_pour, db, m, int(pour)) if pour.isdigit() else m

        membre = Depends(membre_ou_personne)

        # --- Membre ---

        @app.get("/notes-frais/moi")
        def espace(db: Session = db_dep, m: Membre = membre):
            return nf.espace(db, m)

        @app.get("/notes-frais/compteurs")
        def compteurs(db: Session = db_dep, m: Membre = membre):
            return nf.compteurs(db, m)

        @app.put("/notes-frais/rib")
        def definir_rib(corps: RibEntree, db: Session = db_dep, m: Membre = membre):
            rib = appeler(nf.definir_rib, db, m, titulaire=corps.titulaire, iban=corps.iban, bic=corps.bic)
            return {"rib": nf.rib_dict(rib)}

        @app.post("/notes-frais/lecture")
        async def lire_ticket(fichier: UploadFile = File(...), db: Session = db_dep, m: Membre = membre):
            contenu = await fichier.read(TAILLE_MAX_LECTURE + 1)
            if len(contenu) > TAILLE_MAX_LECTURE:
                raise HTTPException(status_code=400, detail="Photo trop lourde pour être lue : remplissez à la main.")
            try:
                return nf.lire_ticket(db, m, contenu, fichier.content_type or "")
            except LectureImpossible as erreur:
                raise HTTPException(status_code=422, detail=str(erreur)) from erreur

        @app.post("/notes-frais/depenses", status_code=201)
        def creer_depense(corps: DepenseEntree, db: Session = db_dep, m: Membre = membre):
            depense = appeler(
                nf.creer_depense, db, m, jour=corps.date, montant_centimes=corps.montant_centimes,
                categorie_id=corps.categorie_id, description=corps.description, lue_par_ia=corps.lue_par_ia,
            )
            return nf.depense_dict(depense)

        @app.put("/notes-frais/depenses/{depense_id}")
        def modifier_depense(depense_id: int, corps: DepenseModification, db: Session = db_dep, m: Membre = membre):
            champs = corps.model_dump(exclude_unset=True)
            if "date" in champs:
                champs["jour"] = champs.pop("date")
            return nf.depense_dict(appeler(nf.modifier_depense, db, m, depense_id, **champs))

        @app.delete("/notes-frais/depenses/{depense_id}", status_code=204)
        def supprimer_depense(depense_id: int, db: Session = db_dep, m: Membre = membre):
            appeler(nf.supprimer_depense, db, m, depense_id)
            return Response(status_code=204)

        @app.post("/notes-frais/depenses/{depense_id}/pieces", status_code=201)
        def ajouter_piece(depense_id: int, fichier: UploadFile = File(...), db: Session = db_dep, m: Membre = membre):
            piece = appeler(
                nf.ajouter_piece, db, m, depense_id, fichier.file, fichier.filename or "", fichier.content_type or ""
            )
            return {"id": piece.id, "type_mime": piece.type_mime, "nom": piece.nom}

        @app.delete("/notes-frais/pieces/{piece_id}", status_code=204)
        def supprimer_piece(piece_id: int, db: Session = db_dep, m: Membre = membre):
            appeler(nf.supprimer_piece, db, m, piece_id)
            return Response(status_code=204)

        @app.get("/notes-frais/pieces/{piece_id}")
        def fichier_piece(piece_id: int, db: Session = db_dep, m: Membre = membre):
            chemin, type_mime, nom = appeler(nf.fichier_piece, db, m, piece_id)
            return FileResponse(chemin, media_type=type_mime, filename=nom or None,
                                content_disposition_type="inline", headers={"Cache-Control": "private, no-cache"})

        @app.post("/notes-frais/notes", status_code=201)
        def envoyer(corps: EnvoiEntree, db: Session = db_dep, m: Membre = membre):
            note = appeler(
                nf.envoyer, db, m, depense_ids=corps.depense_ids, titre=corps.titre, don=corps.don,
                rib=corps.rib.model_dump() if corps.rib else None,
            )
            return nf.note_dict(note)

        @app.get("/notes-frais/notes/{note_id}/justificatifs.zip")
        def justificatifs(note_id: int, db: Session = db_dep, m: Membre = membre):
            contenu, nom = appeler(nf.archive_justificatifs, db, m, note_id)
            return Response(
                content=contenu,
                media_type="application/zip",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nom)}"},
            )

        @app.post("/notes-frais/notes/{note_id}/reprendre", status_code=204)
        def reprendre(note_id: int, db: Session = db_dep, m: Membre = membre):
            appeler(nf.reprendre, db, m, note_id)
            return Response(status_code=204)

        # --- Trésoriers ---

        @app.get("/notes-frais/personnes")
        def personnes(db: Session = db_dep, m: Membre = membre):
            return [{"person_id": p.person_id, "nom": p.nom, "role": p.role} for p in appeler(nf.personnes, db, m)]

        # --- Personnes extérieures (§7 quater) ---

        @app.get("/notes-frais/exterieurs")
        def exterieurs(db: Session = db_dep, m: Membre = membre):
            return [
                {"id": e.id, "person_id": -e.id, "nom": e.name, "email": e.email, "telephone": e.phone, "rib": nf.rib_dict(nf.rib(db, m.org_id, -e.id))}
                for e in appeler(nf.exterieurs, db, m)
            ]

        @app.post("/notes-frais/exterieurs", status_code=201)
        def ajouter_exterieur(corps: ExterieurEntree, db: Session = db_dep, m: Membre = membre):
            p = appeler(nf.enregistrer_exterieur, db, m, None, nom=corps.nom, email=corps.email, telephone=corps.telephone,
                        rib=corps.rib.model_dump() if corps.rib else None)
            return {"person_id": p.person_id, "nom": p.nom, "role": p.role}

        @app.put("/notes-frais/exterieurs/{external_id}")
        def modifier_exterieur(external_id: int, corps: ExterieurEntree, db: Session = db_dep, m: Membre = membre):
            p = appeler(nf.enregistrer_exterieur, db, m, external_id, nom=corps.nom, email=corps.email, telephone=corps.telephone,
                        rib=corps.rib.model_dump() if corps.rib else None)
            return {"person_id": p.person_id, "nom": p.nom, "role": p.role}

        @app.post("/notes-frais/exterieurs/{external_id}/demander-rib", status_code=204)
        def demander_rib(external_id: int, db: Session = db_dep, m: Membre = membre):
            appeler(nf.demander_rib, db, m, external_id)

        @app.delete("/notes-frais/exterieurs/{external_id}", status_code=204)
        def retirer_exterieur(external_id: int, db: Session = db_dep, m: Membre = membre):
            appeler(nf.retirer_exterieur, db, m, external_id)

        @app.get("/notes-frais/tresorerie")
        def tresorerie(filtre: str = "a_valider", db: Session = db_dep, m: Membre = membre):
            notes = appeler(nf.tresorerie, db, m, filtre)
            return {"notes": notes, "compteurs": nf.compteurs_tresorerie(db, m)}

        # --- Emplacement des pièces manuelles (financier.md §8.13) ---

        @app.get("/notes-frais/emplacements")
        def emplacements(season_id: int | None = None, db: Session = db_dep, m: Membre = membre):
            return {"org_id": m.org_id, **appeler(nf.emplacements, db, m, season_id)}

        @app.put("/notes-frais/emplacements/{nature}")
        def regler_emplacement(nature: str, corps: EmplacementEntree, db: Session = db_dep, m: Membre = membre):
            return appeler(
                nf.regler_emplacement, db, m, nature, corps.kind, corps.drive_id, corps.path, corps.by_month, corps.season_id,
            )

        @app.post("/notes-frais/rangement")
        def creer_rangement(corps: RangementEntree, db: Session = db_dep, m: Membre = membre):
            """« Utiliser le rangement proposé » (financier.md §8.15): creates the folders on the drive."""
            return appeler(nf.creer_rangement, db, m, corps.drive_id, corps.base, corps.season_id, corps.by_month, corps.create_base, corps.with_fees)

        @app.get("/notes-frais/emplacements-docs")
        def dossiers_financier(chemin: str = "", db: Session = db_dep, m: Membre = membre):
            """Folders under Financier › `chemin` (« / » between names), current season."""
            return appeler(nf.dossiers_financier, db, m, chemin.split("/"))

        @app.get("/notes-frais/tresorerie/notes/{note_id}")
        def note_tresorerie(note_id: int, db: Session = db_dep, m: Membre = membre):
            """Une pièce, pour ouvrir sa fiche depuis ailleurs (Comptes › Balance)."""
            return nf.notes_dicts(db, m, [appeler(nf.note_tresorerie, db, m, note_id)])[0]

        @app.get("/notes-frais/tresorerie/compteurs")
        def compteurs_tresorerie(db: Session = db_dep, m: Membre = membre):
            return appeler(nf.compteurs_tresorerie, db, m)

        @app.post("/notes-frais/notes/{note_id}/valider")
        def valider(note_id: int, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.valider, db, m, note_id)])[0]

        @app.post("/notes-frais/notes/{note_id}/refuser")
        def refuser(note_id: int, corps: RefusEntree, db: Session = db_dep, m: Membre = membre):
            return nf.note_dict(appeler(nf.refuser, db, m, note_id, corps.motif))

        # --- Financier › Pièces : établir et vérifier (financier.md §8.3 bis) ---

        @app.post("/notes-frais/etablir", status_code=201)
        async def etablir(
            nature: str | None = Form(None),
            fichier: UploadFile | None = File(None),
            person_id: int | None = Form(None),
            fournisseur: str | None = Form(None),
            date: dt.date | None = Form(None),
            montant_centimes: int | None = Form(None),
            description: str = Form(""),
            valider: bool = Form(False),
            categorie_id: int | None = Form(None),
            batch_id: str | None = Form(None),
            numero_piece: str | None = Form(None),
            lignes: str | None = Form(None),  # JSON [{categorie_id, montant_centimes}] : une vente à plusieurs comptes
            paie: str | None = Form(None),  # JSON {brut, salarie, employeur} : un bulletin de salaire
            db: Session = db_dep,
            m: Membre = membre,
        ):
            try:
                lues = [LigneVente(**l) for l in json.loads(lignes)] if lignes else None
                bulletin = PaieEntree(**json.loads(paie)) if paie else None
            except (ValueError, TypeError) as erreur:
                raise HTTPException(status_code=400, detail="Lignes de la pièce illisibles.") from erreur
            if bulletin is not None:
                lues = None
                lignes_paie = appeler(nf.lignes_paie, db, m.org_id, bulletin.brut, bulletin.salarie, bulletin.employeur)
            contenu = None
            if fichier is not None:
                donnees = await fichier.read(TAILLE_MAX_PIECE + 1)
                if len(donnees) > TAILLE_MAX_PIECE:
                    raise HTTPException(status_code=400, detail="Fichier trop lourd (plus de 20 Mo).")
                contenu = (donnees, fichier.filename or "", fichier.content_type or "")
            note = appeler(
                nf.etablir, db, m, nature=nature, fichier=contenu, person_id=person_id, fournisseur=fournisseur,
                jour=date, montant_centimes=montant_centimes, description=description, valider=valider,
                categorie_id=categorie_id, batch_id=batch_id, numero_piece=numero_piece,
                lignes=lignes_paie if bulletin is not None else [(l.categorie_id, l.montant_centimes, l.nom) for l in lues] if lues else None,
            )
            if isinstance(note, Preuve):
                return nf.preuve_dict(db, m, note)
            return nf.notes_dicts(db, m, [note])[0]

        @app.post("/notes-frais/notes/{note_id}/pages")
        def ajouter_page(note_id: int, fichier: UploadFile = File(...), db: Session = db_dep, m: Membre = membre):
            note = appeler(nf.ajouter_page, db, m, note_id, fichier.file, fichier.filename or "", fichier.content_type or "")
            return nf.notes_dicts(db, m, [note])[0]

        @app.post("/notes-frais/notes/{note_id}/personne-proposee")
        def accepter_personne(note_id: int, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.accepter_personne, db, m, note_id)])[0]

        @app.patch("/notes-frais/notes/{note_id}")
        def corriger(note_id: int, corps: CorrectionEntree, db: Session = db_dep, m: Membre = membre):
            champs = corps.model_dump(exclude_unset=True)
            if "date" in champs:
                champs["jour"] = champs.pop("date")
            if champs.get("lignes"):
                champs["lignes"] = [(l["categorie_id"], l["montant_centimes"], l.get("nom")) for l in champs["lignes"]]
            if champs.get("paie"):
                paie = champs.pop("paie")
                champs["lignes"] = appeler(nf.lignes_paie, db, m.org_id, paie["brut"], paie["salarie"], paie["employeur"])
            champs.pop("paie", None)
            return nf.notes_dicts(db, m, [appeler(nf.corriger, db, m, note_id, **champs)])[0]

        @app.delete("/notes-frais/notes/{note_id}", status_code=204)
        def supprimer_note(note_id: int, db: Session = db_dep, m: Membre = membre):
            appeler(nf.supprimer_note, db, m, note_id)
            return Response(status_code=204)

        # --- Virements (financier.md §8.3 bis) ---

        def personnes_dicts(personnes):
            return [{"person_id": p.person_id, "nom": p.nom} for p in personnes]

        @app.get("/notes-frais/virements")
        def virements(db: Session = db_dep, m: Membre = membre):
            return {
                "virements": appeler(nf.virements, db, m),
                "payeurs": personnes_dicts(nf.payeurs(db, m)),
                "moi": m.person_id,
            }

        @app.get("/notes-frais/payeurs")
        def payeurs(db: Session = db_dep, m: Membre = membre):
            return personnes_dicts(appeler(nf.payeurs, db, m))

        @app.put("/notes-frais/payeurs")
        def definir_payeurs(corps: PayeursEntree, db: Session = db_dep, m: Membre = membre):
            return personnes_dicts(appeler(nf.definir_payeurs, db, m, corps.person_ids))

        @app.put("/notes-frais/notes/{note_id}/rib")
        def rib_note(note_id: int, corps: RibEntree, db: Session = db_dep, m: Membre = membre):
            note = appeler(nf.definir_rib_note, db, m, note_id, titulaire=corps.titulaire, iban=corps.iban, bic=corps.bic)
            return nf.notes_dicts(db, m, [note])[0]

        @app.post("/notes-frais/notes/{note_id}/preparer")
        def preparer(note_id: int, corps: PreparationEntree, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.preparer, db, m, note_id, corps.payeur_id)])[0]

        @app.post("/notes-frais/notes/{note_id}/virement")
        def virement_fait(note_id: int, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.virement_fait, db, m, note_id)])[0]

        @app.get("/notes-frais/imports/dernier")
        def dernier_import(db: Session = db_dep, m: Membre = membre):
            return appeler(nf.dernier_import, db, m)

        @app.post("/notes-frais/imports/{batch_id}/annuler")
        def annuler_import(batch_id: str, db: Session = db_dep, m: Membre = membre):
            return {"annulees": appeler(nf.annuler_import, db, m, batch_id)}

        @app.post("/notes-frais/notes/{note_id}/compte")
        def prendre_le_compte(note_id: int, corps: CompteEntree, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.prendre_le_compte, db, m, note_id, corps.code)])[0]

        @app.post("/notes-frais/notes/{note_id}/payee")
        def payee(note_id: int, corps: PaiementEntree, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.payer, db, m, note_id, corps.operation_id, corps.aussi, manuel=corps.manuel)])[0]

        @app.post("/notes-frais/notes/{note_id}/relire")
        def relire(note_id: int, db: Session = db_dep, m: Membre = membre):
            try:
                note = appeler(nf.relire, db, m, note_id)
            except LectureImpossible as erreur:
                raise HTTPException(status_code=422, detail=str(erreur)) from erreur
            if isinstance(note, Preuve):
                return nf.preuve_dict(db, m, note)
            return nf.notes_dicts(db, m, [note])[0]

        @app.post("/notes-frais/notes/{note_id}/plus-tard")
        def plus_tard(note_id: int, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.plus_tard, db, m, note_id)])[0]

        @app.post("/notes-frais/notes/{note_id}/deja-payee")
        def deja_payee(note_id: int, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.deja_payee, db, m, note_id)])[0]

        @app.post("/notes-frais/notes/{note_id}/ecart")
        def regler_ecart(note_id: int, corps: EcartEntree, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.regler_ecart, db, m, note_id, corps.choix)])[0]

        @app.post("/notes-frais/notes/{note_id}/revenir")
        def revenir(note_id: int, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.revenir, db, m, note_id)])[0]

        @app.post("/notes-frais/notes/{note_id}/detacher")
        def detacher(note_id: int, db: Session = db_dep, m: Membre = membre):
            return nf.notes_dicts(db, m, [appeler(nf.detacher, db, m, note_id)])[0]

        @app.post("/notes-frais/depenses/{depense_id}/creer-compte")
        def creer_compte_propose(depense_id: int, db: Session = db_dep, m: Membre = membre):
            """« Créer le compte » proposé par la lecture (financier.md §8.2 bis)."""
            return nf.notes_dicts(db, m, [appeler(nf.creer_compte_propose, db, m, depense_id)])[0]

        @app.post("/notes-frais/notes/{note_id}/especes")
        def encaisser_especes(note_id: int, db: Session = db_dep, m: Membre = membre):
            """Vente « Encaissée en espèces » (financier.md §8.12) : elle entre dans la caisse."""
            return nf.notes_dicts(db, m, [appeler(nf.encaisser_especes, db, m, note_id)])[0]

        @app.post("/notes-frais/remboursements")
        def rembourser(corps: RemboursementEntree, db: Session = db_dep, m: Membre = membre):
            return [nf.note_dict(n) for n in appeler(nf.rembourser, db, m, corps.note_ids)]

        @app.get("/notes-frais/paie")
        def paie(db: Session = db_dep, m: Membre = membre):
            """« L'association a des salariés » (financier.md §8.11) : la paie est-elle allumée ?"""
            return {"active": nf.paie_active(db, m.org_id)}

        @app.put("/notes-frais/paie")
        def regler_paie(corps: PaieReglage, db: Session = db_dep, m: Membre = membre):
            return {"active": appeler(nf.regler_paie, db, m, corps.active)}

        @app.get("/notes-frais/paie/comptes")
        def comptes_paie(db: Session = db_dep, m: Membre = membre):
            """Les comptes d'un bulletin de salaire qui manquent au plan (financier.md §8.11)."""
            return {"manquants": [{"numero": n, "libelle": l} for n, l in nf.comptes_paie_manquants(db, m.org_id)]}

        @app.post("/notes-frais/paie/comptes")
        def ajouter_comptes_paie(db: Session = db_dep, m: Membre = membre):
            return {"manquants": [{"numero": n, "libelle": l} for n, l in appeler(nf.ajouter_comptes_paie, db, m)]}

        @app.get("/notes-frais/categories")
        def categories(ventes: bool = False, db: Session = db_dep, m: Membre = membre):
            return [{"id": c.id, "libelle": c.libelle, "code": c.code} for c in nf.categories(db, m.org_id, ventes=ventes)]

        @app.put("/notes-frais/categories")
        def definir_categories(corps: CategoriesEntree, db: Session = db_dep, m: Membre = membre):
            return [{"id": c.id, "libelle": c.libelle, "code": c.code} for c in appeler(nf.definir_categories, db, m, corps.libelles)]

        @app.get("/notes-frais/rapprochement")
        def rapprochement_json(debut: dt.date | None = None, fin: dt.date | None = None, db: Session = db_dep, m: Membre = membre):
            """Puce Rapprocher (§7 septies) : les paires proposées, les pièces sans paiement, les
            transactions bancaires de débit sans pièce (et celles justifiées sans facture, §7 octies)
            et les pièces rattachées de la période."""
            debut, fin = debut or dt.date(2000, 1, 1), fin or dt.date.today()
            donnees = appeler(nf.rapprochement, db, m, debut, fin)

            def iso(valeur):
                if isinstance(valeur, dict):
                    return {k: iso(v) for k, v in valeur.items()}
                if isinstance(valeur, list):
                    return [iso(v) for v in valeur]
                return valeur.isoformat() if isinstance(valeur, dt.date) else valeur

            return iso(donnees)

        @app.post("/notes-frais/rapprochement/transactions/{operation_id}/justifier", status_code=204)
        def justifier_sans_facture(operation_id: int, corps: JustificationEntree, db: Session = db_dep, m: Membre = membre):
            appeler(nf.justifier_sans_facture, db, m, operation_id, corps.raison)

        @app.delete("/notes-frais/rapprochement/transactions/{operation_id}/justifier", status_code=204)
        def retirer_justification(operation_id: int, db: Session = db_dep, m: Membre = membre):
            appeler(nf.retirer_justification, db, m, operation_id)

        @app.get("/notes-frais/rapprochement/transactions/{operation_id}/avis")
        def avis_de_virement(operation_id: int, db: Session = db_dep, m: Membre = membre):
            chemin, type_mime, nom = appeler(nf.fichier_avis, db, m, operation_id)
            return FileResponse(chemin, media_type=type_mime, filename=nom or None,
                                content_disposition_type="inline", headers={"Cache-Control": "private, no-cache"})

        @app.post("/notes-frais/rapprochement/transactions/{operation_id}/demander", status_code=204)
        def demander_justificatif(operation_id: int, corps: DemandeEntree, db: Session = db_dep, m: Membre = membre):
            appeler(nf.demander_justificatif, db, m, operation_id, corps.person_id)

        @app.get("/notes-frais/rapprochement.pdf")
        def rapprochement_pdf(debut: dt.date | None = None, fin: dt.date | None = None, db: Session = db_dep, m: Membre = membre):
            # Sans période : tout, jusqu'à aujourd'hui.
            debut, fin = debut or dt.date(2000, 1, 1), fin or dt.date.today()
            donnees = appeler(nf.rapprochement, db, m, debut, fin)
            return Response(
                content=rapprochement.pdf(donnees),
                media_type="application/pdf",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'Rapprochement des pièces du {debut:%d-%m-%Y} au {fin:%d-%m-%Y}.pdf')}"},
            )

        @app.get("/notes-frais/export.xlsx")
        def export(
            debut: dt.date | None = None, fin: dt.date | None = None, nature: str = "frais",
            db: Session = db_dep, m: Membre = membre,
        ):
            lignes = appeler(nf.lignes_export, db, m, debut, fin, nature)
            return Response(
                content=_classeur(lignes),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": 'attachment; filename="notes-de-frais.xlsx"'},
            )


COLONNES = [
    ("date", "Date", 12), ("personne", "Personne", 24), ("categorie", "Catégorie", 18),
    ("description", "Description", 36), ("montant", "Montant (€)", 12), ("justificatif", "Justificatif", 12),
    ("note", "Note", 28), ("statut", "Statut", 14), ("envoyee_le", "Envoyée le", 12),
]


def _classeur(lignes: list[dict]) -> bytes:
    classeur = Workbook()
    feuille = classeur.active
    feuille.title = "Notes de frais"
    feuille.append([titre for _, titre, _ in COLONNES])
    for cellule in feuille[1]:
        cellule.font = Font(bold=True)
    for ligne in lignes:
        feuille.append([ligne[cle] for cle, _, _ in COLONNES])
    for index, (cle, _, largeur) in enumerate(COLONNES, start=1):
        lettre = feuille.cell(row=1, column=index).column_letter
        feuille.column_dimensions[lettre].width = largeur
        for cellule in feuille[lettre][1:]:
            if cle == "montant":
                cellule.number_format = "#,##0.00"
            elif cle in ("date", "envoyee_le"):
                cellule.number_format = "DD/MM/YYYY"
    feuille.freeze_panes = "A2"
    tampon = io.BytesIO()
    classeur.save(tampon)
    return tampon.getvalue()
