"""Routes du module Essai (spec/modules/essai.md) : la page publique (sans
compte, `/trials/public/...`, listées dans comptes/rbac.py ROUTES_PUBLIQUES)
et Admin > Essais (administrateurs de l'école)."""

from __future__ import annotations

import base64
import threading
import time
from datetime import date, datetime

from comptes import Compte, rbac
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from registry.activation import disabled
from sqlalchemy.orm import Session

from db import get_db
from ecoles.models import Ecole

from . import content
from . import invitation as inv
from .models import TrialStudent
from .trials import Person, Registration, RegistrationError, TrialError, Trials

MODULE_KEY = "trials"
# Page publique : 10 demandes par heure au plus depuis la même connexion.
RATE_LIMIT, RATE_WINDOW = 10, 3600


class RateLimiter:
    def __init__(self, limit: int, window: int) -> None:
        self.limit, self.window = limit, window
        self.calls: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self.lock:
            recent = [t for t in self.calls.get(key, []) if t > now - self.window]
            if len(recent) >= self.limit:
                self.calls[key] = recent
                return False
            self.calls[key] = [*recent, now]
            return True


class SlotIO(BaseModel):
    day: str = ""
    time: str = ""
    course: str = ""
    place: str = ""


class PlaceIO(BaseModel):
    name: str = ""
    address: str = ""


class ContactIO(BaseModel):
    name: str = ""
    phone: str = ""


class SettingsIO(BaseModel):
    title: str = Field(max_length=200)
    subtitle: str = Field("", max_length=300)
    intro: str = ""
    rules: list[str] = []
    min_age: int
    schedule: list[SlotIO] = []
    places: list[PlaceIO] = []
    contacts: list[ContactIO] = []
    certificate_hint: str = Field("", max_length=300)
    waiver: str
    parental_consent: str


class SettingsOut(SettingsIO):
    terms_id: int
    terms_number: int
    link: str


class PublicPageOut(SettingsOut):
    club: str
    privacy: str


class StudentOut(BaseModel):
    id: int
    first_name: str
    last_name: str
    age: int | None
    email: str
    phone: str | None
    parent_name: str | None
    comment: str
    created_at: datetime
    certificate_at: datetime | None
    course1_date: date | None
    course1_mode: str | None
    course2_date: date | None
    course2_mode: str | None
    course3_date: date | None = None
    course3_mode: str | None = None
    # Déjà élève de l'école (même prénom et nom) : caché par « Pas encore adhérents ».
    member: bool = False


class SignatureOut(BaseModel):
    signer_name: str
    children: list[str]
    created_at: datetime
    png: str  # data:image/png;base64,…


class StudentCardOut(StudentOut):
    terms_number: int
    waiver: str
    parental_consent: str
    family: list[str]
    signatures: list[SignatureOut]


class StudentIn(BaseModel):
    first_name: str | None = Field(None, max_length=100)
    last_name: str | None = Field(None, max_length=100)
    age: int | None = None
    email: str | None = Field(None, max_length=255)
    phone: str | None = Field(None, max_length=40)
    parent_name: str | None = Field(None, max_length=200)
    comment: str | None = None
    course1_date: date | None = None
    course2_date: date | None = None
    course3_date: date | None = None


class SessionSignupIn(BaseModel):
    text: str = Field(max_length=300)
    # La ligne corrigée au crayon : l'élève qu'elle avait inscrit.
    replaces: int | None = None


class SessionSignupOut(BaseModel):
    student: StudentOut
    created: bool
    # Cours d'essai faits avant aujourd'hui.
    previous: int


class SessionLineOut(BaseModel):
    text: str
    result: SessionSignupOut


class InvitationIn(BaseModel):
    box_id: int | None = None
    # treasurer | president | secretary | board
    signer: str = "president"
    link: str = Field("", max_length=500)
    formulas: list[str] = []
    codes: list[str] = []
    subject: str = Field(max_length=300)
    body: str
    sms: str = ""


