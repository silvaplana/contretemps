# AppBase — Sous-module `auto_import` (Financier › Pièces) : Importation automatique de pièces

Version 0.1 du 19 novembre 2026. Demande de Seb (fil « Sous-module : Importation automatique de pièces ») :
des pièces (factures, ventes, notes de frais, honoraires) qui **arrivent toutes seules** : un
fichier déposé dans un dossier de Docs ou d'un drive, un mail reçu dans la boîte du club, un
versement HelloAsso devient une pièce de Financier › Pièces, sans la saisir. Maquettes validées
par Seb le 19 novembre : l'écran https://claude.ai/artifact/PetMSgswm6ZVCH9Wnthqbe et la ligne
des drives dans Connexions https://claude.ai/artifact/4iDZBj38yrRLm31RR9ERyt (`core.md` §3,
« Drives du club »). **Pas codé.**

## 1. Ce que fait le sous-module

Un **import** est un processus réglé une fois : « regarde tel dossier (ou telle boîte) à tel
rythme, et chaque nouveau fichier devient une pièce de telle nature, À valider ». L'appli regarde
la source, lit chaque nouveau fichier avec le lecteur des factures (`notes_frais/lecture.py`,
celui du « + » de Pièces) et crée la pièce. La trésorière la retrouve dans Pièces, À valider,
comme une pièce saisie à la main : rien d'autre ne change dans Pièces, Rapprocher ni le Bilan.

Sous-module optionnel du Financier, **éteint par défaut**, allumé à ASC La Ciotat (écoles de
nature « combat », comme Mail). **Contretemps ne change pas** (saisie à la main sur papier) :
éteint, aucune entrée de menu, aucune ligne, aucune écriture. Tests à chaque PR : une école sans
le sous-module garde exactement ses écrans et ses pièces.

## 2. Où il se trouve

- **Financier › Pièces › ⋯** : entrée **« Importation automatique de pièces »**, pour qui a l'Accès au Financier
  (Seb, 19 novembre).
- **Admin › École › Personnalisation › Fonctionnalités** : case « Importation automatique de pièces » en retrait
  sous Financier (`requires=("finances",)`).
- Les sources viennent des connexions de l'école (Admin › École › Connexions) : **Drives du club**
  (`core.md` §3), **Boîte mail du club** (`mail.md` §4), **HelloAsso** (`helloasso.md`). Une source
  pas connectée n'est pas proposée.

## 3. L'écran Importation automatique de pièces

Plein écran, titre « Importation automatique de pièces », **croix en haut à droite** pour revenir à Pièces.

Un tableau, une ligne par import :

| Actif | Nom | Saison | Pièces | | |
|---|---|---|---|---|---|
| case | « Salaire du coach » | 2025-2026 | 3 | Voir | 🗑 |

- **Actif** : case à cocher ; décochée, l'import ne regarde plus sa source (les pièces déjà créées
  restent). Le nom et la saison passent en gris.
- **Saison** : la saison des pièces créées ; l'import ne prend que les fichiers et mails **datés
  dans cette saison** (date lue dans le fichier, sinon date du fichier ou du mail).
- **Pièces** : le nombre de pièces que l'import a créées. **Voir** (s'il y en a) ouvre la liste de
  ces pièces, avec en tête où sont leurs fichiers : dans la destination s'il y en a une, sinon
  dans la source ; toucher une pièce ouvre sa fiche dans Pièces.
- **🗑** efface **l'import, jamais les pièces** qu'il a créées : « Import « … » effacé. Les pièces
  déjà créées restent. », Annuler 10 s.
- **« + »** en bas à droite : un nouvel import, sa fiche s'ouvre.
- Toucher une ligne ouvre sa fiche (§4).

## 4. La fiche d'un import

Flèche ← en haut à gauche, retour au tableau. Enregistré au fil de la saisie.

- **Nom** (30 caractères).
- **Nature des pièces créées** : Facture d'achat, Vente, Note de frais, Honoraires, Paie (les natures de
  Pièces ; Paie = bulletin de salaire, lu comme dans Pièces, financier.md §8.11).
