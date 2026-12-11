"""Passe une école au plan comptable général resserré (spec/modules/financier.md
§8.2 quater, Seb 11 décembre 2026) : les comptes du plan général qui manquent
sont ajoutés, les cotisations (756) passent en 706 et les dons (754) en 758
avec leurs transactions des saisons ouvertes. Les saisons clôturées ne
bougent pas.

À lancer sur le serveur, dans le conteneur backend :

    docker compose exec backend python -m app.plan_comptable_general --ecole 2

`--essai` affiche ce qui serait fait, sans rien changer. `--toutes-saisons`
passe aussi les lignes des saisons clôturées (Seb, 11/12, pour ASC : toutes
les saisons au même plan) : leur Balance et leur Grand-livre recalculés
montrent alors 706 et 758 au lieu de 756 et 754, les totaux ne changent pas.
"""

from __future__ import annotations

import argparse

from db import SessionLocal
from finances import Accounting
from finances.chart import GENERAL


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ecole", type=int, required=True, help="id de l'école")
    parser.add_argument("--essai", action="store_true", help="n'écrit rien, affiche seulement")
    parser.add_argument("--toutes-saisons", action="store_true", help="passe aussi les saisons clôturées")
    args = parser.parse_args()
    with SessionLocal() as db:
        for ligne in Accounting().apply_base(db, args.ecole, GENERAL, dry_run=args.essai, closed_too=args.toutes_saisons):
            print(ligne)
    print("(essai : rien n'a été écrit)" if args.essai else "Plan comptable général appliqué.")


if __name__ == "__main__":
    main()