class InvitationOut(InvitationIn):
    fields: list[str]
    available_formulas: list[str]
    available_codes: list[str]
    boxes: list[dict]
    app_sender: str
    # {fonction: [{name, phone}]} : sous chaque choix de « Signé par ».
    board: dict[str, list[dict]]


class InvitationMessageOut(BaseModel):
    to: str
    to_name: str
    sender: str
    subject: str
    text: str
    formulas: list[str]
    codes: list[str]


class InvitationSendIn(BaseModel):
    subject: str = Field(max_length=300)
    text: str


class CheckInIn(BaseModel):
    code: str = Field(max_length=500)


class CheckInOut(BaseModel):
    # added | today | full | unknown (voir Trials.check_in).
    status: str
    course: int | None = None
    student: StudentOut | None = None


class RegisteredOut(BaseModel):
    first_name: str
    last_name: str
    status: str
    qr: str  # data:image/png;base64,…


class RegistrationOut(BaseModel):
    people: list[RegisteredOut]


def _data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


def _student_out(row, member: bool = False) -> StudentOut:
    return StudentOut(**{k: getattr(row, k) for k in StudentOut.model_fields if k != "member"}, member=member)


class TrialsReceiver:
    def __init__(self, client: Trials, app: FastAPI, plugs: inv.Plugs | None = None) -> None:
        self.client = client
        self.plugs = plugs or inv.Plugs()
        self.limiter = RateLimiter(RATE_LIMIT, RATE_WINDOW)
        app.get("/trials/public/orgs/{org_id}/page", response_model=PublicPageOut)(self.public_page)
        app.post("/trials/public/orgs/{org_id}/registrations", response_model=RegistrationOut, status_code=201)(
            self.register
        )
        admin = [Depends(self._admin)]
        base = "/ecoles/{ecole_id}/trials"
        app.get(f"{base}/settings", response_model=SettingsOut, dependencies=admin)(self.get_settings)
        app.put(f"{base}/settings", response_model=SettingsOut, dependencies=admin)(self.put_settings)
        app.get(f"{base}/students", response_model=list[StudentOut], dependencies=admin)(self.students)
        app.get(f"{base}/students/{{student_id}}", response_model=StudentCardOut, dependencies=admin)(self.student)
        app.patch(f"{base}/students/{{student_id}}", response_model=StudentOut, dependencies=admin)(self.update)
        app.delete(f"{base}/students/{{student_id}}", status_code=204, dependencies=admin)(self.remove)
        app.post(f"{base}/students/{{student_id}}/courses", response_model=StudentOut, dependencies=admin)(
            self.add_course
        )
        app.post(f"{base}/checkin", response_model=CheckInOut, dependencies=admin)(self.check_in)
        app.get("/trials/public/orgs/{org_id}/invitation-qr.png")(self.invitation_qr)
        app.get(f"{base}/invitation", response_model=InvitationOut, dependencies=admin)(self.get_invitation)
        app.put(f"{base}/invitation", response_model=InvitationOut, dependencies=admin)(self.put_invitation)
        student = f"{base}/students/{{student_id}}/invitation"
        app.get(student, response_model=InvitationMessageOut, dependencies=admin)(self.invitation_message)
        app.post(student, dependencies=admin)(self.send_invitation)
        app.post(f"{student}/test")(self.test_invitation)
        app.get(f"{base}/session-signups", response_model=list[SessionLineOut], dependencies=admin)(self.session_sheet)
        app.post(f"{base}/session-signups", response_model=SessionSignupOut, dependencies=admin)(self.session_signup)

    def _admin(self, ecole_id: int, appelant: Compte = Depends(rbac.compte_appelant)) -> None:
        rbac.require_admin(appelant, ecole_id)

    # --- Réglages ---

    def _settings_out(self, db: Session, org_id: int) -> SettingsOut:
        row = self.client.settings(db, org_id)
        terms = self.client.terms(db, row.terms_id)
        return SettingsOut(
            title=row.title,
            subtitle=row.subtitle,
            intro=row.intro,
            rules=row.rules,
            min_age=row.min_age,
            schedule=row.schedule,
            places=row.places,
            contacts=row.contacts,
            certificate_hint=row.certificate_hint,
            waiver=terms.waiver,
            parental_consent=terms.parental_consent,
            terms_id=terms.id,
            terms_number=terms.number,
            link=f"{self.client.school_address(db.get(Ecole, org_id))}/essai",
        )

    def get_settings(self, ecole_id: int, db: Session = Depends(get_db)):
        return self._settings_out(db, ecole_id)

    def put_settings(self, ecole_id: int, data: SettingsIO, db: Session = Depends(get_db)):
        try:
            self.client.save_settings(db, ecole_id, data.model_dump())
        except TrialError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        return self._settings_out(db, ecole_id)

    # --- Page publique ---

    def _open(self, db: Session, org_id: int) -> Ecole:
        """La page n'existe que si le module est allumé dans l'école."""
        ecole = db.get(Ecole, org_id)
        if ecole is None or MODULE_KEY in disabled(db, org_id):
            raise HTTPException(status_code=404, detail="Page introuvable")
        return ecole

    def public_page(self, org_id: int, db: Session = Depends(get_db)):
        ecole = self._open(db, org_id)
        return PublicPageOut(**self._settings_out(db, org_id).model_dump(), club=ecole.nom, privacy=content.PRIVACY)

    async def register(self, org_id: int, request: Request, db: Session = Depends(get_db)):
        self._open(db, org_id)
        forwarded = request.headers.get("x-forwarded-for", "")
        ip = forwarded.split(",")[0].strip() or (request.client.host if request.client else None)
        if not self.limiter.allow(ip or "?"):
            raise HTTPException(status_code=429, detail="Trop de demandes : réessayez dans une heure")
        form = await request.form()

        def text(key: str) -> str:
            value = form.get(key)
            return value if isinstance(value, str) else ""

        async def file(key: str):
            value = form.get(key)
            if value is None or isinstance(value, str):
                return None
            return value.filename or "fichier", await value.read()

        people = []
        for i in range(3):
            if not text(f"first_name_{i}") and not text(f"last_name_{i}"):
                continue
            age = text(f"age_{i}")
            people.append(
                Person(
                    first_name=text(f"first_name_{i}"),
                    last_name=text(f"last_name_{i}"),
                    minor=text(f"minor_{i}") == "true",
                    age=int(age) if age.isdigit() else None,
                    parent_is_first=text(f"parent_is_first_{i}") == "true",
                    parent_first_name=text(f"parent_first_name_{i}"),
                    parent_last_name=text(f"parent_last_name_{i}"),
                    waiver_accepted=text(f"waiver_{i}") == "true",
                    certificate=await file(f"certificate_{i}"),
                )
            )
        signatures = {}
        for k in range(4):
            name, png = text(f"signature_name_{k}"), await file(f"signature_{k}")
            if name and png:
                signatures[name] = png[1]
        terms_id = text("terms_id")
        registration = Registration(
            email=text("email"), people=people, signatures=signatures, terms_id=int(terms_id) if terms_id.isdigit() else None
        )
        try:
            result = self.client.register(db, org_id, registration, ip=ip)
        except RegistrationError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        return RegistrationOut(
            people=[
                RegisteredOut(first_name=p["first_name"], last_name=p["last_name"], status=p["status"], qr=_data_url(p["qr_png"]))
                for p in result["people"]
            ]
        )

    # --- Admin > Essais ---

    def students(self, ecole_id: int, db: Session = Depends(get_db)):
        return [_student_out(row, member) for row, member in self.client.students(db, ecole_id)]

    def student(self, ecole_id: int, student_id: int, db: Session = Depends(get_db)):
        try:
            row, signatures, family, terms = self.client.student(db, ecole_id, student_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="Inscrit introuvable") from None
        return StudentCardOut(
            **_student_out(row).model_dump(),
            terms_number=terms.number,
            waiver=terms.waiver,
            parental_consent=terms.parental_consent,
            family=[f"{f.first_name} {f.last_name}" for f in family],
            signatures=[
                SignatureOut(signer_name=s.signer_name, children=s.children, created_at=s.created_at, png=_data_url(s.png))
                for s in signatures
            ],
        )

    def update(self, ecole_id: int, student_id: int, data: StudentIn, db: Session = Depends(get_db)):
        try:
            row = self.client.update(db, ecole_id, student_id, data.model_dump(exclude_unset=True))
        except LookupError:
            raise HTTPException(status_code=404, detail="Inscrit introuvable") from None
        except TrialError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        return _student_out(row)

    def remove(self, ecole_id: int, student_id: int, db: Session = Depends(get_db)):
        try:
            self.client.remove(db, ecole_id, student_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="Inscrit introuvable") from None

    def add_course(self, ecole_id: int, student_id: int, db: Session = Depends(get_db)):
        try:
            row = self.client.add_course(db, ecole_id, student_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="Inscrit introuvable") from None
        except TrialError as erreur:
            raise HTTPException(status_code=409, detail=str(erreur)) from None
        return _student_out(row)

    def check_in(self, ecole_id: int, data: CheckInIn, db: Session = Depends(get_db)):
        status, course, row = self.client.check_in(db, ecole_id, data.code)
        return CheckInOut(status=status, course=course, student=_student_out(row) if row else None)

    def session_signup(self, ecole_id: int, data: SessionSignupIn, db: Session = Depends(get_db)):
        try:
            result = self.client.session_signup(db, ecole_id, data.text, replaces=data.replaces)
        except TrialError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        return SessionSignupOut(student=_student_out(result.student), created=result.created, previous=result.previous)

    # --- Mail d'invitation (§4 ter) ---

    def _board(self, db: Session, org_id: int) -> dict[str, list[dict]]:
        return self.plugs.board(db, org_id) if self.plugs.board else {}

    def _boxes(self, db: Session, org_id: int) -> list[dict]:
        return self.plugs.boxes(db, org_id) if self.plugs.boxes else []

    def _invitation_out(self, db: Session, org_id: int) -> InvitationOut:
        row = inv.settings(db, org_id)
        formulas, codes = inv.offers(row, self.plugs, db)
        return InvitationOut(
            box_id=row.box_id, signer=inv.signer(row), link=row.link, formulas=row.formulas, codes=row.codes,
            subject=row.subject, body=row.body, sms=row.sms, fields=list(inv.FIELDS),
            available_formulas=formulas, available_codes=codes, boxes=self._boxes(db, org_id),
            app_sender=self.plugs.app_sender(db, org_id), board=self._board(db, org_id),
        )

    def get_invitation(self, ecole_id: int, db: Session = Depends(get_db)):
        out = self._invitation_out(db, ecole_id)
        db.commit()
        return out

    def put_invitation(self, ecole_id: int, data: InvitationIn, db: Session = Depends(get_db)):
        try:
            inv.save(db, ecole_id, data.model_dump())
        except inv.InvitationError as erreur:
            raise HTTPException(status_code=422, detail=str(erreur)) from None
        db.commit()
        return self._invitation_out(db, ecole_id)

    def _row(self, db: Session, org_id: int, student_id: int) -> TrialStudent:
        row = db.get(TrialStudent, student_id)
        if row is None or row.org_id != org_id:
            raise HTTPException(status_code=404, detail="Inscrit introuvable")
        return row

    def _sender(self, db: Session, org_id: int) -> tuple[inv.SendMail, str]:
        """D'où part le mail : la boîte choisie, sinon le mail de l'appli."""
        row = inv.settings(db, org_id)
        box = next((b for b in self._boxes(db, org_id) if b["id"] == row.box_id), None)
        if box is not None and self.plugs.sender is not None:
            return self.plugs.sender(box["id"]), f"Boîte {box['name'] or box['address']} ({box['address']})"
        if self.plugs.app_mail is None:
            raise HTTPException(status_code=503, detail="L'envoi de mails n'est pas configuré sur ce serveur")
        sender = self.plugs.app_sender(db, org_id)
        return self.plugs.app_mail, f"Mail de l'appli ({sender})" if sender else "Mail de l'appli"

    def invitation_message(self, ecole_id: int, student_id: int, kind: str = "mail", db: Session = Depends(get_db)):
        """Le mail (ou le SMS) rempli pour cet élève, à relire avant l'envoi ;
        « [formule et code] » reste à la place de la phrase."""
        student = self._row(db, ecole_id, student_id)
        row = inv.settings(db, ecole_id)
        club = db.get(Ecole, ecole_id).nom
        sms = kind == "sms"
        sign = inv.signature(row, self._board(db, ecole_id), club, sms=sms)
        text = inv.fill(row.sms if sms else row.body, student, club, row.link, sign, sms=sms)
        sender = "" if sms else self._sender(db, ecole_id)[1]
        # Rien de coché dans le modèle : toutes celles des Tarifs (Seb, 4 décembre).
        formulas, codes = row.formulas, row.codes
        if not formulas or not codes:
            available = inv.offers(row, self.plugs, db)
            formulas, codes = formulas or available[0], codes or available[1]
        db.commit()
        return InvitationMessageOut(
            to=(student.phone or "") if sms else student.email, to_name=f"{student.first_name} {student.last_name}",
            sender=sender, subject="" if sms else inv.fill(row.subject, student, club, row.link, sign, sms=True),
            text=text, formulas=formulas, codes=codes,
        )

    def _qr_url(self, db: Session, org_id: int) -> str | None:
        if not inv.settings(db, org_id).link:
            return None
        return f"{self.client.school_address(db.get(Ecole, org_id))}/api/trials/public/orgs/{org_id}/invitation-qr.png"

    def _mail(self, db: Session, org_id: int, to: str, data: InvitationSendIn) -> None:
        subject = " ".join(data.subject.split())
        text = data.text.strip()
        if not subject or not inv.plain(text):
            raise HTTPException(status_code=422, detail="L'objet et le message sont obligatoires")
        if inv.SENTENCE_MARK in text:
            raise HTTPException(status_code=422, detail="Choisissez la formule")
        send, _ = self._sender(db, org_id)
        try:
            send(db, org_id, to, subject, inv.plain(text), inv.html_of(text, self._qr_url(db, org_id)))
        except Exception as erreur:  # noqa: BLE001 - affiché tel quel
            raise HTTPException(status_code=502, detail=f"Le mail n'est pas parti : {erreur}") from None

    def send_invitation(self, ecole_id: int, student_id: int, data: InvitationSendIn, db: Session = Depends(get_db)):
        student = self._row(db, ecole_id, student_id)
        if not student.email:
            raise HTTPException(status_code=422, detail="Pas d'adresse mail pour cet élève")
        self._mail(db, ecole_id, student.email, data)
        return {"to": student.email}

    def test_invitation(self, ecole_id: int, student_id: int, data: InvitationSendIn, db: Session = Depends(get_db),
                        appelant: Compte = Depends(rbac.compte_appelant)):
        """« M'envoyer un essai » : le même mail, à la personne connectée."""
        rbac.require_admin(appelant, ecole_id)
        self._row(db, ecole_id, student_id)
        to = next(iter(getattr(appelant, "emails", None) or []), None)
        if not to:
            raise HTTPException(status_code=422, detail="Votre fiche n'a pas d'adresse mail")
        self._mail(db, ecole_id, to, InvitationSendIn(subject=f"[Essai] {data.subject}", text=data.text))
        return {"to": to}

    def invitation_qr(self, org_id: int, db: Session = Depends(get_db)):
        """Le QR code du mail : il mène au lien pour s'inscrire de l'école."""
        from fastapi.responses import Response

        from .trials import qr_png

        self._open(db, org_id)
        link = inv.settings(db, org_id).link
        db.commit()
        if not link:
            raise HTTPException(status_code=404, detail="Pas de lien pour s'inscrire")
        return Response(qr_png(link), media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})

    def session_sheet(self, ecole_id: int, db: Session = Depends(get_db)):
        return [
            SessionLineOut(
                text=line.text,
                result=SessionSignupOut(student=_student_out(r.student), created=r.created, previous=r.previous),
            )
            for line, r in self.client.session_sheet(db, ecole_id)
        ]
