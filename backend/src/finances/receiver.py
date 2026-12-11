"""Routes REST du module finances (/finances/...). Qui appelle est
fourni par l'appli hôte (`current_member`, une dépendance FastAPI qui
renvoie un `Member`) ; les droits sont vérifiés par le service."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from db import get_db

from .accounting import Accounting, AccountingError
from .ag_documents import AgDocuments
from .ai import AnalysisError
from .written_report import WrittenReports
from .assemblies import PPTX, AssemblyError, AssemblyNotFoundError, GeneralAssemblies
from .bank import Bank, BankError
from .exports import to_pdf, to_xlsx
from .forecasts import ForecastError, ForecastNotFoundError, Forecasts
from .ports import Member, Season
from .reports import FinancialReports, ReportError, ReportNotFoundError
from .service import AccountNotFoundError, Finances


class ReportRequest(BaseModel):
    """Corps de POST /finances/reports et PUT /finances/reports/{id}.
    state : "brouillon", "valide" ou "officiel" ; model : clé de ai.MODELS."""

    seasonId: int | None = None
    name: str
    state: str = "brouillon"
    prompt: str = ""
    model: str | None = None


class RunRequest(BaseModel):
    """Corps de POST /finances/reports/{id}/run : consignes et modèle du
    calcul (enregistrés dans le bilan)."""

    prompt: str | None = None
    model: str | None = None


class ForecastRequest(BaseModel):
    """Corps de POST /finances/forecasts et PUT /finances/forecasts/{id} :
    comme ReportRequest, plus startDate (AAAA-MM-JJ, vide pour le dernier
    jour connu des comptes)."""

    seasonId: int | None = None
    name: str
    state: str = "brouillon"
    prompt: str = ""
    model: str | None = None
    startDate: str | None = None


class ForecastRunRequest(BaseModel):
    """Corps de POST /finances/forecasts/{id}/run : champs du formulaire,
    enregistrés avant le calcul."""

    name: str | None = None
    state: str | None = None
    prompt: str | None = None
    model: str | None = None
    startDate: str | None = None


class ParamsRequest(BaseModel):
    """Corps de PUT /finances/forecasts/{id}/params : position des curseurs."""

    params: dict[str, float]


class ModelRequest(BaseModel):
    """Corps de PUT /finances/assemblies/{id}/model : PowerPoint à copier
    comme modèle de l'AG. kind : "modele", "genere" ou "modifie" d'une autre
    AG (sourceId), ou "general" (modèle général de l'organisation)."""

    sourceId: int | None = None
    kind: str


class ConnectRequest(BaseModel):
    """Corps de POST /finances/bank/connect : la banque (nom exact de la
    liste) et l'espace, "personal" (particuliers) ou "business" (pros)."""

    bank: str
    psuType: str = "personal"


class FollowRequest(BaseModel):
    """Corps de PUT /finances/bank/accounts : les comptes suivis (uid)."""

    uids: list[str]


class RenameRequest(BaseModel):
    """Corps de PUT /finances/accounts/{id} : nom et/ou numéro au Grand livre
    (absent = inchangé)."""

    name: str | None = None
    ledgerNumber: str | None = None


class ProposedAccountsRequest(BaseModel):
    """Corps de POST /finances/chart/proposals : les propositions cochées
    ({parentId, key, label}) ; de DELETE : les comptes créés à annuler ({id, parentId})."""

    items: list[dict]


class ChartAccountRequest(BaseModel):
    """Corps de POST /finances/chart et PUT /finances/chart/{id} : un compte
    du plan (spec §8.2)."""

    number: str
    label: str
    nature: str | None = None
    natureLabel: str | None = None  # nature libre (Seb, 10/11), "" pour l'enlever
    event: str | None = None
    keywords: list[str] = []
    active: bool | None = None


class LevelRequest(BaseModel):
    """Corps de PUT /finances/chart/level : "simple" ou "complet"."""

    level: str


class BaseRequest(BaseModel):
    """Corps de PUT /finances/chart/base : "associatif" ou "general"."""

    base: str


class WriteRequest(BaseModel):
    """Corps de POST /finances/reports/{id}/rapport : consignes et modèle."""

    prompt: str = ""
    model: str | None = None


class CorrectionRequest(BaseModel):
    """Corps de POST /finances/reports/{id}/rapport/correction : ce qu'il faut changer."""

    instruction: str


class ResetSeasonRequest(BaseModel):
    confirm: str  # le nom de la saison, retapé
    snapshotId: int | None = None  # la copie du plan à remettre (sinon la dernière)


class SnapshotRequest(BaseModel):
    """Corps de POST /finances/chart/snapshot : le commentaire du journal."""

    comment: str = ""


class YearEndChoice(BaseModel):
    key: str
    keep: bool | None = None
    years: int | None = None


class YearEndRequest(BaseModel):
    items: list[YearEndChoice] = []


class ManualEntryRequest(BaseModel):
    date: str
    label: str
    debitAccountId: int
    creditAccountId: int
    amount: float


class NoteRequest(BaseModel):
    note: str


class BudgetRequest(BaseModel):
    lines: dict[str, float | None]


class DocumentChoicesRequest(BaseModel):
    """Corps de PUT /finances/seasons/{id}/documents : cases et natures (§8.10, étape 6)."""

    items: list[dict]


class OperationIdsRequest(BaseModel):
    operationIds: list[int]


class ConfirmAccountsRequest(BaseModel):
    operationIds: list[int]
    accountId: int


class OpeningRequest(BaseModel):
    """Corps de PUT /finances/opening-balances/{season_id} : un solde par compte."""

    accounts: list[dict]


class LinesRequest(BaseModel):
    """Corps de PUT /finances/operations/{id}/accounts : la ventilation
    confirmée ({accountId, amount en euros}) ; une seule ligne = tout le
    montant ; vide = compte retiré."""

    lines: list[dict]


class CashLineRequest(BaseModel):
    """Corps de POST /finances/cash : une ligne de caisse (spec §8.5)."""

    date: str
    label: str
    amount: float
    accountId: int | None = None
    transferOperationId: int | None = None
    docNodeId: int | None = None


def _http(error: Exception) -> HTTPException:
    if isinstance(error, ReportNotFoundError):
        return HTTPException(status_code=404, detail="Bilan inconnu")
    if isinstance(error, AssemblyNotFoundError):
        return HTTPException(status_code=404, detail="Introuvable")
    if isinstance(error, ForecastNotFoundError):
        return HTTPException(status_code=404, detail="Prévisionnel inconnu")
    if isinstance(error, PermissionError):
        return HTTPException(status_code=403, detail=str(error))
    return HTTPException(status_code=400, detail=str(error))


class FinancesReceiver:
    def __init__(
        self,
        client: Finances,
        app: FastAPI,
        current_member: Callable[..., Member],
        seasons: Callable[[Session, int], list[Season]],
        reports: FinancialReports | None = None,
        assemblies: GeneralAssemblies | None = None,
        forecasts: Forecasts | None = None,
        bank: Bank | None = None,
        org_url: Callable[[Session, int | None], str] | None = None,
        accounting: Accounting | None = None,
        ag_documents: AgDocuments | None = None,
        written_reports: WrittenReports | None = None,
        preview: Callable[[str, bytes, str, str], dict] | None = None,
    ) -> None:
        """seasons(db, org_id) : les saisons de l'organisation (période
        « Saisons » du graphique) ; reports : sous-module Bilan ; assemblies :
        sous-module Assemblée générale ; forecasts : sous-module Prévisionnel."""
        self.client = client
        self.app = app
        self.current_member = current_member
        self.seasons = seasons
        self.reports = reports
        self.assemblies = assemblies
        self.forecasts = forecasts
        self.bank = bank
        # org_url(db, org_id) : l'adresse de l'appli de l'organisation, où
        # revenir après la banque.
        self.org_url = org_url
        self.accounting = accounting
        self.ag_documents = ag_documents
        self.written_reports = written_reports
        # preview(nom, contenu, adresse de l'API, utilisateur) : configuration
        # de l'aperçu OnlyOffice en lecture seule, sans ranger le fichier dans
        # Docs (Seb 13/11) ; None si l'hôte n'a pas d'éditeur.
        self.preview = preview
        self._register_routes()
        if accounting is not None:
            self._register_accounting_routes()
        if bank is not None:
            self._register_bank_routes()
        if reports is not None:
            self._register_report_routes()
        if reports is not None and ag_documents is not None:
            self._register_ag_document_routes()
        if assemblies is not None:
            self._register_assembly_routes()
        if forecasts is not None:
            self._register_forecast_routes()

    def _preview(self, request: Request, member: Member, name: str, content: bytes) -> dict:
        if self.preview is None:
            raise HTTPException(status_code=503, detail="L'aperçu n'est pas configuré sur ce serveur.")
        # Adresse publique de l'API telle que l'appli la voit : OnlyOffice y lit le fichier.
        base_api = f"https://{request.headers.get('x-forwarded-host') or request.url.hostname}/api"
        try:
            return self.preview(name, content, base_api, getattr(member, "display_name", "") or "")
        except LookupError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=415, detail=str(exc)) from exc

    def _register_routes(self) -> None:
        app, client = self.app, self.client
        db_dep = Depends(get_db)
        member_dep = Depends(self.current_member)

        @app.post("/finances/import/preview")
        async def preview_statements(files: list[UploadFile], db: Session = db_dep, member: Member = member_dep) -> dict:
            """Revue de l'import : ce que l'appli propose, sans rien écrire."""
            uploaded = [(f.filename or "releve.pdf", await f.read()) for f in files]
            try:
                return await run_in_threadpool(client.preview_files, db, member, uploaded)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc

        @app.post("/finances/import")
        async def import_statements(
            files: list[UploadFile],
            choices: str | None = Form(None),
            seasons: str | None = Form(None),
            db: Session = db_dep,
            member: Member = member_dep,
        ) -> dict:
            """Relevés PDF ou archives (multipart, champ "files" répété), et
            les choix validés dans la revue (champ "choices", liste JSON, un
            par relevé ; champ "seasons", saisons passées à créer) : compte
            rendu importés / déjà présents / erreurs."""
            uploaded = [(f.filename or "releve.pdf", await f.read()) for f in files]
            try:
                chosen = json.loads(choices) if choices else None
                new_seasons = json.loads(seasons) if seasons else None
                # Lecture des PDF dans un thread : plusieurs secondes pour une
                # archive de relevés.
                return await run_in_threadpool(client.import_files, db, member, uploaded, chosen, new_seasons)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        @app.get("/finances/statements/calendar")
        def get_statement_calendar(db: Session = db_dep, member: Member = member_dep) -> dict:
            """Grille des relevés, saison par saison (la plus récente en
            premier) : {"seasons": [{"id", "name", "current", "accounts":
            [{"id", "name", "months": [{"month", "state", ...}]}]}]}."""
            try:
                seasons = sorted(self.seasons(db, member.org_id), key=lambda s: s.start_date, reverse=True)
                return {
                    "seasons": [
                        {
                            "id": s.id,
                            "name": s.name,
                            "current": s.current,
                            **client.statement_calendar(db, member, s.start_date, s.end_date),
                        }
                        for s in seasons
                    ]
                }
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc

        @app.get("/finances/ledger")
        def get_ledger(account: int | None = None, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Historique de tous les comptes ensemble (défaut) ou d'un seul."""
            try:
                return client.get_ledger(db, member, account)
            except AccountNotFoundError as exc:
                raise HTTPException(status_code=404, detail="Compte inconnu") from exc
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc

        @app.get("/finances/seasons")
        def get_seasons(db: Session = db_dep, member: Member = member_dep) -> dict:
            """Saisons de l'organisation, de la plus ancienne à la plus
            récente, et la date du jour."""
            if not member.keeps_accounts:
                raise HTTPException(status_code=403, detail="Réservé aux trésoriers")
            return {
                "seasons": [
                    {"id": s.id, "name": s.name, "startDate": s.start_date, "endDate": s.end_date, "current": s.current}
                    for s in self.seasons(db, member.org_id)
                ],
                "today": dt.date.today().isoformat(),
            }

    def _register_bank_routes(self) -> None:
        """Connexion bancaire (bank.py, spec financier.md §3.5)."""
        app, bank = self.app, self.bank
        db_dep = Depends(get_db)
        member_dep = Depends(self.current_member)

        def call(action, *args):
            try:
                return action(*args)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except BankError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

        @app.get("/finances/bank")
        def bank_status(db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(bank.status, db, member)

        @app.get("/finances/bank/banks")
        def bank_list(q: str = "", member: Member = member_dep) -> dict:
            return {"banks": call(bank.banks, member, q)}

        @app.post("/finances/bank/connect")
        def bank_connect(data: ConnectRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return {"url": call(bank.connect, db, member, data.bank, data.psuType)}

        @app.put("/finances/bank/accounts")
        def bank_follow(data: FollowRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(bank.follow, db, member, data.uids)

        @app.post("/finances/bank/sync")
        def bank_sync(db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(bank.sync, db, member)

        @app.get("/finances/bank/return")
        def bank_return(state: str = "", code: str = "", error: str = "", db: Session = db_dep):
            """Retour de la banque (route publique : `state`, aléatoire et
            valable 30 minutes, dit quelle organisation revient). Le serveur
            termine la connexion, puis renvoie vers l'adresse de l'école :
            la session de connexion de la personne est liée à cette adresse."""
            from sqlalchemy import select

            from .models import FinBankConnection

            connection = db.scalar(select(FinBankConnection).where(FinBankConnection.state == state)) if state else None
            org_id = connection.org_id if connection is not None else None
            if error or not code:
                if connection is not None:
                    connection.state, connection.state_at, connection.pending = None, None, None
                    db.commit()
                resultat = "annule"
            else:
                try:
                    org_id = bank.complete(db, code, state)
                    resultat = "ok"
                except BankError:
                    resultat = "erreur"
            # org_id inconnu (retour inconnu ou expiré) : l'adresse générale de
            # l'appli, jamais une adresse relative (qui remonterait à la racine
            # du site).
            base = self.org_url(db, org_id) if self.org_url is not None else ""
            return RedirectResponse(f"{base.rstrip('/')}/?banque={resultat}", status_code=303)

        @app.put("/finances/accounts/{account_id}")
        def rename_account(account_id: int, data: RenameRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            try:
                return self.client.rename_account(db, member, account_id, data.name, data.ledgerNumber)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except AccountNotFoundError as exc:
                raise HTTPException(status_code=404, detail="Compte inconnu") from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _register_accounting_routes(self) -> None:
        """Comptabilité (accounting.py, spec §8) : plan comptable, niveau,
        compte sur chaque ligne, caisse."""
        app, accounting = self.app, self.accounting
        db_dep = Depends(get_db)
        member_dep = Depends(self.current_member)

        def call(action, *args):
            try:
                return action(*args)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except (AccountingError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        @app.get("/finances/chart")
        def get_chart(db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(accounting.chart, db, member)

        @app.put("/finances/chart/level")
        def set_level(data: LevelRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return {"level": call(accounting.set_level, db, member, data.level)}

        @app.put("/finances/chart/base")
        def choose_base(data: BaseRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Plan de départ : « associatif » ou « general » (§8.2 quater)."""
            return {"changes": call(accounting.choose_base, db, member, data.base)}

        @app.post("/finances/chart/snapshot")
        def memorize_chart(data: SnapshotRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Mémoriser le plan comptable » (§8.7) : une copie de plus dans le journal, que Repartir à zéro remet en place."""
            return call(accounting.memorize_chart, db, member, data.comment)

        @app.get("/finances/chart/proposals")
        def get_chart_proposals(db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Proposer des comptes » (§8.2, Seb 20/11) : des sous-comptes d'après les transactions."""
            return {"proposals": call(accounting.propose_accounts, db, member)}

        @app.post("/finances/chart/proposals")
        def create_chart_proposals(data: ProposedAccountsRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(accounting.create_proposed, db, member, data.items)

        @app.post("/finances/chart/proposals/undo", status_code=204)
        def undo_chart_proposals(data: ProposedAccountsRequest, db: Session = db_dep, member: Member = member_dep) -> Response:
            call(accounting.undo_proposed, db, member, data.items)
            return Response(status_code=204)

        @app.post("/finances/chart", status_code=201)
        def create_chart_account(data: ChartAccountRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(accounting.create_account, db, member, data.model_dump())

        @app.put("/finances/chart/{account_id}")
        def update_chart_account(
            account_id: int, data: ChartAccountRequest, db: Session = db_dep, member: Member = member_dep
        ) -> dict:
            return call(accounting.update_account, db, member, account_id, data.model_dump(exclude_none=True))

        @app.delete("/finances/chart/{account_id}", status_code=204)
        def delete_chart_account(account_id: int, db: Session = db_dep, member: Member = member_dep) -> Response:
            call(accounting.delete_account, db, member, account_id)
            return Response(status_code=204)

        @app.get("/finances/operations/{operation_id}")
        def get_operation(operation_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """La fiche d'une opération (spec §8.4)."""
            return call(accounting.operation, db, member, operation_id)

        @app.put("/finances/operations/{operation_id}/accounts")
        def set_operation_accounts(
            operation_id: int, data: LinesRequest, db: Session = db_dep, member: Member = member_dep
        ) -> dict:
            return call(accounting.set_lines, db, member, operation_id, data.lines)

        @app.post("/finances/operations/confirm-accounts")
        def confirm_operations(data: ConfirmAccountsRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Mettre aussi les autres dans ce compte » (Comptes, Seb 4/12)."""
            return {"confirmed": call(accounting.confirm_many, db, member, data.operationIds, data.accountId)}

        @app.post("/finances/operations/unconfirm-accounts")
        def unconfirm_operations(data: OperationIdsRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return {"removed": call(accounting.unconfirm_many, db, member, data.operationIds)}

        @app.get("/finances/cash")
        def get_cash(db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(accounting.cash, db, member)

        @app.post("/finances/cash", status_code=201)
        def add_cash_line(data: CashLineRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(accounting.add_cash_line, db, member, data.model_dump())

        @app.delete("/finances/cash/{line_id}")
        def delete_cash_line(line_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(accounting.delete_cash_line, db, member, line_id)

    def _register_report_routes(self) -> None:
        app, reports = self.app, self.reports
        db_dep = Depends(get_db)
        member_dep = Depends(self.current_member)

        def call(action, *args):
            try:
                return action(*args)
            except (ReportError, ReportNotFoundError, PermissionError) as error:
                raise _http(error) from error

        @app.get("/finances/reports")
        def list_reports(seasonId: int | None = None, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Bilans de la saison (sans leur résultat), modèles et états
            possibles, nombre de bilans par saison."""
            return {
                **reports.models(),
                "counts": call(reports.counts, db, member),
                "reports": call(reports.list, db, member, seasonId) if seasonId is not None else [],
            }

        @app.post("/finances/reports", status_code=201)
        def create_report(request: ReportRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(reports.create, db, member, request.model_dump())

        @app.get("/finances/reports/{report_id}")
        def get_report(report_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Bilan complet, relu par l'écran pendant un calcul."""
            return call(reports.get, db, member, report_id)

        @app.put("/finances/reports/{report_id}")
        def update_report(report_id: int, request: ReportRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(reports.update, db, member, report_id, request.model_dump())

        @app.delete("/finances/reports/{report_id}", status_code=204)
        def delete_report(report_id: int, db: Session = db_dep, member: Member = member_dep) -> Response:
            call(reports.delete, db, member, report_id)
            return Response(status_code=204)

        @app.post("/finances/reports/{report_id}/run")
        def run_report(report_id: int, request: RunRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Lance le calcul (tableau + analyse) en arrière-plan."""
            return call(reports.run, db, member, report_id, request.model_dump())

        @app.get("/finances/reports/{report_id}/download")
        def download_report(report_id: int, format: str = "xlsx", db: Session = db_dep, member: Member = member_dep) -> Response:
            """Résultat du dernier calcul en fichier (xlsx ou pdf)."""
            report = call(reports.get, db, member, report_id)
            if report["result"] is None:
                raise HTTPException(status_code=400, detail="Ce bilan n'a pas encore été calculé")
            if format == "pdf":
                content, media_type = to_pdf(report), "application/pdf"
            elif format == "xlsx":
                content = to_xlsx(report)
                media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            else:
                raise HTTPException(status_code=400, detail="Format inconnu (xlsx ou pdf)")
            name = f"bilan-{report['result']['seasonName']}-{report['id']}.{format}"
            return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def _register_ag_document_routes(self) -> None:
        """Documents de l'AG sous un bilan (ag_documents.py, spec §8.6)."""
        app, reports, documents = self.app, self.reports, self.ag_documents
        db_dep = Depends(get_db)
        member_dep = Depends(self.current_member)

        def season_of(db: Session, member: Member, report_id: int) -> Season:
            try:
                report = reports.get(db, member, report_id)
            except (ReportNotFoundError, PermissionError) as error:
                raise _http(error) from error
            season = next((s for s in self.seasons(db, member.org_id) if s.id == report["seasonId"]), None)
            if season is None:
                raise HTTPException(status_code=404, detail="Saison inconnue")
            return season

        @app.get("/finances/reports/{report_id}/documents")
        def list_documents(report_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Les documents possibles au niveau de l'organisation, et la
            Synthèse à l'écran."""
            season = season_of(db, member, report_id)
            level = documents.accounting.level(db, member.org_id)
            return {
                "level": level,
                "documents": documents.kinds(level),
                "synthese": documents.synthese(db, member, season),
                "closing": documents.closing_status(db, member.org_id, season),
                "closingHistory": documents.closing_history(db, member.org_id, season),
                "fecCheck": documents.fec_check(db, member, season),
                "folderId": documents.ports.folder(db, member) if documents.ports.folder else None,
            }

        def ag_call(action, *args):
            try:
                return action(*args)
            except (ValueError, PermissionError) as error:
                raise _http(error) from error

        @app.post("/finances/reports/{report_id}/close")
        def close_season(report_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Clôture de la saison du bilan (§8.7) : résultat dans 110, soldes
            reportés, saison verrouillée."""
            return {"closing": ag_call(documents.close, db, member, season_of(db, member, report_id))}

        @app.delete("/finances/reports/{report_id}/close")
        def reopen_season(report_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            return {"closing": ag_call(documents.reopen, db, member, season_of(db, member, report_id))}

        def season_by_id(db: Session, member: Member, season_id: int) -> Season:
            season = next((s for s in self.seasons(db, member.org_id) if s.id == season_id), None)
            if season is None:
                raise HTTPException(status_code=404, detail="Saison inconnue")
            return season

        @app.get("/finances/seasons/{season_id}/preparation")
        def get_preparation(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Bilan › Préparer (§8.10) : l'état des six étapes de la saison."""
            season = season_by_id(db, member, season_id)
            try:
                calendar = self.client.statement_calendar(db, member, season.start_date, season.end_date)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            return ag_call(documents.preparation, db, member, season, calendar)

        @app.post("/finances/seasons/{season_id}/confirm-accounts")
        def confirm_accounts(season_id: int, data: ConfirmAccountsRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Valider le compte » : le même compte sur plusieurs transactions sans compte."""
            season_by_id(db, member, season_id)
            try:
                return {"confirmed": documents.accounting.confirm_many(db, member, data.operationIds, data.accountId)}
            except (LookupError, ValueError, PermissionError) as error:
                raise _http(error) from error

        @app.post("/finances/seasons/{season_id}/reset")
        def reset_season(season_id: int, data: ResetSeasonRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Repartir à zéro sur cette saison » (§8.7) : le nom de la saison retapé confirme."""
            try:
                return documents.reset_season(db, member, season_by_id(db, member, season_id), data.confirm, data.snapshotId)
            except LookupError as error:
                raise HTTPException(status_code=404, detail=str(error)) from error
            except (ValueError, PermissionError) as error:
                raise _http(error) from error

        @app.get("/finances/seasons/{season_id}/manual-entries")
        def list_manual_entries(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Les écritures à la main de la saison (§8.10, étape 4)."""
            return {"entries": ag_call(documents.manual_entries, db, member, season_by_id(db, member, season_id))}

        @app.post("/finances/seasons/{season_id}/manual-entries", status_code=201)
        def add_manual_entry(season_id: int, data: ManualEntryRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return {"entries": ag_call(documents.add_manual_entry, db, member, season_by_id(db, member, season_id), data.model_dump())}

        @app.get("/finances/seasons/{season_id}/year-end")
        def year_end(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Les écritures de fin d'année proposées ou validées (§8.14, Engagement)."""
            return ag_call(documents.year_end, db, member, season_by_id(db, member, season_id))

        @app.post("/finances/seasons/{season_id}/year-end")
        def set_year_end(season_id: int, data: YearEndRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Valider mes choix »."""
            return ag_call(documents.set_year_end, db, member, season_by_id(db, member, season_id), [i.model_dump() for i in data.items])

        @app.delete("/finances/seasons/{season_id}/year-end")
        def cancel_year_end(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            return ag_call(documents.cancel_year_end, db, member, season_by_id(db, member, season_id))

        @app.delete("/finances/manual-entries/{entry_id}", status_code=204)
        def delete_manual_entry(entry_id: int, db: Session = db_dep, member: Member = member_dep) -> Response:
            try:
                documents.delete_manual_entry(db, member, entry_id)
            except (LookupError, ValueError, PermissionError) as error:
                raise _http(error) from error
            return Response(status_code=204)

        @app.put("/finances/seasons/{season_id}/notes/{number}")
        def set_season_note(season_id: int, number: str, data: NoteRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """L'explication de la trésorière sur un compte (§8.10, étape 6) ; vide = effacée."""
            return ag_call(documents.set_note, db, member, season_by_id(db, member, season_id), number, data.note)

        @app.get("/finances/seasons/{season_id}/budget")
        def get_budget(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Budget prévisionnel de la saison suivante (§8.10, étape 6)."""
            return ag_call(documents.budget, db, member, season_by_id(db, member, season_id))

        @app.put("/finances/seasons/{season_id}/budget")
        def set_budget(season_id: int, data: BudgetRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Les montants prévus tapés ({numéro: euros}, null = effacé)."""
            return ag_call(documents.set_budget, db, member, season_by_id(db, member, season_id), data.lines)

        @app.post("/finances/seasons/{season_id}/budget/realised")
        def take_realised(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Reprendre le réalisé » : chaque ligne prend le chiffre de la saison."""
            return ag_call(documents.take_realised, db, member, season_by_id(db, member, season_id))

        @app.get("/finances/balance")
        def get_balance(season_id: int | None = None, start: str | None = None, end: str | None = None, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Comptes › ⋯ › Balance (§8.6) : par défaut la dernière saison
            terminée si elle n'est pas clôturée, sinon la saison en cours ; start / end resserrent la période."""
            season = season_by_id(db, member, season_id) if season_id else documents.balance_season(db, member.org_id)
            if season is None:
                raise HTTPException(status_code=404, detail="Aucune saison")
            seasons = sorted(self.seasons(db, member.org_id), key=lambda s: s.start_date, reverse=True)
            return {
                **ag_call(documents.balance, db, member, season, start, end),
                "seasons": [{"id": s.id, "name": s.name, "start": s.start_date, "end": s.end_date} for s in seasons],
            }

        @app.get("/finances/income-statement")
        def get_income_statement(season_id: int | None = None, start: str | None = None, end: str | None = None, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Comptes › Compte de résultat : la saison choisie à côté de la saison d'avant, mêmes dates."""
            season = season_by_id(db, member, season_id) if season_id else documents.balance_season(db, member.org_id)
            if season is None:
                raise HTTPException(status_code=404, detail="Aucune saison")
            return ag_call(documents.income_statement, db, member, season, start, end)

        @app.get("/finances/balance/pdf")
        def balance_pdf(season_id: int, start: str | None = None, end: str | None = None, db: Session = db_dep, member: Member = member_dep) -> Response:
            """La Balance de l'écran en PDF, téléchargée (rien n'est rangé dans Docs)."""
            season = season_by_id(db, member, season_id)
            org_name = documents.ports.org_name(db, member.org_id) if documents.ports.org_name else ""
            content = ag_call(documents.balance_pdf, db, member, season, org_name, start, end)
            name = f"Balance {season.name}.pdf"
            return Response(content, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

        @app.get("/finances/seasons/{season_id}/documents")
        def season_documents(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Préparer, étape 6 (§8.10) : les documents de la saison d'après ceux de
            l'an dernier, et l'étape 7 (clôture)."""
            season = season_by_id(db, member, season_id)
            data = ag_call(documents.season_documents, db, member, season)
            # Le Rapport financier se rédige sur le bilan le plus avancé de la saison.
            rang = {"officiel": 0, "valide": 1, "brouillon": 2}
            existing = sorted(reports.list(db, member, season_id), key=lambda r: (rang.get(r["state"], 3), -r["id"]))
            return {**data, "reportId": existing[0]["id"] if existing else None}

        @app.put("/finances/seasons/{season_id}/documents")
        def set_season_documents(season_id: int, data: DocumentChoicesRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return ag_call(documents.set_document_choices, db, member, season_by_id(db, member, season_id), data.items)

        @app.post("/finances/seasons/{season_id}/documents/deposit")
        def deposit_season_documents(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Étape 7 (§8.10, Seb 13/11) : la trésorière dépose les documents de la saison
            clôturée dans son Bilan financier de Docs, le Rapport financier compris s'il est rédigé."""
            season = season_by_id(db, member, season_id)
            extra = []
            rapport = next((d for d in ag_call(documents.season_documents, db, member, season)["documents"] if d["kind"] == "rapport"), None)
            written = self.written_reports
            if rapport is not None and written is not None:
                rang = {"officiel": 0, "valide": 1, "brouillon": 2}
                existing = sorted(reports.list(db, member, season_id), key=lambda r: (rang.get(r["state"], 3), -r["id"]))
                if existing and written.get(db, existing[0]["id"]):
                    content, _, _ = written._build(db, member, existing[0]["id"], season, "docx")
                    extra.append((rapport["name"], content))
            return ag_call(documents.deposit, db, member, season, extra)

        @app.post("/finances/seasons/{season_id}/rapport-report")
        def season_rapport_report(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Le bilan qui porte le Rapport financier de la saison : le plus avancé,
            sinon un bilan « Officiel » créé pour lui (sans calcul)."""
            season = season_by_id(db, member, season_id)
            rang = {"officiel": 0, "valide": 1, "brouillon": 2}
            existing = sorted(reports.list(db, member, season_id), key=lambda r: (rang.get(r["state"], 3), -r["id"]))
            if existing:
                return {"reportId": existing[0]["id"]}
            try:
                created = reports.create(db, member, {"seasonId": season_id, "name": f"Bilan {season.name}", "state": "officiel", "prompt": "", "model": reports.models()["defaultModel"]})
            except (ReportError, PermissionError) as error:
                raise _http(error) from error
            return {"reportId": created["id"]}

        @app.get("/finances/seasons/{season_id}/documents/{kind}/file")
        def season_file(season_id: int, kind: str, name: str | None = None, db: Session = db_dep, member: Member = member_dep) -> Response:
            """Un document de la saison, téléchargé : rien n'est rangé dans Docs (Seb 10/11)."""
            try:
                content, filename, media = ag_call(documents.season_file, db, member, season_by_id(db, member, season_id), kind, name)
            except AnalysisError as exc:  # la présentation de l'an dernier n'a pas pu être préparée
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            return Response(content, media_type=media, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})

        @app.delete("/finances/seasons/{season_id}/documents/{kind}/layout")
        def reset_season_file_layout(season_id: int, kind: str, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Refaire la présentation » d'un document « Comme l'an dernier » (Seb, 20/11)."""
            return ag_call(documents.reset_layout, db, member, season_by_id(db, member, season_id), kind)

        @app.get("/finances/seasons/{season_id}/documents/{kind}/preview")
        def season_file_preview(season_id: int, kind: str, request: Request, name: str | None = None, db: Session = db_dep, member: Member = member_dep) -> dict:
            """« Voir » un document Excel ou texte de la saison dans OnlyOffice, en lecture seule, hors de Docs (Seb 13/11)."""
            content, filename, _ = ag_call(documents.season_file, db, member, season_by_id(db, member, season_id), kind, name)
            return self._preview(request, member, filename, content)

        @app.post("/finances/seasons/{season_id}/close")
        def close_season_by_id(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Préparer, étape 7 : clôturer la saison (§8.7)."""
            return {"closing": ag_call(documents.close, db, member, season_by_id(db, member, season_id))}

        @app.delete("/finances/seasons/{season_id}/close")
        def reopen_season_by_id(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            return {"closing": ag_call(documents.reopen, db, member, season_by_id(db, member, season_id))}

        @app.get("/finances/opening-balances/{season_id}")
        def get_opening(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Soldes de départ de la saison (§8.7) et vérification contre les relevés."""
            return ag_call(documents.opening, db, member, season_by_id(db, member, season_id))

        @app.get("/finances/opening-balances/{season_id}/previous")
        def previous_opening(season_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Les soldes de clôture lus dans la Balance de l'an dernier (Docs), à confirmer (§8.7)."""
            return ag_call(documents.previous_opening, db, member, season_by_id(db, member, season_id))

        @app.put("/finances/opening-balances/{season_id}")
        def set_opening(season_id: int, data: OpeningRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return ag_call(documents.set_opening, db, member, season_by_id(db, member, season_id), data.accounts)

        @app.get("/finances/operations/{operation_id}/entries")
        def operation_entries(operation_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Les écritures générées pour une opération (fiche, §8.4)."""
            try:
                sheet = documents.accounting.operation(db, member, operation_id)
            except (LookupError, PermissionError) as error:
                raise _http(error) from error
            return {"entries": documents.operation_entries(db, member, operation_id, sheet["date"])}

        written = self.written_reports

        if written is not None:

            @app.get("/finances/reports/{report_id}/rapport")
            def get_written(report_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
                """Le dernier rapport financier rédigé pour ce bilan (ou vide)."""
                season_of(db, member, report_id)
                return {"rapport": written.get(db, report_id), "models": reports.models()["models"], "defaultModel": reports.models()["defaultModel"]}

            @app.post("/finances/reports/{report_id}/rapport")
            async def write_report(report_id: int, data: WriteRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
                """Fait rédiger le rapport (le modèle écrit le texte, l'appli
                place les chiffres)."""
                season = season_of(db, member, report_id)
                report = reports.get(db, member, report_id)
                analysis = (report.get("result") or {}).get("analysis", [])
                try:
                    return await run_in_threadpool(
                        written.write, db, member, report_id, season, data.prompt, data.model or reports.models()["defaultModel"], analysis
                    )
                except AnalysisError as exc:
                    raise HTTPException(status_code=502, detail=str(exc)) from exc

            @app.post("/finances/reports/{report_id}/rapport/correction")
            async def correct_report(report_id: int, data: CorrectionRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
                """« Ce qu'il faut changer » (Seb, 20/11) : le modèle applique la consigne,
                le reste du texte ne bouge pas, les chiffres restent ceux de l'appli."""
                season = season_of(db, member, report_id)
                try:
                    return await run_in_threadpool(written.correct, db, member, report_id, season, data.instruction)
                except AnalysisError as exc:
                    raise HTTPException(status_code=502, detail=str(exc)) from exc
                except LookupError as exc:
                    raise HTTPException(status_code=404, detail=str(exc)) from exc
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc

            @app.delete("/finances/reports/{report_id}/rapport/correction")
            def undo_correction(report_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
                """« Annuler la dernière correction »."""
                season_of(db, member, report_id)
                try:
                    return {"rapport": written.undo(db, report_id)}
                except LookupError as exc:
                    raise HTTPException(status_code=404, detail=str(exc)) from exc

            @app.post("/finances/reports/{report_id}/rapport/docs")
            def written_in_docs(report_id: int, format: str = "docx", db: Session = db_dep, member: Member = member_dep) -> dict:
                season = season_of(db, member, report_id)
                try:
                    return {"id": written.in_docs(db, member, report_id, season, format), "orgId": member.org_id}
                except LookupError as exc:
                    raise HTTPException(status_code=404, detail=str(exc)) from exc
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc

            @app.get("/finances/reports/{report_id}/rapport/preview")
            def preview_written(report_id: int, request: Request, name: str, db: Session = db_dep, member: Member = member_dep) -> dict:
                """« Voir » le Rapport financier (Word) dans OnlyOffice, en lecture seule, hors de Docs (Seb 13/11)."""
                season = season_of(db, member, report_id)
                try:
                    content, _, _ = written._build(db, member, report_id, season, "docx")
                except LookupError as exc:
                    raise HTTPException(status_code=404, detail=str(exc)) from exc
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                return self._preview(request, member, f"{name.strip().replace('/', '-')[:200]}.docx", content)

            @app.get("/finances/reports/{report_id}/rapport/download")
            def download_written(report_id: int, format: str = "docx", name: str | None = None, db: Session = db_dep, member: Member = member_dep) -> Response:
                """`name` (Bilan › Préparer, §8.10 étape 6) : le nom suivi de l'an dernier,
                et rien n'est rangé dans Docs."""
                season = season_of(db, member, report_id)
                try:
                    if name:
                        content, _, media = written._build(db, member, report_id, season, format)
                        name = f"{name.strip().replace('/', '-')[:200]}.{format}"
                    else:
                        content, name, media = written.produce(db, member, report_id, season, format)
                except LookupError as exc:
                    raise HTTPException(status_code=404, detail=str(exc)) from exc
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                return Response(content, media_type=media, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

        @app.post("/finances/reports/{report_id}/documents/{kind}/docs")
        def document_in_docs(report_id: int, kind: str, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Produit le document, le range dans Docs › Financier › AG et rend
            l'id du fichier (l'œil l'ouvre dans Docs)."""
            season = season_of(db, member, report_id)
            try:
                return {"id": documents.in_docs(db, member, season, kind), "orgId": member.org_id}
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        @app.get("/finances/reports/{report_id}/documents/{kind}")
        def download_document(report_id: int, kind: str, db: Session = db_dep, member: Member = member_dep) -> Response:
            """Un document produit (xlsx ou pdf), aussi rangé dans Docs › Financier › AG."""
            season = season_of(db, member, report_id)
            try:
                content, name, media = documents.produce(db, member, season, kind)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return Response(content, media_type=media, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    def _register_assembly_routes(self) -> None:
        """Routes du sous-module Assemblée générale (/finances/assemblies)."""
        app, assemblies = self.app, self.assemblies
        db_dep = Depends(get_db)
        member_dep = Depends(self.current_member)

        def call(action, *args):
            try:
                return action(*args)
            except (AssemblyError, AssemblyNotFoundError, PermissionError) as error:
                raise _http(error) from error

        @app.get("/finances/assemblies")
        def list_assemblies(seasonId: int | None = None, db: Session = db_dep, member: Member = member_dep) -> dict:
            """AG de la saison, modèles, états, bilan et PowerPoint modèle que
            prendrait un calcul, nombre d'AG par saison."""
            return {
                **call(assemblies.options, db, member, seasonId),
                "counts": call(assemblies.counts, db, member),
                "assemblies": call(assemblies.list, db, member, seasonId) if seasonId is not None else [],
            }

        @app.post("/finances/assemblies", status_code=201)
        def create_assembly(request: ReportRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(assemblies.create, db, member, request.model_dump())

        @app.post("/finances/assemblies/template")
        async def upload_template(file: UploadFile, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Modèle général de l'organisation (pris quand la saison
            précédente n'a pas d'AG officielle)."""
            content = await file.read()
            return call(assemblies.set_template, member, content)

        # Avant /finances/assemblies/{assembly_id} : sinon pris pour un id.
        @app.get("/finances/assemblies/model-sources")
        def model_sources(exclude: int | None = None, db: Session = db_dep, member: Member = member_dep) -> list[dict]:
            return call(assemblies.model_sources, db, member, exclude)

        @app.get("/finances/assemblies/{assembly_id}")
        def get_assembly(assembly_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(assemblies.get, db, member, assembly_id)

        @app.put("/finances/assemblies/{assembly_id}")
        def update_assembly(assembly_id: int, request: ReportRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(assemblies.update, db, member, assembly_id, request.model_dump())

        @app.delete("/finances/assemblies/{assembly_id}", status_code=204)
        def delete_assembly(assembly_id: int, db: Session = db_dep, member: Member = member_dep) -> Response:
            call(assemblies.delete, db, member, assembly_id)
            return Response(status_code=204)

        @app.post("/finances/assemblies/{assembly_id}/run")
        def run_assembly(assembly_id: int, request: RunRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Lance la préparation du PowerPoint en arrière-plan."""
            return call(assemblies.run, db, member, assembly_id, request.model_dump())

        @app.post("/finances/assemblies/{assembly_id}/upload")
        async def upload_modified(assembly_id: int, file: UploadFile, db: Session = db_dep, member: Member = member_dep) -> dict:
            """PowerPoint retouché par le trésorier (remplace le précédent)."""
            content = await file.read()
            return call(assemblies.upload, db, member, assembly_id, content, file.filename or "ag.pptx")

        @app.post("/finances/assemblies/{assembly_id}/model")
        async def upload_model(assembly_id: int, file: UploadFile, db: Session = db_dep, member: Member = member_dep) -> dict:
            """PowerPoint modèle de l'AG, envoyé depuis l'ordinateur."""
            content = await file.read()
            return call(assemblies.set_model, db, member, assembly_id, content, file.filename or "modele.pptx")

        @app.put("/finances/assemblies/{assembly_id}/model")
        def copy_model(assembly_id: int, request: ModelRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(assemblies.copy_model, db, member, assembly_id, request.sourceId, request.kind)

        @app.get("/finances/assemblies/{assembly_id}/download")
        def download_assembly(assembly_id: int, kind: str | None = None, db: Session = db_dep, member: Member = member_dep) -> FileResponse:
            """Un des 3 PowerPoint de l'AG (kind "modele", "genere", "modifie") ;
            sans kind, le PowerPoint final (modifié, sinon produit)."""
            path, filename = call(assemblies.file_path, db, member, assembly_id, kind)
            return FileResponse(path, media_type=PPTX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})

        @app.get("/finances/assemblies/{assembly_id}/files/{kind}/slides")
        async def get_slides(assembly_id: int, kind: str, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Textes des diapos et images disponibles (LibreOffice)."""
            return await run_in_threadpool(call, assemblies.slides, db, member, assembly_id, kind)

        @app.get("/finances/assemblies/{assembly_id}/files/{kind}/slides/{image}.png")
        def get_thumbnail(assembly_id: int, kind: str, image: int, db: Session = db_dep, member: Member = member_dep) -> FileResponse:
            return FileResponse(call(assemblies.thumbnail, db, member, assembly_id, kind, image), media_type="image/png")

    def _register_forecast_routes(self) -> None:
        """Routes du sous-module Prévisionnel (/finances/forecasts)."""
        app, forecasts = self.app, self.forecasts
        db_dep = Depends(get_db)
        member_dep = Depends(self.current_member)

        def call(action, *args):
            try:
                return action(*args)
            except (ForecastError, ForecastNotFoundError, PermissionError, ValueError) as error:
                raise _http(error) from error

        @app.get("/finances/forecasts")
        def list_forecasts(seasonId: int | None = None, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Prévisionnels de la saison (sans leur résultat), modèles et
            états possibles, nombre de prévisionnels par saison."""
            return {
                **forecasts.models(),
                "counts": call(forecasts.counts, db, member),
                "forecasts": call(forecasts.list, db, member, seasonId) if seasonId is not None else [],
            }

        @app.post("/finances/forecasts", status_code=201)
        def create_forecast(request: ForecastRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(forecasts.create, db, member, request.model_dump())

        @app.get("/finances/forecasts/{forecast_id}")
        def get_forecast(forecast_id: int, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Prévisionnel complet (formule, curseurs, courbe), relu par
            l'écran pendant un calcul."""
            return call(forecasts.get, db, member, forecast_id)

        @app.put("/finances/forecasts/{forecast_id}")
        def update_forecast(forecast_id: int, request: ForecastRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            return call(forecasts.update, db, member, forecast_id, request.model_dump())

        @app.delete("/finances/forecasts/{forecast_id}", status_code=204)
        def delete_forecast(forecast_id: int, db: Session = db_dep, member: Member = member_dep) -> Response:
            call(forecasts.delete, db, member, forecast_id)
            return Response(status_code=204)

        @app.post("/finances/forecasts/{forecast_id}/run")
        def run_forecast(forecast_id: int, request: ForecastRunRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Lance le calcul (formule + courbe) en arrière-plan."""
            return call(forecasts.run, db, member, forecast_id, request.model_dump())

        @app.put("/finances/forecasts/{forecast_id}/params")
        def set_forecast_params(forecast_id: int, request: ParamsRequest, db: Session = db_dep, member: Member = member_dep) -> dict:
            """Rejoue la formule avec les curseurs (sans rappeler le modèle)."""
            return call(forecasts.set_params, db, member, forecast_id, request.params)

        @app.get("/finances/forecasts/{forecast_id}/download")
        def download_forecast(
            forecast_id: int, format: str = "png", seasons: str | None = None, db: Session = db_dep, member: Member = member_dep
        ) -> Response:
            """Résultat en image (png) ou PDF. seasons : ids des saisons
            comparées, séparés par des virgules (absent : la précédente)."""
            ids = [int(s) for s in seasons.split(",") if s.strip()] if seasons is not None else None
            content, media_type, name = call(forecasts.export, db, member, forecast_id, format, ids)
            return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}"'})
