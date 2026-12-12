"""Enregistrement des modules (spec/core.md §9 bis).

Chaque module se présente par un `MODULE = Module(...)` dans son propre
`module.py` (ou dans `<module>_contretemps/module.py` quand c'est l'appli qui
le relie à Contretemps). L'appli liste ses modules dans `app/modules.py` ;
`app/main.py` les vérifie puis les monte dans l'ordre de cette liste.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from groups import rights
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Role:
    """Un rôle qu'un module ajoute aux fiches (ex. « Accès au Financier »).
    Pas encore lu par le core : les rôles restent ceux de comptes/roles.py
    tant que l'étude « adhérents par saison » n'est pas codée."""

    key: str
    label: str


@dataclass(frozen=True)
class Right:
    """Un droit qu'un module ouvre (spec/core.md §5.3), ex.
    `Right("finances.access", "Accès au Financier")` : le core en fait un
    groupe 🔒 au nom du droit, contrôlé par `comptes.roles.has_right`."""

    key: str
    label: str


@dataclass(frozen=True)
class AlertTopic:
    """Un thème d'alerte qu'un module ouvre (spec/modules/alertes.md §3), ex.
    `AlertTopic("helloasso.unpaid", "Impayé", "Un versement HelloAsso est refusé.")`."""

    key: str
    label: str
    when: str
    # Niveau : True = « Alerte » (bandeau rouge), False = « Info » (jaune) ; Seb, 12 décembre 2026.
    urgent: bool = False


@dataclass(frozen=True)
class Module:
    key: str  # identifiant stable, en anglais
    label: str  # nom à l'écran
    # mount(app, core) : monte les routes du module et range ses services dans
    # `core` (ex. core.documents_client) pour l'appli et les modules suivants.
    mount: Callable[[FastAPI, SimpleNamespace], None]
    requires: tuple[str, ...] = ()  # modules à monter avant celui-ci
    roles: tuple[Role, ...] = ()
    rights: tuple[Right, ...] = ()
    # org_rights(db, org_id) : des droits propres à une organisation, en plus
    # de `rights` (spec/core.md §11.1, ex. « Publier dans Techniques », un
    # par blog). Libellés lus à chaque demande.
    org_rights: Callable[[Session, int], list[Right]] | None = None
    # actions(core) : les actions que le module ouvre à l'assistant (son
    # actions.py, spec/modules/assistant-ia.md §3), une fois monté.
    actions: Callable[[SimpleNamespace], list] | None = None
    # Plan de ses écrans pour l'assistant (spec/modules/assistant-ia.md §6) :
    # où est chaque bouton, et les règles du module. À tenir à jour à chaque
    # changement d'écran (CLAUDE.md). Voir `guide_file`.
    guide: str = ""
    # Ses thèmes d'alerte (spec/modules/alertes.md §3), montrés dans Admin ›
    # École › Alertes quand le module est allumé.
    alert_topics: tuple[AlertTopic, ...] = ()
    # Sous-module technique (Vidéos) : sans onglet, toujours allumé, absent
    # de Fonctionnalités (Seb, 12 novembre).
    technical: bool = False
    # False : éteint dans une organisation tant qu'elle ne l'a pas allumé
    # (Seb, 18 novembre 2026 : HelloAsso, FFST). Les organisations qui
    # existaient déjà gardent leur état par une ligne explicite (migration).
    enabled_by_default: bool = True

    def __post_init__(self) -> None:
        if not self.enabled_by_default:
            from .activation import OFF_BY_DEFAULT

            OFF_BY_DEFAULT.add(self.key)


def guide_file(module_file: str) -> str:
    """Le `guide.md` rangé à côté du `module.py` qui appelle."""
    return (Path(module_file).parent / "guide.md").read_text(encoding="utf-8").strip()


def check(modules: list[Module]) -> None:
    """Refuse de démarrer si un module est en double ou si un module dont un
    autre a besoin n'est pas plus haut dans la liste."""
    vus: set[str] = set()
    for module in modules:
        if module.key in vus:
            raise RuntimeError(f"Module « {module.key} » listé deux fois dans app/modules.py.")
        manquants = [cle for cle in module.requires if cle not in vus]
        if manquants:
            raise RuntimeError(
                f"Le module « {module.key} » a besoin de {', '.join(manquants)} : "
                "à placer plus haut dans app/modules.py."
            )
        vus.add(module.key)


def rights_of(module: Module, db: Session, org_id: int) -> list[Right]:
    """Les droits d'un module dans une organisation : déclarés, puis propres
    à l'organisation."""
    return [*module.rights, *(module.org_rights(db, org_id) if module.org_rights else [])]


def alert_topics(modules: list[Module], off: set[str]) -> list[AlertTopic]:
    """Les thèmes d'alerte des modules allumés, dans l'ordre de la liste."""
    return [t for m in modules if m.key not in off for t in m.alert_topics]


def actions(modules: list[Module], core: SimpleNamespace) -> dict[str, list]:
    """Les actions de l'assistant de chaque module, dans l'ordre de la liste."""
    return {module.key: module.actions(core) for module in modules if module.actions}


def mount_all(app: FastAPI, modules: list[Module], core: SimpleNamespace) -> None:
    """Monte les modules dans l'ordre et retient à quel module appartient
    chaque route, pour répondre « introuvable » quand le module est éteint
    dans l'organisation de l'appelant (activation.py)."""
    check(modules)
    # La liste, pour les modules qui lisent ce que les autres déclarent (Alertes).
    core.modules = modules
    app.state.module_of_route = {}
    for module in modules:
        for right in module.rights:
            rights.declare(right.key, right.label)
        if module.org_rights is not None:
            rights.provide(lambda db, org_id, m=module: {r.key: r.label for r in m.org_rights(db, org_id)})
        avant = len(app.router.routes)
        module.mount(app, core)
        for route in app.router.routes[avant:]:
            app.state.module_of_route[id(route)] = module.key