- **Source** : Docs, un des drives (« Drive « Club » (kDrive) »), HelloAsso ou une des boîtes
  mail, puis le **dossier** (pour Docs et un drive). **HelloAsso** : les versements de la
  campagne de la saison (Seb, 19 novembre).
- **Source dossier (Docs ou drive) : pas de destination, le fichier est déplacé à la validation**
  (Seb, 16 décembre, remplace le renommage sur place du 21 novembre). Le dossier source est le
  dossier de dépôt (« A TRAITER ») : on y jette les pièces à plat, l'appli lit aussi ses
  sous-dossiers (5 niveaux). Chaque nouveau fichier devient une pièce À valider qui propose compte,
  transaction bancaire, nom et dossier (« Rangement des pièces ») ; le fichier attend dans la source,
  noté comme vu pour ne pas créer la pièce deux fois. À la validation, la pièce est renommée et rangée
  comme une pièce du « + », puis le fichier source part à la corbeille (Docs ou drive) : il est
  déplacé, pas copié (port `on_filed` de Pièces). **Ce qui reste dans A TRAITER est exactement ce qui
  n'est pas encore validé.** Les pièces reliées avant le 16 décembre gardent leur fichier sur place,
  renommé après une correction (port `renommer`). La fiche ne montre pas de Destination pour une
  source dossier (cachée, pas grisée) ; le serveur l'efface.
- **Nouveaux fichiers** (Seb, 16 décembre, maquette v8) : en haut de Pièces, une ligne jaune « 3
  nouveaux fichiers dans kDrive › A TRAITER » avec « Importer » (Accès au Financier). Le serveur
  liste les dossiers sources des imports actifs à l'ouverture de Pièces, sans rien lire ni créer
  (`GET /auto-import-pending`) ; « Importer » passe tout de suite ces imports
  (`POST /auto-import-pending/import`), leur fréquence ne change pas. Rien de nouveau : pas de ligne.
  **Remplacée le 17 décembre par la puce À traiter** (ci-dessous) ; les deux routes restent.
- **Puces À traiter et À valider** (Seb, 17 décembre, maquette https://claude.ai/artifact/F38Wy391i8ko5c8JMJv7FL,
  « ok c'est bon ») : en tête de Pièces, au niveau de Rapprocher. **Dossier d'entrée** : un seul par
  école, **pour toutes les saisons**, hors des dossiers de saison (ex. « ASC LA CIOTAT › A TRAITER ») ;
  l'appli range chaque pièce dans sa saison d'après sa date. Réglé dans À traiter › « Changer » : Docs ou
  un drive, puis le dossier. **À traiter** (badge = nombre de fichiers) : les fichiers du dossier
  d'entrée et des sources dossier des imports actifs qui ne sont pas encore une pièce, sans rien lire ;
  « Traiter les N pièces » au-dessus de la liste, « Traiter » par ligne, trombone pour ouvrir le fichier.
  Traiter = une pièce À valider par fichier (comme « Choisir sur un drive ») ; le fichier quitte le
  dossier à la validation. **À valider** : toutes les pièces À valider (hors « plus tard »), toutes
  natures et saisons, dans la revue (compte, transaction et son montant, nom, dossier proposés ;
  « Valider les pièces sûres ») ; les puces de nature ne comptent plus leurs À valider. Une transaction
  pour plusieurs pièces (« paie aussi ») et une pièce payée en plusieurs fois (écart, « Reste dû »)
  restent à vérifier, jamais dans les pièces sûres.
- **Destination** (sources HelloAsso et boîte mail seulement) : Docs ou un des drives, puis le dossier. **N'importe quel dossier**
  (Seb, 19 novembre) : les dossiers imposés du Financier ne servent qu'au rangement des pièces
  saisies avec « + », à « Reprendre les soldes » et au dépôt du bilan ; la compta ne dépend pas
  d'eux (la base garde où est le fichier). « Aucune » : la pièce garde le lien vers son fichier dans
  la source, rien n'est copié. **Source boîte mail : destination obligatoire** (Seb), « Aucune »
  n'est pas proposé : la pièce jointe y est déposée.
  **Source HelloAsso** : l'appli **reconstitue** une pièce par versement (PDF : date, campagne,
  montant, détail des paiements) ; avec une destination, ce PDF y est déposé sous le nom
  « … (reconstituée par l'appli).pdf ». La fiche le dit : « Pièces reconstituées par l'appli à
  partir des versements HelloAsso. Pour garder les vraies pièces, prenez comme source le dossier
  où elles sont déposées. » **Seule exception** à la règle du 10 novembre (l'appli n'invente
  jamais de fichier dans Docs), **accordée par Seb le 19 novembre** à condition que ce soit dit :
  le nom du fichier et une mention en tête du PDF (« Pièce reconstituée par l'appli à partir du
  versement HelloAsso »).
- **Regarder s'il y a de nouvelles pièces** : chaque heure, chaque jour, chaque semaine ou chaque
  mois, et à quelle heure (sauf « chaque heure ») ; heure de Paris. « L'appli regarde la source à
  ce rythme et crée une pièce pour chaque nouveau fichier. »
  Bouton **« Regarder maintenant »** (Seb, 19 novembre) : lance le passage de cet import tout de
  suite, puis dit ce qu'il a trouvé (« 1 nouvelle pièce, À valider dans Pièces » ou « Rien de
  nouveau »).
