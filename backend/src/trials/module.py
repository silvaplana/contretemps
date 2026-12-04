"""Déclaration du module Essai (spec/core.md §11, spec/modules/essai.md).
Éteint dans les écoles existantes (migration du 18 novembre 2026)."""

from personnalisation import brands
from personnalisation.personnalisation import adresse_de_l_ecole
from registry import Module, guide_file

from .invitation import Plugs
from .receiver import TrialsReceiver
from .trials import Trials, normalize


def mount(app, core) -> None:
    envoi = core.email_envoi

    def send(to, subject, text, html, attachments, images, copy, reply_to, school):
        # Au nom de l'école, depuis l'adresse de son enseigne ; réponses et
        # copie à l'email de contact de l'école.
        brand = brands.of_nature(school.nature)
        envoi.envoyer_confirmation(
            to,
            subject,
            text,
            attachments,
            corps_html=html,
            copie=copy,
            expediteur=(school.nom, brand.sender_email),
            images=images,
            repondre_a=reply_to,
        )

    def member_names(db, org_id):
        return {normalize(f"{c.prenom} {c.nom}") for c in core.eleves_client.list(db, org_id)}

    core.trials_client = Trials(send=send, school_address=adresse_de_l_ecole, member_names=member_names)
    core.trials_receiver = TrialsReceiver(client=core.trials_client, app=app, plugs=invitation_plugs(core))


def invitation_plugs(core) -> Plugs:
    """Mail d'invitation (spec/modules/essai.md §4 ter) : ce qui vient
    d'ailleurs, lu au moment de servir (modules peut-être montés après
    celui-ci, ou éteints) : formules et codes de la campagne HelloAsso, Bureau
    de la saison, boîtes de la Messagerie, mail de l'appli."""
    from ecoles.models import Ecole
    from registry.activation import disabled
    from saisons import saison_courante_id

    def season(db, org_id):
        return saison_courante_id(db, org_id)

    def offers(db, org_id):
        # Ce que montre Admin › École › Tarifs pour la saison courante : la
        # campagne HelloAsso quand il y en a une, sinon nos formules (Seb, 4 décembre).
        season_id = season(db, org_id)
        if season_id is None:
            return [], []
        campaigns = getattr(core, "helloasso_campaigns", None)
        if campaigns is not None and "helloasso" not in disabled(db, org_id):
            prices = campaigns.prices(db, org_id, season_id)
            if prices is not None:
                return [p["name"] for p in prices.get("plans", [])], [c["code"] for c in prices.get("codes", [])]
        from sqlalchemy import select

        from plans.models import SeasonAdjustment, SeasonPlan

        def active(model):
            return select(model).where(model.org_id == org_id, model.season_id == season_id, model.active)

        plans = db.scalars(active(SeasonPlan).order_by(SeasonPlan.position, SeasonPlan.id)).all()
        codes = db.scalars(active(SeasonAdjustment).where(SeasonAdjustment.code.is_not(None))
                           .order_by(SeasonAdjustment.position, SeasonAdjustment.id)).all()
        return [p.name for p in plans], [a.code for a in codes]

    def board(db, org_id):
        # Le même Bureau que la relance d'À encaisser (06 pris de la fiche,
        # sinon de l'adhésion HelloAsso) ; sans HelloAsso, rien sous « Signé par ».
        if getattr(core, "helloasso_campaigns", None) is None or season(db, org_id) is None:
            return {}
        from helloasso.reminders import bureau

        return {f: [{"name": p["name"], "phone": p["phone"]} for p in people]
                for f, people in bureau(db, org_id, season(db, org_id)).items()}

    def boxes(db, org_id):
        mailboxes = getattr(core, "helloasso_mailboxes", None)
        return mailboxes.list(db, org_id) if mailboxes is not None else []

    def sender(box_id):
        return core.helloasso_mailboxes.sender(box_id)

    def app_sender(db, org_id):
        ecole = db.get(Ecole, org_id)
        if ecole is None:
            return ""
        address = brands.of_nature(ecole.nature).sender_email or ""
        contact = (ecole.email_contact or "").strip()
        return ", ".join(x for x in (address, f"réponses à {contact}" if contact else "") if x)

    return Plugs(offers=offers, board=board, boxes=boxes, sender=sender,
                 app_mail=getattr(core, "mail_ecole", None), app_sender=app_sender)


MODULE = Module(
    key="trials", label="Essais", mount=mount, guide=guide_file(__file__), enabled_by_default=False
)
