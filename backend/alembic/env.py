import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

# Importe le moteur/Base partagé, et les modèles de chaque module (juste
# pour l'effet de bord : les enregistrer sur Base.metadata, nécessaire
# pour qu'`alembic revision --autogenerate` les voie). Un nouveau module
# avec ses propres tables s'ajoute simplement ici.
from choregraphies.models import Choregraphie, choregraphies_eleves  # noqa: F401
from comptes.models import Compte, Famille  # noqa: F401
from cours.models import Cours, cours_professeurs, eleves_cours  # noqa: F401
from db import Base
from ecoles.models import Ecole  # noqa: F401
from eleves.models import ContactEleve, MappingColonneImport, ProfilEleve  # noqa: F401
from inscriptions.models import Inscription, inscriptions_cours  # noqa: F401
from notifications.models import PushSubscription  # noqa: F401
from messagerie.models import (  # noqa: F401
    Conversation,
    ConversationMembre,
    Message,
    MessageDelivery,
)
from acces.models import AccessOrg, LienInvitationReinit, AccesEmail  # noqa: F401
from presence.models import PresenceEleve, PresenceProf, SeancePresence  # noqa: F401
from registry.models import OrgModule  # noqa: F401
from saisons.models import Saison  # noqa: F401
from videos.models import Video  # noqa: F401
from publications.models import Blog, Category, InstagramLink, InstagramSettings, Post, PostMedia, Seen  # noqa: F401
from documents.models import DocAcl, DocActivity, DocNode, DocVersion, StoredFile  # noqa: F401
from members.models import MemberColumn, MemberField, MemberValue  # noqa: F401
from helloasso.models import OrgHelloAsso  # noqa: F401
from ffst.models import FfstConnection, FfstSnapshot  # noqa: F401
from mail.models import MailAccount  # noqa: F401
from drives.models import DriveAccount  # noqa: F401
from auto_import.models import AutoImportRule, AutoImportSeen  # noqa: F401
from plans.models import SeasonPlan, SeasonPlanInstallment  # noqa: F401
from session_clips.models import Clip, ClipParticipant, ClipSession, SessionAttendee  # noqa: F401
from alerts.models import AlertChoice, AlertNotice, AlertReminder  # noqa: F401
from finances.models import FinAccount, FinAssembly, FinAssemblyFile, FinForecast, FinOperation, FinReport, FinStatement  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Même variable d'environnement que db/database.py (pas de duplication de
# la config) : sqlite en local par défaut, Postgres en prod.
config.set_main_option(
    "sqlalchemy.url", os.environ.get("DATABASE_URL", "sqlite:///./contretemps.db")
)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