- **Statut de la pièce créée** : « À valider », seul choix pour l'instant (Seb) ; d'autres
  viendront peut-être.

### 4.1 Source boîte mail (Seb, 19 novembre : « analyse de toute la boîte »)

L'appli lit toute la boîte (dossier de réception). Un mail **sans pièce jointe PDF ou photo est
ignoré**. Un mail avec pièce jointe devient une pièce s'il répond à l'un des critères :

- **L'expéditeur est connu ou contient** … : par défaut les profs, l'URSSAF et les fournisseurs
  déjà payés (tiers des pièces existantes) ;
- **L'objet ou le texte contient** … : par défaut « facture, note d'honoraires, reçu,
  remboursement » ;
- **La pièce jointe montre un montant, une date, un SIRET ou un numéro de facture** (case, cochée
  par défaut), d'après le lecteur des factures.

Cases modifiables ; vide = le critère par défaut (en gris à l'écran). La **nature vient de l'expéditeur** quand il est connu
(un prof : Honoraires ; un adhérent qui demande un remboursement : Note de frais), sinon la nature
de la fiche. Le mail reste dans la boîte, l'appli ne le déplace ni ne le marque lu.

### 4.2 Source HelloAsso (Seb, 19 novembre : « HelloAsso est important »)

- **Un versement** = les paiements versés le même jour (`cash_out_date` de la copie HelloAsso,
  paiements en ligne payés et `CashedOut`). Une adhésion en plusieurs fois compte dans chaque
  versement qui a versé une de ses échéances, pour le montant de cette échéance (Seb, 19 novembre).
- **Une vente par versement**, À valider, fournisseur « HelloAsso », datée du jour du versement, une
  ligne par compte de produits (financier.md §8.12). La fiche montre les **formules** de la campagne
  de la saison ; la trésorière dit une fois le compte de chacune (« À choisir » : la ligne reste sans
  compte, à compléter dans Pièces). L'encaissement se rattache à la transaction bancaire du
  virement HelloAsso comme toute vente, jamais tout seul.
- Avec une destination : le PDF du détail (« Pièce reconstituée par l'appli à partir du versement
  HelloAsso », date, total, une ligne par paiement) est déposé sous « Versement HelloAsso AAAA-MM-JJ
  (reconstituée par l'appli).pdf » et relié à la vente. Sans destination : pas de fichier.
- Destination proposée (Seb, 20/11) : avec une saison choisie et pas encore de destination, l'écran
  prend Docs › Saison … › Financier › VENTES › COTISATIONS, aussi loin que ces dossiers existent
  (au moins VENTES) ; on peut la changer.
- **Part licence** (Seb, 20/11) : sous chaque formule, « dont licence … € ». Elle est prise sur le
  premier paiement de l'inscription (une adhésion en 3 fois la paie avec sa première échéance, au plus
  le montant de ce paiement) et va sur le **compte des licences à reverser** : un compte de tiers 467…
  du plan dont le libellé parle de licences. S'il manque, la fiche propose « Ajouter « Licences FFST à
  reverser » au plan » (4671, ou 4675 / 4678 si 4671 sert déjà, comme chez Contretemps). Sa catégorie
  de pièce est à part, jamais proposée ailleurs (comme 431 de la paie).
- **Remboursements** (Seb, 20/11) : un paiement remboursé après avoir été versé compte dans son
  versement (l'argent est arrivé), et son remboursement vient **en moins** dans le premier versement
  d'après le jour du remboursement (HelloAsso le reprend sur le versement suivant), sur les mêmes
  comptes (formule et part licence). Une ligne de vente peut donc être négative, le total restant
  positif (financier.md §8.12). Le jour du remboursement vient de `refundOperations` de HelloAsso
  (`refunded_on` de la copie). Un remboursement avant versement n'apparaît nulle part. Un versement
  dont le total serait nul ou négatif n'est pas créé ; un écart avec la banque se voit au rattachement.

## 5. Ce qui se passe à chaque passage

1. Pour chaque import actif dont l'heure est venue : lister la source (fichiers du dossier et de
   ses sous-dossiers ; mails de réception ; versements HelloAsso).
2. Écarter ce qui est **déjà vu** par cet import (même fichier : chemin, ou empreinte `sha256` s'il
   a été déplacé ou renommé ; même mail : identifiant du message) et ce qui est hors de la saison.
3. Lire le fichier (lecteur des factures) ; appliquer les critères (§4.1) pour un mail.
4. Destination : y déposer une copie du fichier (Docs : un nouveau fichier du dossier, c'est un
   fichier fourni par l'utilisateur, pas inventé ; drive : écrit dans le dossier). Source dossier :
   la pièce garde une copie de travail, rangée à la validation (§4).
5. Créer la pièce : nature de la fiche, état À valider, montant, date et tiers lus, comme une
   pièce du « + ». Les doublons de contenu sont signalés comme aujourd'hui (« même fichier que la
   pièce n° N »).

**Doublons, deux niveaux (Seb, 17 décembre)** :
- *Certain* : même contenu octet par octet (empreinte), quel que soit le nom. Dans À traiter, le
  fichier est grisé, sans lecture : « Déjà traité : « titre » du JJ/MM » s'il est déjà une pièce (pas
  refusée), « Même fichier que « nom » » s'il est deux fois dans la liste ; il n'est pas compté et
  « Traiter » le passe. L'empreinte se calcule en téléchargeant le fichier, une fois par fichier et
  date de modification, 30 au plus par affichage.
