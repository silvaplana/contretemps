"""Routes de l'écran Financier › Pièces › ⋯ › Importation automatique de pièces
(spec/modules/import-auto-pieces.md §3, §4) : trésoriers et Super User
seulement (Accès au Financier). Sous-module éteint : « introuvable »."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import get_db

from .models import AutoImportRule
from .service import AutoImport


class RuleIn(BaseModel):
    name: str = Field("Nouvel import", min_length=1, max_length=30)
    active: bool = True
    season_id: int | None = None
    nature: Literal["achat", "vente", "frais", "honoraires", "salaire"] = "achat"
    source_kind: Literal["docs", "drive", "mail", "helloasso"] = "docs"
    source_ref: int | None = None
    source_path: str = Field("", max_length=1000)
    target_kind: Literal["none", "docs", "drive"] = "none"
    target_ref: int | None = None
    target_path: str = Field("", max_length=1000)
    frequency: Literal["hourly", "daily", "weekly", "monthly"] = "daily"
    at_time: str = Field("07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    created_status: Literal["a_valider"] = "a_valider"
    mail_senders: str = Field("", max_length=500)
    mail_words: str = Field("", max_length=500)
    mail_need_amount: bool = True
    helloasso_accounts: dict[str, int | None] = Field(default_factory=dict)
    helloasso_licences: dict[str, int] = Field(default_factory=dict)


class RuleOut(RuleIn):
    id: int
    pieces: int
    last_run_at: datetime | None
    last_message: str


class InboxIn(BaseModel):
    drive_id: int | None = None  # nul : Docs
    folder_id: int | None = None  # dossier de Docs
    path: str = Field("", max_length=1000)


class PickIn(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=50)


FIELDS = list(RuleIn.model_fields)


def _out(rule: AutoImportRule, pieces: int) -> RuleOut:
    return RuleOut(id=rule.id, pieces=pieces, last_run_at=rule.last_run_at, last_message=rule.last_message,
                   **{k: getattr(rule, k) for k in FIELDS})


class AutoImportReceiver:
    def __init__(
        self, client: AutoImport, app: FastAPI, membre_courant: Callable, places: Callable, formulas: Callable,
        licence_account: Callable | None = None,
    ) -> None:
        self.client = client
        # (db, org_id, add) → le compte des licences à reverser ; add : l'ajouter au plan s'il manque.
        self.licence_account = licence_account
        # (db, org_id, season_id) → les formules de la campagne HelloAsso.
        self.formulas = formulas
        # (db, org_id) → sources et destinations possibles (drives, boîtes, saisons).
        self.places = places
        self._routes(app, membre_courant)

    def _rule(self, db: Session, membre, rule_id: int) -> AutoImportRule:
        try:
            return self.client.rule(db, membre.org_id, rule_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="Import introuvable") from None

    def _routes(self, app: FastAPI, membre_courant: Callable) -> None:  # noqa: C901 - une fonction par route
        client, db_dep = self.client, Depends(get_db)

        def tresorier(m=Depends(membre_courant)):
            if not (m.est_tresorier or m.est_superuser):
                raise HTTPException(status_code=403, detail="Réservé à l'Accès au Financier")
            return m

        membre = Depends(tresorier)
        base = "/auto-import"

        @app.get(base)
        def listing(db: Session = db_dep, m=membre):
            counts = client.counts(db, m.org_id)
            return {"rules": [_out(r, counts.get(r.id, 0)) for r in client.rules(db, m.org_id)], **self.places(db, m.org_id)}

        @app.post(base, response_model=RuleOut)
        def create(data: RuleIn | None = None, db: Session = db_dep, m=membre):
            rule = AutoImportRule(organization_id=m.org_id, created_by=m.agissant_id or m.person_id)
            data = data or RuleIn()
            if data.source_kind in ("docs", "drive"):
                data.target_kind, data.target_ref, data.target_path = "none", None, ""
            for k, v in data.model_dump().items():
                setattr(rule, k, v)
            db.add(rule)
            db.commit()
            return _out(rule, 0)

        @app.put(f"{base}/{{rule_id}}", response_model=RuleOut)
        def update(rule_id: int, data: RuleIn, db: Session = db_dep, m=membre):
            if data.source_kind == "mail" and data.target_kind == "none":
                raise HTTPException(status_code=422, detail="Une boîte mail demande une destination")
            rule = self._rule(db, m, rule_id)
            if data.source_kind in ("docs", "drive"):
                # Une source dossier n'a pas de destination : le fichier y est renommé sur place (Seb, 21/11).
                data.target_kind, data.target_ref, data.target_path = "none", None, ""
            for k, v in data.model_dump().items():
                setattr(rule, k, v)
            db.commit()
            return _out(rule, client.counts(db, m.org_id).get(rule.id, 0))

        @app.delete(f"{base}/{{rule_id}}", status_code=204)
        def delete(rule_id: int, db: Session = db_dep, m=membre):
            self._rule(db, m, rule_id)
            client.delete(db, m.org_id, rule_id)

        @app.post(f"{base}/{{rule_id}}/run")
        def run(rule_id: int, db: Session = db_dep, m=membre):
            """« Regarder maintenant » (§4)."""
            rule = self._rule(db, m, rule_id)
            created = client.run(db, rule)
            return {"created": created, "message": rule.last_message}

        @app.get(f"{base}-pending")
        def pending(db: Session = db_dep, m=membre):
            """Les nouveaux fichiers des sources dossier, sans rien lire ni
            créer : la ligne « N nouveaux fichiers dans … » de Pièces (Seb, 16/12)."""
            return client.pending(db, m.org_id)

        @app.post(f"{base}-pending/import")
        def import_pending(db: Session = db_dep, m=membre):
            """« Importer » : passe maintenant chaque import qui a de nouveaux
            fichiers ; sa fréquence ne change pas."""
            created = 0
            for item in client.pending(db, m.org_id):
                created += client.run(db, self._rule(db, m, item["rule_id"]))
            return {"created": created}

        @app.get("/auto-import-inbox")
        def inbox(db: Session = db_dep, m=membre):
            """La puce À traiter (Seb, 17/12) : les fichiers qui attendent d'être lus."""
            places = self.places(db, m.org_id)
            return {**client.to_treat(db, m.org_id), "org_id": m.org_id, "drives": places["drives"]}

        @app.put("/auto-import-inbox")
        def set_inbox(data: InboxIn, db: Session = db_dep, m=membre):
            """⋮ › Dossier « À traiter » : un seul, pour toutes les saisons."""
            try:
                client.set_inbox(db, m, data.drive_id, data.folder_id, data.path)
            except LookupError as erreur:
                raise HTTPException(status_code=404, detail=str(erreur)) from None
            return inbox(db, m)

        @app.get("/auto-import-browse")
        def browse(drive_id: int | None = None, folder: str = "", db: Session = db_dep, m=membre):
            """« + › Choisir sur un drive » : un dossier de Docs ou d'un drive."""
            try:
                return client.browse(db, m.org_id, drive_id, folder)
            except LookupError:
                raise HTTPException(status_code=404, detail="Introuvable") from None
            except Exception as erreur:
                raise HTTPException(status_code=502, detail=f"Le drive ne répond pas : {erreur}") from erreur

        @app.post("/auto-import-browse/pick")
        def pick(data: PickIn, db: Session = db_dep, m=membre):
            """« Créer N pièces » : les pièces À valider, pour la revue."""
            from notes_frais.models import NoteFrais

            try:
                ids = client.pick(db, m, data.keys)
            except LookupError as erreur:
                raise HTTPException(status_code=404, detail=str(erreur)) from None
            notes = list(db.scalars(select(NoteFrais).where(NoteFrais.id.in_(ids), NoteFrais.org_id == m.org_id)))
            notes.sort(key=lambda n: ids.index(n.id))
            return {"notes": client.notes.notes_dicts(db, m, notes)}

        @app.get("/auto-import-browse/file")
        def file(key: str, db: Session = db_dep, m=membre):
            """Le trombone d'un fichier À traiter : l'ouvrir sans en faire une pièce."""
            from fastapi.responses import Response

            from .service import mime_of

            try:
                name, content = client.read_key(db, m, key)
            except LookupError as erreur:
                raise HTTPException(status_code=404, detail=str(erreur)) from None
            return Response(content, media_type=mime_of(name))

        @app.get(f"{base}/{{rule_id}}/pieces")
        def pieces(rule_id: int, db: Session = db_dep, m=membre):
            """« Voir » (§3) : les pièces créées par cet import."""
            from notes_frais.models import NoteFrais

            rule = self._rule(db, m, rule_id)
            ids = client.note_ids(db, rule)
            notes = list(db.scalars(select(NoteFrais).where(NoteFrais.id.in_(ids), NoteFrais.org_id == m.org_id)))
            notes.sort(key=lambda n: ids.index(n.id))
            return {"notes": client.notes.notes_dicts(db, m, notes)}

        @app.get("/auto-import-helloasso")
        def helloasso(season_id: int | None = None, db: Session = db_dep, m=membre):
            """Source HelloAsso (§4.2) : les formules de la campagne et les
            comptes de produits où les envoyer."""
            accounts = client.notes.categories(db, m.org_id, ventes=True)
            return {
                "formulas": self.formulas(db, m.org_id, season_id),
                "accounts": [{"id": c.id, "libelle": c.libelle, "code": c.code} for c in accounts],
                "licence_account": self.licence_account(db, m.org_id, False) if self.licence_account else None,
            }

        @app.post("/auto-import-helloasso/licence-account")
        def add_licence_account(db: Session = db_dep, m=membre):
            """« Ajouter au plan » le compte des licences à reverser (§4.2)."""
            if self.licence_account is None:
                raise HTTPException(status_code=404, detail="Introuvable")
            return self.licence_account(db, m.org_id, True)

        @app.get("/auto-import-docs-folders")
        def docs_folders(parent: int | None = None, db: Session = db_dep, m=membre):
            """Les dossiers de Docs (Public et Privé), pour choisir une source
            ou une destination."""
            from documents.models import KIND_FOLDER, DocNode

            query = select(DocNode).where(
                DocNode.org_id == m.org_id, DocNode.kind == KIND_FOLDER, DocNode.deleted_at.is_(None),
                DocNode.space.in_(("public", "private")),
            )
            query = query.where(DocNode.parent_id == parent) if parent else query.where(DocNode.parent_id.is_(None))
            return [{"id": n.id, "name": n.name, "space": n.space} for n in db.scalars(query.order_by(DocNode.name))]
