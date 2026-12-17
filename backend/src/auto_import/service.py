"""Le passage d'un import (spec/modules/import-auto-pieces.md §5) : lister
la source, écarter ce qui est déjà vu ou hors saison, déposer une copie dans
la destination s'il y en a une, créer la pièce À valider par le service des
pièces (`notes_frais`), noter le fichier comme vu.

Sources par composition : une fonction par nature de source qui rend des
`SourceFile` (docs, drive ; mail et helloasso aux étapes 5 et 6)."""

from __future__ import annotations

import hashlib
import io
import logging
import mimetypes
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import AutoImportRule, AutoImportSeen

logger = logging.getLogger(__name__)
PARIS = ZoneInfo("Europe/Paris")
ACCEPTES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif", "application/pdf"}
NATURES = {"achat": "achat", "frais": "frais", "honoraires": "honoraires", "vente": "vente", "salaire": "salaire"}
# Sources dossier (A TRAITER) : la pièce est proposée À valider, le fichier reste dans
# le dossier ; à la validation il est rangé, puis retiré de la source (déplacé, Seb 16/12).
# Les sous-dossiers sont lus aussi.
FOLDER_SOURCES = ("docs", "drive")
# « + › Choisir sur un drive » (Seb, 16/12) : les fichiers choisis à la main sont notés
# comme vus par un import caché de l'école, jamais montré ni passé.
PICKED = "picked"
# Le dossier d'entrée « À traiter » de l'école (Seb, 17/12) : un seul, pour toutes les
# saisons ; un import caché qui ne fait que retenir où il est (Docs ou un drive).
INBOX_KINDS = {"inbox_docs": "docs", "inbox_drive": "drive"}
HIDDEN = (PICKED, *INBOX_KINDS)
MAX_DEPTH = 5  # sous-dossiers lus dans une source dossier
MAX_PAR_PASSAGE = 50  # le reste au passage suivant (lecture des pièces payante)
MAX_EMPREINTES = 30  # fichiers de À traiter téléchargés par affichage pour leur empreinte (le reste à l'affichage suivant)
# L'empreinte d'un fichier de À traiter, par clé et date de modification : calculée une fois.
_EMPREINTES: dict[tuple[str, str | None], str] = {}


@dataclass
class SourceFile:
    key: str  # unique dans la source : chemin, identifiant du mail
    name: str
    modified: datetime | None
    read: Callable[[], bytes]
    # Où est le fichier quand il n'y a pas de destination (lien de la pièce).
    link: dict = field(default_factory=dict)
    mime: str = ""
    # Date de la pièce quand la source la connaît (versement HelloAsso).
    day: date | None = None
    nature: str | None = None  # imposée par la source (mail : d'après l'expéditeur)
    # Dernier tri, une fois le fichier lu : (db, rule, contenu, mime, nom) →
    # garder ? (mail : la pièce jointe montre-t-elle un montant…).
    check: Callable | None = None
    # Vente reconstituée (HelloAsso) : (compte, montant, formules) par ligne.
    sale_lines: list | None = None
    supplier: str | None = None
    description: str = ""


class SkipRule(Exception):
    """L'import ne peut pas passer (source injoignable…) : message montré."""