- *Probable* : un autre fichier, mais ce qui est lu est pareil (même nature, fournisseur, date,
  montant ; numéro de facture s'il y en a deux, égal). La pièce À valider dit « Sans doute la même
  facture que « titre » du JJ/MM », sans rien bloquer (deux pizzas le même jour existent).
- Un même nom avec un contenu différent n'est pas un doublon.
6. Noter le fichier comme vu, même s'il n'a pas donné de pièce (mail hors critères, fichier
   illisible), pour ne pas le relire à chaque passage.

Une source injoignable (drive déconnecté, boîte coupée) : le passage est sauté, la ligne de
Connexions le dit déjà ; rien n'est effacé.

## 6. Ouvrir le fichier d'une pièce

La base garde **où est le fichier** ; Pièces va l'y chercher à l'ouverture. Docs : comme
aujourd'hui (`nf_pieces.doc_node_id`). Drive : l'appli lit le fichier sur le drive et le montre
(visionneuse). Fichier déplacé ou renommé : retrouvé par son empreinte dans le dossier, sinon
« Fichier introuvable sur le drive » ; ses écritures restent (`financier.md` §8.11). L'appli
n'efface jamais rien sur un drive.

## 7. Données

Tables préfixées `autoimport_`, liées par `organization_id` (écoles étanches) :

- `autoimport_rules` : `organization_id`, `name`, `active`, `season_id`, `nature`
  (`achat`, `vente`, `frais`, `honoraires`), `source_kind` (`docs`, `drive`, `mail`, `helloasso`),
  `source_ref` (id du drive ou de la boîte), `source_path` (dossier), `target_kind` (`none`, `docs`,
  `drive`), `target_ref`, `target_path`, `frequency` (`hourly`, `daily`, `weekly`, `monthly`),
  `at_time`, `created_status` (`a_valider`), `mail_senders`, `mail_words`, `mail_need_amount`,
  `last_run_at`.
- `autoimport_seen` : `rule_id`, `source_key` (chemin ou identifiant du mail), `sha256`,
  `note_id` (nul si rien créé), `seen_at`. Effacer un import efface ses lignes `autoimport_seen`,
  jamais les `nf_notes`.
- `nf_pieces` gagne de quoi pointer un fichier de drive : `drive_id`, `drive_path` (le reste est
  déjà là : `sha256`, `taille`, `doc_node_id`). Composition : la pièce ne sait rien de l'import ;
  le nombre de pièces se compte par `autoimport_seen.note_id`.

## 8. Technique

- Code : `backend/src/auto_import/` (règles, passage, routes) et
  `frontend/src/modules/auto_import/` ; `module.py` avec `enabled_by_default=False`, allumé par
  migration dans les écoles de nature « combat ».
- Passage : un worker comme `app/sauvegarde_worker.py` (`app/auto_import_worker.py`), toutes les
  heures, qui lance les imports dont l'heure est venue.
- Sources par composition : une petite fonction par nature de source (lister, lire un fichier),
  branchée sur le service des drives (`core.md` §3), la boîte mail (`mail/imap.py`) et HelloAsso.
- Création de la pièce par le service existant des pièces (`notes_frais/service.py`), sans
  nouveau chemin d'écriture comptable.
- `guide.md` du module Financier mis à jour dans la même PR que l'écran.

## 9. Étapes de code (chacune une PR, sur le « vas-y » de Seb)

1. **Drives du club** dans Connexions, kDrive d'abord (`core.md` §3) : connexion, liste des dossiers,
   lecture d'un fichier. Nouveau point de branchement du core, accordé par Seb (19 novembre :
   « code tout et merge toi-même »). **Fait (19 novembre)** : `backend/src/drives/` (module
   `drives`, éteint par défaut, allumé pour les écoles « combat »), `core.drives` pour les autres
   modules ; kDrive demande aussi le numéro du kDrive ; Google Drive codé, proposé seulement quand
   le serveur a la clé du compte de service (étape 4).
2. **Écran Importation automatique de pièces** et source **Docs** : tableau, fiche, worker, création des pièces
   À valider, Voir, 🗑.
   **Fait (19 novembre)** : `backend/src/auto_import/` (module `auto_import`, éteint par défaut,
   allumé pour les écoles « combat ») ; tables `autoimport_rules`, `autoimport_seen` ; `nf_pieces`
   gagne `linked`, `drive_id`, `drive_path` : une pièce reliée (`linked`) n'est jamais rangée,
   déplacée ni mise à la corbeille par Pièces (`notes_frais/service.py`, `etablir(lien=…)`). Passages :
   une boucle dans le serveur (`auto_import.module.start_loop`, toutes les 5 minutes, lancée par
   `app.main.main()`, pas un conteneur de plus), 50 fichiers au plus par passage. Saison : date du
   fichier. Nature « Vente » : l'import attend (« Les ventes ne se saisissent pas encore dans
   Pièces »), les ventes n'existant pas encore dans Pièces.
3. Source et destination **drive** (kDrive), ouverture du fichier depuis le drive (§6).
   **Fait (19 novembre)** : source drive reliée sans copie (`drive_id`, `drive_path` sur la pièce),
   le fichier est relu sur le drive à chaque ouverture (copie de passage sous
   `NOTES_FRAIS_DIR/_drive/<école>/`) ; destination drive = une copie écrite dans le dossier choisi ;
   drive déconnecté ou coupé : l'import attend avec un message.
4. **Google Drive** dans Drives du club (partage du dossier avec l'adresse de l'appli).
   **Fait (19 novembre)** : codé à l'étape 1 ; la clé du compte de service se pose en fichier
   `backend/secrets/google_drive.json` sur le VPS (`/run/secrets/` dans le conteneur, comme la clé
   de la banque), marche à suivre dans DEPLOY.md §4 « Google Drive ». Tant que Seb ne l'a pas
   posée, Google Drive reste « pas encore proposé ». Limite de Google : déposer une copie dans un
   Google Drive personnel peut être refusé (compte de service sans espace) ; la lecture marche.