def mime_of(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def due(rule: AutoImportRule, now: datetime) -> bool:
    """L'heure de cet import est-elle venue ? `now` en UTC."""
    if not rule.active:
        return False
    last = rule.last_run_at.replace(tzinfo=timezone.utc) if rule.last_run_at and rule.last_run_at.tzinfo is None else rule.last_run_at
    if rule.frequency == "hourly":
        return last is None or now - last >= timedelta(minutes=55)
    local = now.astimezone(PARIS)
    try:
        h, m = (int(x) for x in (rule.at_time or "07:00").split(":"))
        at = time(h, m)
    except ValueError:
        at = time(7, 0)
    if local.time() < at:
        return False
    last_local = last.astimezone(PARIS) if last else None
    if rule.frequency == "weekly":
        return last_local is None or local - last_local >= timedelta(days=7) - timedelta(hours=1)
    if rule.frequency == "monthly":
        return last_local is None or (last_local.year, last_local.month) != (local.year, local.month)
    return last_local is None or last_local.date() != local.date() or last_local.time() < at


class AutoImport:
    def __init__(self, notes, documents, drives=None, sources: dict | None = None) -> None:
        self.notes = notes
        self.documents = documents
        self.drives = drives
        # Sources en plus (mail, helloasso) : kind → fonction(db, rule) → [SourceFile].
        self.sources = sources or {}

    # --- Les imports d'une école ------------------------------------------

    @staticmethod
    def rules(db: Session, org_id: int) -> list[AutoImportRule]:
        return list(db.scalars(
            select(AutoImportRule).where(AutoImportRule.organization_id == org_id, AutoImportRule.source_kind.not_in(HIDDEN))
            .order_by(AutoImportRule.id)
        ))

    @staticmethod
    def rule(db: Session, org_id: int, rule_id: int) -> AutoImportRule:
        rule = db.get(AutoImportRule, rule_id)
        if rule is None or rule.organization_id != org_id or rule.source_kind in HIDDEN:
            raise LookupError("Import introuvable.")
        return rule

    @staticmethod
    def counts(db: Session, org_id: int) -> dict[int, int]:
        rows = db.execute(
            select(AutoImportSeen.rule_id, func.count(AutoImportSeen.note_id))
            .join(AutoImportRule, AutoImportRule.id == AutoImportSeen.rule_id)
            .where(AutoImportRule.organization_id == org_id, AutoImportSeen.note_id.is_not(None))
            .group_by(AutoImportSeen.rule_id)
        )
        return {rule_id: n for rule_id, n in rows}

    @staticmethod
    def note_ids(db: Session, rule: AutoImportRule) -> list[int]:
        return list(db.scalars(
            select(AutoImportSeen.note_id).where(AutoImportSeen.rule_id == rule.id, AutoImportSeen.note_id.is_not(None))
            .order_by(AutoImportSeen.id)
        ))

    def delete(self, db: Session, org_id: int, rule_id: int) -> None:
        """Efface l'import et ce qu'il a vu ; jamais les pièces (§3)."""
        rule = self.rule(db, org_id, rule_id)
        for seen in db.scalars(select(AutoImportSeen).where(AutoImportSeen.rule_id == rule.id)):
            db.delete(seen)
        db.delete(rule)
        db.commit()

    # --- Membres au nom desquels l'appli agit -----------------------------

    @staticmethod
    def _membre(rule: AutoImportRule):
        from notes_frais.ports import Membre

        return Membre(person_id=rule.created_by or 0, org_id=rule.organization_id, nom="Importation automatique de pièces",
                      est_tresorier=True)

    @staticmethod
    def _docs_member(rule: AutoImportRule):
        return AutoImport._member(rule.organization_id, rule.created_by or 0)

    @staticmethod
    def _member(org_id: int, person_id: int):
        from documents.ports import Member

        return Member(person_id=person_id, org_id=org_id, display_name="Importation automatique de pièces",
                      is_admin=True, groups=frozenset({"role:admin", "role:tresorier"}), writes_closed_periods=True)

    def rename(self, db: Session, org_id: int, link: dict, name: str) -> dict | None:
        """Renomme sur place le fichier d'une pièce reliée (port `renommer` de
        Pièces) : Docs ou drive, « nom (2) » si le nom est pris ; le nouveau
        lien et `name`, None si le fichier n'est plus là."""
        if link.get("doc_node_id"):
            from documents.models import DocNode
            from drives.providers import free_name

            node = db.get(DocNode, link["doc_node_id"])
            if node is None or node.org_id != org_id or node.deleted_at is not None:
                return None
            taken = set(db.scalars(select(DocNode.name).where(
                DocNode.org_id == org_id, DocNode.space == node.space, DocNode.parent_id == node.parent_id,
                DocNode.owner_person_id == node.owner_person_id, DocNode.deleted_at.is_(None), DocNode.id != node.id,
            )))
            name = free_name(name, taken)
            if name != node.name:
                self.documents.update(db, self._member(org_id, node.owner_person_id or node.created_by or 0), node.id, name=name)
            return {"doc_node_id": node.id, "name": name}
        if link.get("drive_id") and link.get("drive_path") and self.drives is not None:
            path = self.drives.call(db, org_id, link["drive_id"], lambda c: c.rename(link["drive_path"], name))
            return {"drive_id": link["drive_id"], "drive_path": path, "name": path.rpartition("/")[2]}
        return None

    # --- Sources ----------------------------------------------------------

    def _docs_files(self, db: Session, rule: AutoImportRule) -> list[SourceFile]:
        from documents.models import KIND_FILE, DocNode

        folder = db.get(DocNode, rule.source_ref or 0)
        if folder is None or folder.org_id != rule.organization_id or folder.deleted_at is not None:
            raise SkipRule("Le dossier source n'existe plus dans Docs.")
        member = self._docs_member(rule)
        files, folders = [], [folder.id]
        while folders:
            parent = folders.pop(0)
            folders += db.scalars(select(DocNode.id).where(
                DocNode.parent_id == parent, DocNode.kind != KIND_FILE, DocNode.deleted_at.is_(None),
            ).order_by(DocNode.name))
            files += self._docs_folder_files(db, member, parent)
        return files

    def _docs_folder_files(self, db: Session, member, parent: int) -> list[SourceFile]:
        from documents.models import KIND_FILE, DocNode

        files = []
        for node in db.scalars(select(DocNode).where(
            DocNode.parent_id == parent, DocNode.kind == KIND_FILE, DocNode.deleted_at.is_(None),
        ).order_by(DocNode.id)):
            def read(node_id=node.id):
                chemin, _, _ = self.documents.content(db, member, node_id)
                return chemin.read_bytes()

            files.append(SourceFile(
                key=f"docs:{node.id}", name=node.name, modified=node.updated_at or node.created_at, read=read,
                link={"doc_node_id": node.id}, mime=node.mime or mime_of(node.name),
            ))
        return files

    def _drive_files(self, db: Session, rule: AutoImportRule) -> list[SourceFile]:
        if self.drives is None or rule.source_ref is None:
            raise SkipRule("Le drive n'est pas connecté.")
        drive_id, org_id = rule.source_ref, rule.organization_id

        def walk(c, path: str, depth: int = 0) -> list:
            entries = c.list(path)
            return [e for e in entries if not e.is_dir] + [
                f for e in entries if e.is_dir and depth < MAX_DEPTH for f in walk(c, e.path, depth + 1)]

        try:
            entries = self.drives.call(db, org_id, drive_id, lambda c: walk(c, rule.source_path))
        except Exception as erreur:
            raise SkipRule(f"Le drive ne répond pas : {erreur}") from erreur
        files = []
        for e in entries:

            def read(path=e.path):
                return self.drives.call(db, org_id, drive_id, lambda c: c.read(path))

            files.append(SourceFile(
                key=f"drive:{drive_id}:{e.path}", name=e.name, modified=e.modified, read=read,
                link={"drive_id": drive_id, "drive_path": e.path}, mime=mime_of(e.name),
            ))
        return files

    def _files(self, db: Session, rule: AutoImportRule) -> list[SourceFile]:
        kind = INBOX_KINDS.get(rule.source_kind, rule.source_kind)
        if kind == "docs":
            return self._docs_files(db, rule)
        if kind == "drive":
            return self._drive_files(db, rule)
        source = self.sources.get(rule.source_kind)
        if source is None and rule.source_kind == "helloasso":
            raise SkipRule("HelloAsso n'est pas allumé pour cette école.")
        if source is None:
            raise SkipRule("Cette source n'est pas encore proposée.")
        return source(db, rule)

    # --- Destination ------------------------------------------------------

    def _deposit(self, db: Session, rule: AutoImportRule, f: SourceFile, content: bytes) -> dict:
        """Une copie dans la destination ; le lien de la pièce."""
        if rule.target_kind == "docs":
            from documents.models import DocNode

            folder = db.get(DocNode, rule.target_ref or 0)
            if folder is None or folder.org_id != rule.organization_id or folder.deleted_at is not None:
                raise SkipRule("Le dossier de destination n'existe plus dans Docs.")
            node = self.documents.upload(db, self._docs_member(rule), folder.space, folder.id, f.name, io.BytesIO(content))
            return {"doc_node_id": node["id"]}
        if rule.target_kind == "drive":
            if self.drives is None or rule.target_ref is None:
                raise SkipRule("Le drive de destination n'est pas connecté.")
            path = self.drives.call(
                db, rule.organization_id, rule.target_ref,
                lambda c: c.write(rule.target_path, f.name, content, f.mime or mime_of(f.name)),
            )
            return {"drive_id": rule.target_ref, "drive_path": path}
        if not f.link:
            raise SkipRule("Cette source demande une destination.")
        return f.link

    # --- Saison -----------------------------------------------------------

    @staticmethod
    def _season(db: Session, rule: AutoImportRule) -> tuple[date, date] | None:
        if rule.season_id is None:
            return None
        from saisons.models import Saison
        from saisons.portee import toutes_saisons

        with toutes_saisons(db):
            saison = db.get(Saison, rule.season_id)
        return (saison.date_debut, saison.date_fin) if saison is not None else None

    # --- Le passage -------------------------------------------------------

    def run(self, db: Session, rule: AutoImportRule) -> int:
        """Le passage de cet import ; le nombre de pièces créées. Le message
        du passage est gardé sur l'import (`last_message`)."""
        created = 0
        try:
            created = self._run(db, rule)
            rule.last_message = (
                "Rien de nouveau" if created == 0 else f"{created} nouvelle{'s' if created > 1 else ''} "
                f"pièce{'s' if created > 1 else ''}, À valider dans Pièces"
            )
        except SkipRule as erreur:
            db.rollback()
            rule.last_message = str(erreur)[:300]
        rule.last_run_at = datetime.now(timezone.utc)
        db.commit()
        return created

    def _run(self, db: Session, rule: AutoImportRule) -> int:
        files = self._files(db, rule)
        seen = set(db.scalars(select(AutoImportSeen.source_key).where(AutoImportSeen.rule_id == rule.id)))
        # Déjà traité depuis À traiter (une pièce existe) : pas une deuxième fois.
        if rule.source_kind in FOLDER_SOURCES:
            seen |= self._seen_keys(db, rule.organization_id, [f.key for f in files])
        hashes = set(db.scalars(select(AutoImportSeen.sha256).where(
            AutoImportSeen.rule_id == rule.id, AutoImportSeen.sha256.is_not(None))))
        season = self._season(db, rule)
        created, done = 0, 0
        for f in files:
            if f.key in seen or done >= MAX_PAR_PASSAGE:
                continue
            day = f.day or (f.modified.date() if f.modified else None)
            if season and day and not (season[0] <= day <= season[1]):
                self._seen(db, rule, f.key, None, None)
                continue
            done += 1
            mime = f.mime or mime_of(f.name)
            if mime not in ACCEPTES:
                self._seen(db, rule, f.key, None, None)
                continue
            try:
                content = f.read()
            except Exception:
                logger.exception("Import auto %s : %s illisible", rule.id, f.key)
                continue
            sha = hashlib.sha256(content).hexdigest()
            if f.check is not None and not f.check(db, rule, content, mime, f.name):
                self._seen(db, rule, f.key, sha, None)
                continue
            if sha in hashes:  # le même fichier, déplacé ou renommé
                self._seen(db, rule, f.key, sha, None)
                continue
            if f.sale_lines is not None:
                note = self._sale(db, rule, f, content, mime)
                self._seen(db, rule, f.key, sha, getattr(note, "id", None))
                hashes.add(sha)
                created += 1
                continue
            # Source dossier : une copie de travail, le fichier attend dans la source jusqu'à la validation.
            link = None if rule.source_kind in FOLDER_SOURCES else self._deposit(db, rule, f, content)
            note = self.notes.etablir(
                db, self._membre(rule), nature=f.nature or NATURES.get(rule.nature) or "achat",
                fichier=(content, f.name, mime), jour=f.day, lien=link,
            )
            self._seen(db, rule, f.key, sha, getattr(note, "id", None))
            hashes.add(sha)
            created += 1
        return created

    # --- Après la validation --------------------------------------------------

    def filed(self, db: Session, note) -> None:
        """Port `on_filed` de Pièces : la pièce vient d'être rangée ; ses
        fichiers venus d'une source dossier en sont retirés (corbeille de Docs
        ou du drive) : le fichier est déplacé, pas copié (Seb, 16/12)."""
        rows = db.execute(select(AutoImportSeen.source_key, AutoImportRule).join(
            AutoImportRule, AutoImportRule.id == AutoImportSeen.rule_id,
        ).where(AutoImportSeen.note_id == note.id, AutoImportRule.organization_id == note.org_id,
                AutoImportRule.source_kind.in_((*FOLDER_SOURCES, *HIDDEN)))).all()
        for key, rule in rows:
            kind, _, rest = key.partition(":")
            try:
                if kind == "docs":
                    self.documents.delete(db, self._docs_member(rule), int(rest))
                elif kind == "drive" and self.drives is not None:
                    drive_id, _, path = rest.partition(":")
                    self.drives.call(db, note.org_id, int(drive_id), lambda c, path=path: c.trash(path))
            except Exception:
                db.rollback()
                logger.exception("Import auto %s : %s non retiré de la source", rule.id, key)

    @staticmethod
    def replaced(db: Session, old_id: int, new_id: int) -> None:
        """Port `on_replaced` de Pièces : « Relire le fichier » a refait la
        pièce ; son fichier source reste traité, par la nouvelle."""
        for row in db.scalars(select(AutoImportSeen).where(AutoImportSeen.note_id == old_id)):
            row.note_id = new_id
        db.commit()

    # --- Choisir sur un drive ---------------------------------------------------

    def browse(self, db: Session, org_id: int, drive_id: int | None, folder: str) -> dict:
        """Un dossier de Docs (`drive_id` nul, `folder` = identifiant du
        dossier, "" la racine) ou d'un drive (`folder` = chemin) : ses
        sous-dossiers et ses fichiers, « déjà une pièce » quand un import l'a
        déjà pris (Seb, 16/12)."""
        if drive_id is None:
            folders, files = self._docs_browse(db, org_id, int(folder) if folder else None)
        else:
            if self.drives is None:
                raise LookupError("Drive introuvable.")
            entries = self.drives.call(db, org_id, drive_id, lambda c: c.list(folder))
            folders = [{"ref": e.path, "name": e.name} for e in entries if e.is_dir]
            files = [{"key": f"drive:{drive_id}:{e.path}", "name": e.name} for e in entries
                     if not e.is_dir and mime_of(e.name) in ACCEPTES]
        seen = self._seen_keys(db, org_id, [f["key"] for f in files])
        return {"folders": folders, "files": [{**f, "done": f["key"] in seen} for f in files]}

    def _docs_browse(self, db: Session, org_id: int, parent: int | None) -> tuple[list, list]:
        from documents.models import KIND_FILE, KIND_FOLDER, DocNode

        query = select(DocNode).where(DocNode.org_id == org_id, DocNode.deleted_at.is_(None),
                                      DocNode.space.in_(("public", "private")))
        query = query.where(DocNode.parent_id == parent) if parent else query.where(DocNode.parent_id.is_(None))
        nodes = list(db.scalars(query.order_by(DocNode.name)))
        folders = [{"ref": str(n.id), "name": n.name} for n in nodes if n.kind == KIND_FOLDER]
        files = [{"key": f"docs:{n.id}", "name": n.name} for n in nodes
                 if n.kind == KIND_FILE and (n.mime or mime_of(n.name)) in ACCEPTES]
        return folders, files

    @staticmethod
    def _seen_keys(db: Session, org_id: int, keys: list[str]) -> set[str]:
        if not keys:
            return set()
        from notes_frais.models import Depense, NoteFrais, PieceJustificative

        # Une pièce annulée ne compte plus : son fichier peut être traité de nouveau (Seb, 17/12).
        # La pièce doit porter ce fichier : la base redonne le numéro d'une pièce annulée à la suivante.
        return set(db.scalars(select(AutoImportSeen.source_key).join(
            AutoImportRule, AutoImportRule.id == AutoImportSeen.rule_id,
        ).join(NoteFrais, NoteFrais.id == AutoImportSeen.note_id).join(
            Depense, Depense.note_id == NoteFrais.id,
        ).join(PieceJustificative, (PieceJustificative.depense_id == Depense.id)
               & (PieceJustificative.sha256 == AutoImportSeen.sha256)).where(
            AutoImportRule.organization_id == org_id, AutoImportSeen.source_key.in_(keys))))

    def _picked_rule(self, db: Session, membre) -> AutoImportRule:
        rule = db.scalar(select(AutoImportRule).where(
            AutoImportRule.organization_id == membre.org_id, AutoImportRule.source_kind == PICKED))
        if rule is None:
            rule = AutoImportRule(organization_id=membre.org_id, name="Choisi sur un drive", active=False,
                                  source_kind=PICKED, created_by=membre.person_id)
            db.add(rule)
            db.commit()
        return rule

    def pick(self, db: Session, membre, keys: list[str]) -> list[int]:
        """« Créer N pièces » : chaque fichier choisi devient une pièce À
        valider, nature proposée par la lecture. Le fichier reste où il est ;
        à la validation la pièce est rangée et le fichier quitte son dossier
        (déplacé, `filed`). Déjà pris : passé. Rend les pièces créées."""
        rule = self._picked_rule(db, membre)
        done = self._seen_keys(db, membre.org_id, keys)
        created, lus = [], set()
        for key in dict.fromkeys(keys):
            if key in done:
                continue
            name, content = self._read_key(db, membre.org_id, rule, key)
            sha = hashlib.sha256(content).hexdigest()
            # Le même fichier, même renommé, déjà une pièce ou deux fois dans le lot : pas lu (Seb, 17/12).
            if sha in lus or self._pieces_par_empreinte(db, membre.org_id, {sha}):
                continue
            lus.add(sha)
            note = self.notes.etablir(db, membre, fichier=(content, name, mime_of(name)))
            note_id = getattr(note, "id", None)
            if note_id is None and getattr(note, "note", None) is not None:
                note_id = note.note.id  # une preuve de virement rejoint la pièce qu'elle paie
            self._seen(db, rule, key, hashlib.sha256(content).hexdigest(), note_id)
            if note_id is not None:
                created.append(note_id)
        return list(dict.fromkeys(created))

    def read_key(self, db: Session, membre, key: str) -> tuple[str, bytes]:
        """Le nom et le contenu d'un fichier de Docs ou d'un drive de l'école."""
        return self._read_key(db, membre.org_id, self._picked_rule(db, membre), key)

    def _read_key(self, db: Session, org_id: int, rule: AutoImportRule, key: str) -> tuple[str, bytes]:
        kind, _, rest = key.partition(":")
        if kind == "docs":
            from documents.models import DocNode

            node = db.get(DocNode, int(rest)) if rest.isdigit() else None
            if node is None or node.org_id != org_id or node.deleted_at is not None:
                raise LookupError("Fichier introuvable dans Docs.")
            chemin, _, _ = self.documents.content(db, self._docs_member(rule), node.id)
            return node.name, chemin.read_bytes()
        drive_id, _, path = rest.partition(":")
        if kind != "drive" or not drive_id.isdigit() or self.drives is None:
            raise LookupError("Fichier introuvable.")
        content = self.drives.call(db, org_id, int(drive_id), lambda c: c.read(path))
        return path.rpartition("/")[2], content

    # --- À traiter (Seb, 17/12) -----------------------------------------------

    @staticmethod
    def inbox(db: Session, org_id: int) -> AutoImportRule | None:
        return db.scalar(select(AutoImportRule).where(
            AutoImportRule.organization_id == org_id, AutoImportRule.source_kind.in_(INBOX_KINDS)))

    def set_inbox(self, db: Session, membre, drive_id: int | None, folder_id: int | None, path: str) -> AutoImportRule:
        """Règle le dossier d'entrée : un dossier de Docs (`folder_id`) ou d'un
        drive (`drive_id`, `path`)."""
        if drive_id is None:
            from documents.models import KIND_FOLDER, DocNode

            node = db.get(DocNode, folder_id or 0)
            if node is None or node.org_id != membre.org_id or node.kind != KIND_FOLDER or node.deleted_at is not None:
                raise LookupError("Dossier introuvable dans Docs.")
            kind, ref, path = "inbox_docs", node.id, path
        else:
            if self.drives is None or self.drives.account(db, membre.org_id, drive_id) is None:
                raise LookupError("Drive introuvable.")
            kind, ref = "inbox_drive", drive_id
        rule = self.inbox(db, membre.org_id)
        if rule is None:
            rule = AutoImportRule(organization_id=membre.org_id, name="À traiter", active=False,
                                  created_by=membre.person_id)
            db.add(rule)
        rule.source_kind, rule.source_ref, rule.source_path = kind, ref, path.strip("/")
        db.commit()
        return rule

    def inbox_created(self, db: Session, membre, drive_id: int, path: str) -> None:
        """Port `on_inbox_created` de Pièces : le rangement proposé vient de
        créer A TRAITER sur un drive ; il devient le dossier d'entrée s'il n'y
        en a pas encore (Seb, 17/12)."""
        if self.inbox(db, membre.org_id) is None:
            try:
                self.set_inbox(db, membre, drive_id, None, path)
            except LookupError:  # drive inconnu ici : le rangement se fait quand même
                db.rollback()

    def to_treat(self, db: Session, org_id: int) -> dict:
        """La puce À traiter : les fichiers du dossier d'entrée, et ceux des
        sources dossier des imports, qui ne sont pas encore une pièce ; sans
        rien lire. `place` : le dossier d'entrée, None s'il n'est pas choisi."""
        rule = self.inbox(db, org_id)
        sources = ([rule] if rule else []) + [
            r for r in self.rules(db, org_id) if r.active and r.source_kind in FOLDER_SOURCES]
        files, errors = [], []
        for source in sources:
            try:
                found = [f for f in self._files(db, source) if (f.mime or mime_of(f.name)) in ACCEPTES]
            except SkipRule as erreur:
                errors.append(f"{self._place(db, source)} : {erreur}")
                continue
            done = self._seen_keys(db, org_id, [f.key for f in found])
            if source is not rule:
                done |= set(db.scalars(select(AutoImportSeen.source_key).where(AutoImportSeen.rule_id == source.id)))
            place = self._place(db, source)
            files += [{"key": f.key, "name": f.name, "place": place,
                       "modified": f.modified.isoformat() if f.modified else None, "file": f}
                      for f in found if f.key not in done]
        unique = list({f["key"]: f for f in files}.values())
        self._marquer_doublons(db, org_id, unique)
        return {"place": self._place(db, rule) if rule else None, "drive_id": rule.source_ref if rule and
                rule.source_kind == "inbox_drive" else None, "files": unique, "errors": errors}

    def _marquer_doublons(self, db: Session, org_id: int, files: list[dict]) -> None:
        """Doublon certain (Seb, 17/12) : même contenu octet par octet, quel
        que soit le nom. Un fichier déjà devenu pièce porte `already` (la
        pièce), une deuxième copie dans À traiter `copy_of` (le nom de la
        première) ; ni l'un ni l'autre n'est lu. L'empreinte se calcule en
        téléchargeant le fichier, une fois (`_EMPREINTES`)."""
        lus = 0
        for f in files:
            source = f.pop("file")
            cle = (f["key"], f["modified"])
            sha = _EMPREINTES.get(cle) if f["modified"] else None  # sans date, le fichier a pu changer
            if sha is None and lus < MAX_EMPREINTES:
                lus += 1
                try:
                    sha = hashlib.sha256(source.read()).hexdigest()
                except Exception:
                    logger.exception("À traiter : %s illisible pour son empreinte", f["key"])
                if sha and f["modified"]:
                    _EMPREINTES[cle] = sha
            f["sha"] = sha
        pieces = self._pieces_par_empreinte(db, org_id, {f["sha"] for f in files if f["sha"]})
        premiers: dict[str, str] = {}
        for f in files:
            sha = f.pop("sha")
            f["already"] = pieces.get(sha) if sha else None
            f["copy_of"] = None
            if sha and not f["already"]:
                if sha in premiers:
                    f["copy_of"] = premiers[sha]
                else:
                    premiers[sha] = f["name"]

    @staticmethod
    def _pieces_par_empreinte(db: Session, org_id: int, shas: set[str]) -> dict[str, dict]:
        """Les pièces (pas refusées) qui portent un fichier de ce contenu."""
        if not shas:
            return {}
        from notes_frais.models import REFUSEE, Depense, NoteFrais, PieceJustificative

        rows = db.execute(select(PieceJustificative.sha256, NoteFrais.titre, Depense.date).join(
            Depense, Depense.id == PieceJustificative.depense_id).join(NoteFrais, NoteFrais.id == Depense.note_id).where(
            NoteFrais.org_id == org_id, NoteFrais.statut != REFUSEE, PieceJustificative.sha256.in_(shas)))
        return {sha: {"title": titre, "date": jour.isoformat()} for sha, titre, jour in rows}

    # --- Nouveaux fichiers ------------------------------------------------------

    def pending(self, db: Session, org_id: int) -> list[dict]:
        """Les nouveaux fichiers des sources dossier (Seb, 16/12) : listés sans
        rien lire ni créer, pour la ligne « N nouveaux fichiers dans … ›
        Importer » en haut de Pièces. Une source injoignable est passée."""
        result = []
        for rule in self.rules(db, org_id):
            if not rule.active or rule.source_kind not in FOLDER_SOURCES:
                continue
            try:
                files = self._files(db, rule)
            except SkipRule:
                continue
            seen = set(db.scalars(select(AutoImportSeen.source_key).where(AutoImportSeen.rule_id == rule.id)))
            seen |= self._seen_keys(db, org_id, [f.key for f in files])
            count = sum(1 for f in files if f.key not in seen and (f.mime or mime_of(f.name)) in ACCEPTES)
            if count:
                result.append({"rule_id": rule.id, "name": rule.name, "place": self._place(db, rule), "count": count})
        return result

    def _place(self, db: Session, rule: AutoImportRule) -> str:
        """« kDrive › A TRAITER » : où sont les nouveaux fichiers."""
        if INBOX_KINDS.get(rule.source_kind, rule.source_kind) == "docs":
            from documents.models import DocNode

            names, node = [], db.get(DocNode, rule.source_ref or 0)
            while node is not None:
                names.insert(0, node.name)
                node = db.get(DocNode, node.parent_id) if node.parent_id else None
            return " › ".join(["Docs", *names])
        from drives.providers import shown_parts

        account = self.drives.account(db, rule.organization_id, rule.source_ref) if self.drives is not None else None
        parts = shown_parts(account.provider if account else "", rule.source_path)
        return " › ".join([account.name if account else "Drive", *parts])

    def _sale(self, db: Session, rule: AutoImportRule, f: SourceFile, content: bytes, mime: str):
        """Une vente reconstituée : le PDF n'est déposé que s'il y a une
        destination ; sans, la pièce garde le détail sans fichier (§4.2)."""
        link = self._deposit(db, rule, f, content) if rule.target_kind != "none" else None
        return self.notes.etablir(
            db, self._membre(rule), nature="vente", fichier=(content, f.name, mime) if link else None, lien=link,
            jour=f.day, lignes=[(account, amount) for account, amount, _ in f.sale_lines] or None,
            fournisseur=f.supplier, description=f.description, lire=False,
        )

    @staticmethod
    def _seen(db: Session, rule: AutoImportRule, key: str, sha: str | None, note_id: int | None) -> None:
        seen = db.scalar(select(AutoImportSeen).where(AutoImportSeen.rule_id == rule.id, AutoImportSeen.source_key == key[:500]))
        if seen is None:
            db.add(AutoImportSeen(rule_id=rule.id, source_key=key[:500], sha256=sha, note_id=note_id))
        else:  # traité de nouveau après une pièce annulée
            seen.sha256, seen.note_id, seen.seen_at = sha, note_id, datetime.now(timezone.utc)
        db.commit()

    def run_due(self, db: Session, now: datetime | None = None) -> int:
        """Tous les imports dont l'heure est venue (boucle du serveur)."""
        now = now or datetime.now(timezone.utc)
        total = 0
        from registry.activation import disabled

        for rule in list(db.scalars(select(AutoImportRule).where(AutoImportRule.active.is_(True)))):
            if "auto_import" in disabled(db, rule.organization_id):
                continue
            if due(rule, now):
                try:
                    total += self.run(db, rule)
                except Exception:
                    db.rollback()
                    logger.exception("Import auto %s : passage impossible", rule.id)
        return total