5. Source **boîte mail** (§4.1).
   **Fait (19 novembre)** : `auto_import/mail_source.py`, branchée sur les boîtes de Connexions
   (`core.mail_connection`) ; chaque passage lit les 120 derniers mails du dossier de réception,
   sans les marquer lus ni les déplacer (`Webmail.peek`). Une pièce par pièce jointe PDF ou photo.
   Champs vides = les critères par défaut montrés en gris : expéditeur = une personne de l'école
   (par son email), l'URSSAF ou un fournisseur déjà dans les pièces ; mots = facture, note
   d'honoraires, reçu, remboursement. Case « montant… » : le lecteur des factures lit la pièce
   jointe (lecture payante, seulement pour un mail qui ne répond à aucun autre critère). Nature :
   un prof de l'école → Honoraires, une autre personne de l'école → Note de frais, sinon la nature
   de la fiche.
6. Source **HelloAsso** (versements, `financier.md` §8.11).
   **Fait (19 novembre)**, une fois les ventes en ligne (§8.12, PR #401 et #402) :
   `auto_import/helloasso_source.py`, §4.2 ; colonne `autoimport_rules.helloasso_accounts`
   (formule → compte), route `GET /auto-import-helloasso` (formules et comptes de produits).

7. **Rangement à la validation et nouveaux fichiers** (Seb, 16 décembre, « tu peux coder ça »).
   **Fait** : `_ranger` de Pièces ne range plus une pièce À valider (sauf « plus tard ») ; la
   validation range puis appelle `on_filed`, qui met à la corbeille les fichiers sources
   (`AutoImport.filed`, clés de `autoimport_seen`) ; `trash` sur kDrive et Google Drive ; lecture
   récursive ; `AutoImport.pending` et ses deux routes. Pas de migration.
8. **« + › Choisir sur un drive »** (Seb, 16 décembre, étape 3 de l'ajout de pièces, `financier.md`).
   **Fait** : `GET /auto-import-browse` (dossiers et fichiers de Docs ou d'un drive, `done` = déjà une
   pièce pour un import de l'école) et `POST /auto-import-browse/pick` (une pièce À valider par fichier,
   nature proposée par la lecture, au nom de qui choisit). Les fichiers choisis sont notés vus par un
   import caché de l'école (`source_kind = "picked"`, inactif, jamais listé ni passé) : à la validation,
   `filed` les retire de leur dossier comme pour A TRAITER. Pas de migration.
9. **Puces À traiter et À valider** (Seb, 17 décembre). **Fait** : le dossier d'entrée est un import
   caché de l'école (`source_kind` `inbox_docs` ou `inbox_drive`, inactif, jamais listé ni passé ;
   `source_ref` = dossier de Docs ou drive, `source_path` = chemin), pas de migration ;
   `GET`/`PUT /auto-import-inbox` (fichiers à traiter, régler le dossier), `GET /auto-import-browse/file`
   (le trombone) ; traiter = `POST /auto-import-browse/pick`. Un fichier déjà devenu une pièce n'est
   repris par aucun import dossier. « Rangement des pièces › Utiliser le rangement proposé » règle le
   dossier d'entrée sur le A TRAITER qu'il crée, s'il n'y en a pas encore (port `on_inbox_created`,
   bug Seb 17/12). La liste est relue à l'ouverture de Pièces et de la puce, pas en tâche de fond. Pièces : compteur `a_valider` (sans les « plus tard ») ; l'écran écarte les « plus tard » du filtre `a_valider`.

## 10. Reste à décider

- D'autres statuts de pièce créée que « À valider ».
- Bulletins de salaire : décidé le 19/11, une nature de plus (« Paie », d'abord nommée « Bulletin de salaire », `financier.md`
  §8.11) ; une fiche d'import ne la propose pas encore (le lecteur ne lit pas les bulletins) : la pièce
  arrive en Achat et la trésorière change sa nature.
- Rendre réglables les dossiers imposés du Financier, si un club les refuse (chantier à part).
