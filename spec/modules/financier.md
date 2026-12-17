# AppBase — Module `finances` (onglet Financier)

Version 0.10, 29 octobre 2026 (§8 : dossiers de la trésorière Achats / Honoraires / Notes de frais / Ventes ; §8.3 bis : Virements, machine à états ; §8.9 : étapes 1 à 4 codées ; §8.7 : écritures recalculées, pas stockées). Statut : **décision de Seb, 20 octobre** : reprendre tel quel le
Financier de Sambo Admin (dépôt `test-python`) dans Contretemps, sous-module par sous-module, et
améliorer ensuite ; AppBase sera tiré de Contretemps.

Écrit comme un module AppBase (rien de propre à la danse) ; ce qui ne vaut que pour Contretemps est
marqué *(Contretemps)*. Les notes de frais ont leur propre spec (`notes-de-frais.md`) et vivent dans
le même onglet.

---

## 1. Objectif

Donner au trésorier, dans l'appli, ce qu'il fait aujourd'hui à la main ou dans Sambo Admin : voir
les comptes de l'organisation, faire le bilan de la saison, préparer la partie financière de
l'assemblée générale, et un prévisionnel. **Les chiffres viennent des relevés de la banque**, jamais
d'une saisie ni d'une IA ; l'appli calcule, l'assistant commente.

## 2. Accès et sous-modules

Onglet **Financier**, trésoriers et Super User seulement (`core.md` §4). Sous-onglets, dans l'ordre :

1. **Comptes** (§3) — fait.
2. **Pièces** (§8) — à faire ; reprend le sous-onglet **Notes de frais** (`notes-de-frais.md` §7,
   décision de Seb, 29 octobre), qui disparaît.
3. **Bilan** (§4) — fait ; documents de l'AG à faire (§8.6).
4. **Assemblée générale** (§5) — fait.
5. **Prévisionnel** (§6) — fait.

**Aide en ligne comptabilité** (Seb, 20 novembre 2026 ; maquette validée
https://claude.ai/artifact/CZxrkQGxWLxEwepgf8jkSW) : dernière entrée du menu ⋯ des cinq sous-onglets ; une page
fixe (`finances/AideComptabilite.jsx`), ← revient au sous-onglet d'où l'on vient. Courte, pour un public qui connaît
la compta : une phrase qui relie transactions, pièces, comptes et Balance ; définitions (pièce et ses natures avec un
exemple, transaction, compte, classe) ; processus (rattacher, rapprocher, le compte de la pièce est imposé à la
transaction) ; documents du bilan (minimum, en appui, ce qui se voit à tout moment) ; point de départ (soldes de
l'an dernier) ; états d'une transaction puis d'une pièce, chacun avec son schéma. Texte de référence :
https://claude.ai/artifact/4Vy3QiZP37sbd8eC5WfBS3. Elle suit l'écran : un nom qui change à l'écran change ici.

Chaque sous-module expose ses actions à l'Assistant IA (`assistant-ia.md` §3, `actions.py`) : cible
de Seb, « fais-moi le PPT de l'AG de cette année à partir de celui de l'année dernière et du bilan
financier de cette année ». Fait, cette version (§7).

## 3. Comptes

### 3.1 Le relevé fait foi

Le trésorier dépose les **relevés PDF de la banque** (Crédit Mutuel : compte courant, Livret Bleu),
un par un ou en archive (zip, 7z, tar), depuis le menu **⋯ › Importer des relevés**. Chaque relevé
est lu mot à mot (position sur la page) et **vérifié au centime** : solde de début + opérations =
solde de fin, sinon il est refusé avec le message de la banque. Un relevé déjà importé (même compte,
même période) est ignoré : on peut redéposer toute une archive. Le compte rendu de l'import
(importés, déjà présents, laissés de côté, refusés) s'affiche dans l'écran.

**Revue avant l'import (Seb, 9 novembre 2026 ; maquette
https://claude.ai/artifact/Cfxf9LG6GKEmYC19vd3dv2)** : l'appli lit d'abord les fichiers **sans rien
écrire** (ni lignes dans Comptes, ni PDF dans Docs) et montre sa proposition dans un tableau façon
Excel, une ligne par relevé : **Fichier | À quoi il correspond | Compte | Rangé dans** (« Compte
courant …20401, oct. 2025 » ; étiquettes « déjà importé », « ignoré » pour un fichier qui n'est pas un
relevé ; « Rangé dans » = « 2023-2024 › 401 », étiquette « saison créée » quand l'import la crée).
**Saison passée à créer** (Seb, 9/11) : au-dessus du tableau, « Saison 2023-2024 à créer, comme dans Admin ›
Saisons (sans rien recopier) : du … au … », dates proposées avec les mêmes jour et mois de début que les
saisons de l'école (1er septembre à défaut), sur un an, raccourcie si elle chevaucherait la suivante,
modifiables ; créée à Valider seulement (refusée : message, la revue reste ouverte). Le
compte est deviné par le numéro lu sur le relevé (ou contenu dans l'IBAN d'un compte relié à la
banque) ; un compte inconnu est proposé comme « Nouveau : <nom> » ; il se change dans sa case
(autre compte, « Ne pas importer ») ; « À choisir » bloque Valider. **Valider** importe avec les
comptes choisis et range les PDF (§8, dossiers RELEVES BANCAIRES) ; **Annuler** ne change rien. Sur
téléphone, le tableau glisse vers la gauche. Routes : `POST /finances/import/preview` (lecture),
`POST /finances/import` avec `choices` (un choix par relevé, dans l'ordre).

**Grille des relevés (Seb, 9 novembre 2026 ; maquette https://claude.ai/artifact/5T8GbmNkh9UsnXKYC1krep)** :
Comptes › ⋯ › **Relevés**, plein écran avec « ← Comptes ». Une puce par saison (pastille rouge si un
relevé y manque), puis un tableau une ligne par compte, une case par mois de la saison :
✓ vert = couvert par un relevé (toucher ouvre son PDF dans Docs) ; – vert clair = **aucun mouvement**,
le relevé suivant repart du même solde (un livret n'a pas de relevé les mois sans opération) ;
! rouge = **il manque un relevé**, les soldes de deux relevés ne se suivent pas ; ↓ orange = après le
dernier relevé, la banque reliée montre des opérations ce mois-là (relevé à importer) ; ? gris = après
le dernier relevé, **en attente du prochain** (on ne peut pas savoir avant lui s'il y a eu du
mouvement) ; vide = avant le premier relevé importé ou mois à venir. Dessous : « Il manque N relevés
en <saison> : … » et le bouton Importer des relevés. Route : `GET /finances/statements/calendar`.

Pas de saisie manuelle d'opérations. Pas d'import CSV pour l'instant (un CSV n'a pas de soldes à
vérifier). La **connexion bancaire** (§3.5) ajoute des opérations provisoires « en attente du
relevé » ; le relevé qui les couvre les remplace.

### 3.2 L'écran

Repris de Sambo Admin :

- En-tête : **Total des comptes** (ou le compte choisi), solde par compte, « au jj/mm/aaaa ».
- Puces : comptes affichés (**Tous**, puis une puce par compte, sous le nom que lui donne le
  trésorier, autant de comptes qu'il en faut ; avant : CC + Bleu, deux comptes), **Graphique** |
  **Tableau**.
- Filtres : menu Catégories (toutes, les 5 plus grosses opérations, les 5 opérations les plus fréquentes — même libellé, sans dates ni numéros, au moins deux fois —, une catégorie ; des opérations et non des catégories depuis le 28 octobre 2026, Seb) et
  recherche dans tout ce que montre la ligne (dates d'opération et de valeur, libellé, détail, catégorie, montant — « 276 » trouve −276,00 € —, compte, compte du plan comptable, pièce), sans accents. Avec un filtre : nombre d'opérations,
  recettes, dépenses, net, détail par catégorie.
- **Graphique** : courbe du solde (ou du cumul des opérations retenues), périodes 3M / 6M / 1A / Max
  / **Saisons** (une courbe par saison de l'organisation, superposées du début à la fin de saison,
  chaque saison masquable d'un appui dans la légende), infobulle des opérations du jour. En **Saisons**,
  pas de cadre posé sur les courbes (Seb, 21 novembre 2026) : la date et le solde de chaque saison
  s'affichent dans une ligne au-dessus du graphe tant que le doigt est posé, et s'effacent quand il se lève.
- **Tableau** : date, libellé (catégorie, compte, détail), montant, solde de chaque compte, total ;
  50 lignes puis la suite en descendant. Un **virement entre deux comptes de l'organisation** n'occupe
  qu'une ligne (⇄, catégorie « Virement interne », total inchangé) ; sur un compte seul, c'est une
  opération ordinaire.
- Bas de page : périodes couvertes par les relevés, par compte, et les **trous** (« il manque un relevé
  entre le … et le … »).

Catégories : par mots-clés dans le code (`finances/categories.py`, liste de Sambo Admin), « Autres »
sinon. Catégories modifiables par le trésorier : amélioration à faire plus tard.

### 3.3 Données

Tables `fin_accounts` (organisation, numéro, nom, nature courant / livret ; unique par organisation
et numéro), `fin_statements` (compte, période, soldes de début et de fin, fichier ; unique par compte
et période), `fin_operations` (compte, relevé, rang, date, date de valeur, libellé, détail, montant en
centimes, opération jumelle du virement interne). Pas de saison : l'historique les traverse. Chaque
organisation ne voit que ses comptes (`org_id`).

### 3.4 Routes

`POST /finances/import` (fichiers), `GET /finances/ledger[?account=id]`, `GET /finances/seasons`.
L'appli hôte fournit le membre (`finances_contretemps/adapter.py` : trésorier, ou Super User avec
l'école choisie par l'en-tête `X-Ecole-Id`) et les saisons de l'organisation.

### 3.5 Connexion bancaire (28 octobre 2026)

Seb : brancher le vrai compte de l'école (Contretemps : CIC Lyonnaise de Banque, **trois comptes**,
401 compte courant, 403 compte courant des honoraires des professeurs, 402 Livret A). Repris de
Sambo Admin (`test-python`, `bankaccounts/` et `bankstatements.sync_live`), par **Enable
Banking** (agrégateur PSD2), pour plusieurs organisations :

- **Menu ⋯ › Se connecter aux comptes en banque** (nom choisi par Seb le 28 octobre) : un volet du même nom. Sans banque : choisir la banque dans la liste
  d'Enable Banking (recherche), l'espace (**Professionnels et associations** ou **Particuliers**),
  puis **Aller à ma banque** : on s'identifie chez la banque, on valide sur son téléphone, on
  revient sur l'appli. Banque connectée : « CIC · accès jusqu'au … · lue le … », **Actualiser**,
  **Reconnecter ou changer de banque**, les comptes lus à la banque (case à cocher : suivi ou non ;
  une carte, sans IBAN, n'est jamais proposée) et le **nom de chaque compte** (modifiable, aussi
  pour un compte venu des relevés ou sans banque connectée ; la fin du numéro, « n° …20401 », est
  affichée à côté pour distinguer deux comptes de même nature).
- **Fiche d'un compte** (Seb, 28 octobre) : une pastille de compte choisie, le lien « Voir le
  compte » sous son nom ouvre sa fiche : nom (modifiable), IBAN s'il est relié à la banque (sinon
  le numéro lu sur les relevés), **compte au Grand livre** (modifiable), nature, banque reliée ou
  non, périodes couvertes par les relevés. Le clic sur une pastille garde son rôle (choisir le
  compte affiché).
- **Compte au Grand livre** (Seb, 10 novembre 2026, simulation 2024-25) : chaque compte bancaire
  est 512 + son rang (5121, 5122…) ; la trésorière peut lui donner le numéro de son ancien
  logiciel (5123, 5124, 5125 chez EBP) pour que la Balance et le Grand livre se lisent pareil
  (`fin_accounts.ledger_number`). 512 suivi de chiffres, jamais le numéro d'un autre compte ; le
  journal de banque suit (BQ + dernier chiffre). À faire avant de saisir les soldes de départ,
  qui portent le numéro.
- Relevés : une ligne datée **sans montant** (CIC, livret : « NOUVEAU TAUX DU LOBNL TRIPLEX ») est
  une information, ignorée ; le solde reste vérifié au centime (28 octobre 2026).
- **Une banque par organisation**, choisie au moment de connecter. Le serveur ne garde que ce qui
  est commun : identifiant de l'application, clé privée (fichier monté en lecture seule, jamais
  dans le dépôt ni dans une variable), adresse de retour (`DEPLOY.md` §4).
- **Retour de la banque** : une seule adresse, `GET /finances/bank/return` (publique) ; `state`,
  aléatoire et valable 30 minutes, dit quelle organisation revient. Le serveur termine la
  connexion puis renvoie vers l'adresse de l'école (`?banque=ok|annule|erreur`), où l'écran
  Comptes l'annonce et ouvre le volet.
- **Lecture** : solde (comptable de clôture de préférence) et opérations des 90 derniers jours
  des comptes suivis, à la connexion puis par **Actualiser** (les banques limitent les lectures
  automatiques à environ quatre par jour). Seules les opérations **postérieures au dernier relevé**
  du compte sont gardées, en provisoires (`source = banque`) ; elles sont remplacées à chaque
  lecture (lire deux fois n'ajoute rien).
- **Compte sans relevé** : créé depuis son IBAN (numéro = IBAN, nature courant ou livret selon la
  banque, nom par défaut « <produit> <3 derniers chiffres du compte> », ex. « Compte courant
  401 ») ; son solde lu à la banque sert de point de départ. Un relevé importé ensuite se rattache
  au même compte (son numéro est dans l'IBAN) et efface les provisoires qu'il couvre : le relevé
  fait foi.
- **Expiration** : 180 jours au plus ; le volet le dit, « Reconnecter la banque ».
- **Sans contrat Enable Banking**, l'application ne lit que les comptes que son propriétaire y a
  d'abord liés (Control Panel) : l'école de Seb, pas d'autres écoles.

Données : table `fin_bank_connections` (une ligne par organisation : banque, pays, espace,
session chiffrée, expiration, comptes autorisés et suivis, `state` en attente, dernière lecture,
dernière erreur) ; `fin_accounts` gagne `bank_uid`, `bank_balance` (centimes) et
`bank_balance_date`. Migration `f1a3c5e7b9d0`. Routes : `GET /finances/bank`,
`GET /finances/bank/banks?q=`, `POST /finances/bank/connect`, `GET /finances/bank/return`,
`PUT /finances/bank/accounts`, `POST /finances/bank/sync`, `PUT /finances/accounts/{id}`.

**Lecture automatique et rappel (codés le 10 novembre 2026)** : le programme de fond
(`app.relance_worker`) regarde toutes les 15 minutes et relit une organisation dont la dernière
lecture a plus de 12 heures (deux lectures par jour, les banques en tolèrent quatre) ; une erreur
reste dans le volet (« dernière erreur »), le tour suivant réessaie. Une semaine avant la fin de
l'accès, les personnes qui ont le droit Financier reçoivent une notification « Accès à la banque
bientôt expiré » (une fois par accès : `expiry_reminded_at`, remis par une reconnexion). Le
conteneur du programme de fond doit voir la clé (volume `/run/secrets`, comme `backend`).

Pas encore fait : lecture des relevés PDF du CIC (écrite pour le Crédit Mutuel, à vérifier).

## 4. Bilan

Repris de Sambo Admin (`financialreports/`). Un **bilan** est le compte d'exploitation d'une saison,
calculé par l'appli à partir des opérations de tous les comptes (§3), virements internes exclus.

### 4.1 Ce que fait l'appli, ce que fait l'analyse

- **L'appli calcule** : recettes et dépenses par catégorie et par mois, résultat, soldes de début et
  de fin (tous les comptes), et la **vérification** « solde de début + recettes − dépenses = solde de
  fin réel » (écart affiché sinon). Saison en cours : arrêtée au dernier jour connu des comptes.
  Comparaison avec la saison précédente (écart en % par catégorie) et rappel des trois saisons
  d'avant.
- **L'analyse** (modèle de langage, jamais nommé « IA » à l'écran) classe les opérations restées
  dans « Autres » (marquées « classé automatiquement ») et écrit **5 lignes** de commentaire selon
  les consignes du trésorier. Elle ne produit aucun chiffre : le tableau est recalculé avec son
  classement. Les classements d'un bilan **Officiel** servent de référence aux bilans suivants.
- Modèle au choix (Haiku, Sonnet par défaut, Opus, Fable), **coût** affiché en euros et noté dans
  Ressources (catégorie « Financier : analyse des bilans »). Le calcul tourne en arrière-plan, l'écran
  relit le bilan jusqu'à la fin.

### 4.2 L'écran

Sous-onglet **Bilan** : saison (celle en cours par défaut, nombre de bilans par saison), puces
Tous | Brouillon | Validé | Officiel, liste des bilans (nom, état, modèle, coût, date ; suppression).
**⋯ › Nouveau bilan**. Un bilan : nom, état, consignes pour l'analyse, modèle, coût cumulé ;
**Enregistrer** et **Produire le bilan** ; résultat : période, vérification, quatre chiffres
(recettes, dépenses, excédent ou déficit, solde de fin, avec la saison précédente), analyse, tableau
**Par catégorie** (avec écart) ou **Par mois** (le modèle du trésorier) ; téléchargement **Excel** et
**PDF**. Un seul bilan Officiel par saison : passer un bilan en Officiel ramène l'ancien en Validé.

Sous le graphique et ses boutons de téléchargement : la ligne dépliable **« Opérations prévues
(N) »**, fermée par défaut (§6.4).

Laissé de côté de Sambo Admin : réordonnancement des cartes, consignes enregistrées ; pas de fichier
Docs (décision de Seb : les produits seront rangés dans Docs › Financier plus tard).

### 4.3 Données et routes

Table `fin_reports` (organisation, saison, nom, état brouillon / valide / officiel, consignes,
modèle, coût cumulé en dollars, résultat JSON, statut du calcul, erreur). Routes
`GET /finances/reports?seasonId=`, `POST /finances/reports`, `GET|PUT|DELETE /finances/reports/{id}`,
`POST /finances/reports/{id}/run`, `GET /finances/reports/{id}/download?format=xlsx|pdf`.

## 5. Assemblée générale

Repris de Sambo Admin (`generalassemblies/`). Une **AG** est la base du PowerPoint de l'assemblée
générale d'une saison, préparée à partir du bilan de la saison (§4) et du PowerPoint de l'AG
précédente.

### 5.1 Ce que fait l'appli, ce que fait le calcul

- Chaque AG garde au plus **trois PowerPoint**, un par sorte : le **modèle** (l'exemple dont on
  reprend la mise en page : fichier de l'ordinateur, PowerPoint d'une autre AG, ou par défaut le
  PowerPoint final de l'AG officielle de la saison précédente, sinon le **modèle général** de
  l'organisation envoyé depuis ⋯), le **produit** (par le dernier calcul) et le **modifié** (retouché
  par le trésorier et renvoyé dans l'appli). Un nouveau fichier remplace celui de la même sorte.
- **Produire le PowerPoint** : le modèle de langage (jamais nommé « IA » à l'écran) reçoit le plan
  du modèle (zones de texte de chaque diapo), les chiffres du bilan de la saison (l'officiel, sinon
  le validé, sinon le brouillon le plus récent ; aucun bilan calculé : refusé) et les inscrits par
  saison. Il réécrit les diapos du trésorier (rapport d'activité, bilan, recettes, dépenses,
  résultat, prévisionnel), met les années à jour et marque **« À compléter »** (surligné en jaune) ce
  qu'il ne sait pas. **L'appli place ce texte dans le modèle** sans toucher à la mise en page et
  **vérifie chaque montant** écrit : tout montant qui ne vient ni du bilan ni des consignes est
  signalé (« Diapo n : x € ne vient pas du bilan, à vérifier »).
- Modèle au choix, coût en euros noté dans Ressources (« Financier : PowerPoint des assemblées
  générales »). Calcul en arrière-plan, l'écran relit l'AG jusqu'à la fin.

### 5.2 L'écran

Sous-onglet **AG** : même écran que Bilan (saison, puces d'état, liste ; **⋯ › Nouvelle AG**,
**⋯ › Modèle général de PowerPoint…**). Une AG : nom, état, PowerPoint modèle (« Choisir un
fichier », « Prendre le PowerPoint d'une autre AG… »), consignes, modèle, coût cumulé ;
**Enregistrer** et **Produire le PowerPoint** ; résultat : puces Modèle | Produit | Modifié,
téléchargement, bilan et modèle utilisés, montants à vérifier, résumé en 3 lignes, **aperçu des
diapos** (images par LibreOffice Impress s'il est installé sur le serveur, sinon le texte de chaque
diapo ; appui = plein écran) avec un point sur les diapos écrites par le calcul ; **Importer le
PowerPoint modifié**. Un seul PowerPoint officiel par saison.

*(Contretemps)* L'image Docker n'a que LibreOffice Writer et Calc : ajouter
`libreoffice-impress-nogui` au `backend/Dockerfile` pour les images des diapos (à faire par Seb).
Sous le graphique et ses boutons de téléchargement : la ligne dépliable **« Opérations prévues
(N) »**, fermée par défaut (§6.4).

Laissé de côté de Sambo Admin : réordonnancement des cartes, consignes enregistrées.

### 5.3 Données et routes

Tables `fin_assemblies` (mêmes colonnes que `fin_reports`, résultat JSON : bilan et modèle
utilisés, diapos écrites, résumé, montants à vérifier) et `fin_assembly_files` (AG, numéro, origine
modele / genere / envoye, nom, provenance). Fichiers `data/finances/assemblies/<organisation>/<AG>/v<n>.pptx`
(volume Docker, `FINANCES_DIR`), modèle général `<organisation>/modele.pptx`. Routes
`GET|POST /finances/assemblies`, `POST /finances/assemblies/template`,
`GET /finances/assemblies/model-sources`, `GET|PUT|DELETE /finances/assemblies/{id}`,
`POST …/{id}/run`, `POST …/{id}/upload`, `POST|PUT …/{id}/model`, `GET …/{id}/download?kind=`,
`GET …/{id}/files/{kind}/slides` et `…/slides/{n}.png`.

## 6. Prévisionnel

Repris de Sambo Admin (`forecasts/`). Un **prévisionnel** prévoit le solde de tous les comptes de
l'organisation, semaine par semaine, d'une date de départ jusqu'à la fin de la saison.

### 6.1 Ce que fait l'appli, ce que fait le calcul

- **L'appli prépare les données** : solde réel à la date de départ (celle du prévisionnel, sinon le
  dernier jour connu des comptes, au plus aujourd'hui ; saison terminée : une date est obligatoire,
  pour tester le prévisionnel sur le passé), solde au début de la saison, semaines jusqu'à la fin
  de saison (avec les mois qui commencent), ce qui est déjà passé sur le mois en cours, les 12 mois
  précédents par catégorie, leur moyenne mensuelle et la liste brute de leurs opérations. **Échéances HelloAsso à venir** (§6.4) :
  quand le module HelloAsso est allumé, les paiements en plusieurs fois pas encore encaissés de la
  saison et ce qui attend chez HelloAsso (§6.4, des faits, sans règle déduite), passés par
  le port de l'appli hôte (`finances_contretemps/`) ; sinon rien, le modèle fait sans. Pas
  d'inscrits.
- **Produire le prévisionnel** : le modèle de langage (jamais nommé « IA » à l'écran) n'écrit
  aucun chiffre : il écrit une **formule Python** `prevoir(donnees, p)` d'après les consignes du
  trésorier et déclare ses **curseurs** (nom, libellé, min, max, défaut, pas, unité) et ses
  **hypothèses** (§6.4), avec une explication en quelques phrases. La formule rend la **liste des
  opérations futures** (§6.4) ; **l'appli en tire la courbe** (solde de départ + cumul, une valeur
  par semaine), si bien que le graphique et le tableau ne peuvent pas se contredire. **L'appli vérifie la formule** (une seule fonction, imports
  limités à `math` et `datetime`, ni fichier, ni réseau, ni nom ou attribut commençant par `_`) et
  **l'exécute à part** (processus séparé, `python -I`, garde-fous d'audit, délai maximal). Une
  formule refusée ou en erreur est renvoyée une fois au modèle pour correction.
- **Bouger un curseur rejoue la formule** sans rappeler le modèle ; la position des curseurs est
  enregistrée et reprise au calcul suivant (si le curseur existe toujours).
- Modèle au choix, coût en euros noté dans Ressources (« Financier : prévisionnels »). Calcul en
  arrière-plan, l'écran relit le prévisionnel jusqu'à la fin. Plusieurs prévisionnels officiels par
  saison (ce sont des hypothèses, pas un document de référence).

### 6.2 L'écran

Sous-onglet **Prévisionnel** : même écran que Bilan (saison, puces d'état, liste ; **⋯ › Nouveau
prévisionnel**). Un prévisionnel : nom, état, date de départ (raccourcis « Aujourd'hui », « Début
de saison », « Dernier relevé »), consignes, modèle, coût cumulé ; **Enregistrer** et **Produire le
prévisionnel** ; résultat : **Formule** (Explication | Formule Python, encart « Formule vérifiée »),
**Curseurs** (un curseur par paramètre, « Revenir aux défauts »), trois chiffres (solde au début de
saison, solde prévu en fin de saison, résultat prévu), **graphique** : réalisé de la saison, prévision
en pointillés, réel après le départ quand la date est passée, ligne d'équilibre (solde de début de
saison), saisons précédentes superposées au choix (retenu sur l'appareil) ; téléchargement en
**image** ou **PDF** avec les mêmes saisons.

Sous le graphique et ses boutons de téléchargement : la ligne dépliable **« Opérations prévues
(N) »**, fermée par défaut (§6.4).

Laissé de côté de Sambo Admin : réordonnancement des cartes, consignes enregistrées, zones
repliables mémorisées, inscrits HelloAsso.

### 6.3 Données et routes

Table `fin_forecasts` (mêmes colonnes que `fin_reports`, plus `start_date` et `params` : dernière
position des curseurs ; résultat JSON : formule, explication, curseurs, données, courbe). Routes
`GET|POST /finances/forecasts`, `GET|PUT|DELETE /finances/forecasts/{id}`, `POST …/{id}/run`,
`PUT …/{id}/params`, `GET …/{id}/download?format=png|pdf&seasons=`.

### 6.4 Opérations prévues et hypothèses (Seb, 18/11/2026)

Maquette validée : https://claude.ai/artifact/Cpa2e2G1aFAKXB8hGppBEG. Le tableau sert à **rassurer
le lecteur** : chaque chiffre de la courbe se retrouve sur une ligne, et chaque ligne dit sur quoi
elle repose.

- **Ce que rend la formule** : `prevoir(donnees, p)` renvoie la liste des opérations hypothétiques
  `{"date", "libelle", "categorie", "montant", "hypothese"}` entre le lendemain de la date de
  départ et la fin de la saison (recettes positives, dépenses négatives, virements internes exclus).
  `hypothese` est le code d'une hypothèse déclarée (`"H1"`…).
  L'appli refuse (et renvoie une fois au modèle) une date hors période, un montant non numérique ou
  un code d'hypothèse non déclaré.
- **Partage des rôles (Seb, 18/11)** : **l'appli donne des faits, le modèle en tire les règles,
  l'appli vérifie les totaux.** Chaque association a ses propres rythmes (dates d'échéances, jour du
  virement de la plateforme de paiement…) : l'appli n'en déduit aucun, le modèle les trouve au cas
  par cas.
  - **Faits donnés par l'appli** : `donnees["helloAsso"]` (null sans HelloAsso) = paiements à venir
    `[{"date", "montant", "adherents", "echeance"}]`, montant encaissé par HelloAsso et pas encore
    versé, total sûr, impayés et résiliés (non comptés) ; et `donnees["operations12Mois"]` : la
    liste brute des opérations des 12 mois avant le départ `[{"date", "libelle", "montant"}]`
    (virements internes exclus), en plus des totaux par catégorie.
  - **Consignes fixes de l'appli, en deux parties** (Seb, 18/11 : le prévisionnel marche aussi sans
    HelloAsso, par exemple à Contretemps) : une partie générale toujours envoyée, et un court
    paragraphe HelloAsso **ajouté seulement quand l'école a HelloAsso relié** :
    « HelloAsso : l'argent HelloAsso donné dans les données est sûr, compte-le en entier et une
    seule fois. HelloAsso ne verse pas le jour du paiement : il vire une fois par mois, à un jour
    que tu retrouves dans les opérations des 12 derniers mois. Les paiements en plusieurs fois
    tombent à des dates fixes, à retrouver dans les échéances à venir. » Sans HelloAsso : ni ce
    paragraphe, ni lignes sûres ; toutes les opérations sont des hypothèses.
  - **Ce que le modèle cherche** (liste dans ses consignes) : le calendrier des échéances (paiements
    en une ou trois fois : 1re à l'adhésion puis dates fixes), le jour des versements de la
    plateforme vers le compte (HelloAsso vire chaque mois à date fixe, réglage propre à chaque
    association : l'argent n'arrive pas le jour du paiement), les dépenses fixes, la saison des
    inscriptions. **Chaque hypothèse cite sa preuve** (« H2 : HelloAsso vire le 10 de chaque mois,
    vu sur les 6 derniers virements des relevés »).
  - **Lignes sûres** : une opération dont l'argent vient des faits HelloAsso porte `"sur": true`
    et l'hypothèse qui fixe sa date ; étiquette **« Sûr · H2 »** (le montant est sûr, la date vient
    de H2). **L'appli vérifie** que la somme des lignes sûres est égale au total sûr de HelloAsso, au
    centime : sinon la formule est renvoyée une fois au modèle (ni invention ni double compte).
    Tout le reste est une hypothèse, même un loyer qui revient chaque mois.
- **Ce qui vient de HelloAsso est expliqué** (Seb, 18/11). Les faits sont écrits par l'appli : la
  campagne et la date de la dernière relecture, combien ont payé en une fois ou en plusieurs, le
  total sûr, ce qui est encaissé chez HelloAsso et pas encore versé, ce qui n'est **pas** compté
  (impayés avec leur montant, adhésions résiliées). Les règles trouvées (dates fixes, jour du
  virement) sont les hypothèses du modèle, avec leur preuve. Il faut ajouter à la synchronisation
  HelloAsso l'état de versement des paiements (`cashOutState`, `cashOutDate`). Sans HelloAsso : « Aucune ligne sûre : HelloAsso n'est
  pas relié ».
- **Hypothèses** : déclarées par le modèle dans le même appel que la formule (pas d'appel en plus) :
  `[{"code": "H1", "texte": "…"}]`, une phrase simple chacune. Une hypothèse qui dépend d'un curseur
  écrit sa valeur entre accolades (`"Salaire du prof : {salaire} € par mois"`) : l'appli la remplace
  par la position du curseur, donc la phrase suit le curseur sans rappeler le modèle.
- **L'écran** (Financier › Prévisionnel › un prévisionnel) : sous le graphique, bouton dépliable
  « Opérations prévues (N) », fermé par défaut. Ouvert : tableau **Date | Libellé (catégorie et
  étiquette dessous) | Montant | Solde prévu**, une seule colonne de solde, tous comptes ensemble
  (le prévisionnel ne sait pas sur quel compte tombe une opération). Première ligne : « Solde réel
  à la date de départ » ; la dernière tombe sur le « Solde prévu » des trois chiffres. Étiquette
  verte **Sûr** ou orange **H1**, **H2**… Sous le tableau, « Sur quoi reposent ces opérations » :
  l'explication de ce qui vient de HelloAsso, puis une ligne par hypothèse. Bouger un curseur met à jour graphique,
  tableau et hypothèses ensemble.
- **Prévisionnels déjà produits** : ils n'ont qu'un solde par semaine ; le tableau affiche « Produire
  à nouveau le prévisionnel pour voir ses opérations ».

## 7. Actions de l'Assistant IA

Comme les autres modules (`assistant-ia.md` §3), le Financier ouvre ses actions à l'assistant
dans `finances_contretemps/actions.py` (il faut passer du compte de Contretemps au `Member` du
module). Chacune propose une carte Faire / Annuler, et ne fait au clic que ce que le bouton
« Produire… » du sous-onglet fait déjà ; le calcul tourne en arrière-plan, le résultat se lit
dans l'appli. Réservées aux trésoriers et au Super User (refus sinon) :

| Action | Ce qu'elle fait |
|---|---|
| `produce_financial_report` | Crée un bilan (saison par son nom, ou la saison en cours ; nom, consignes, état, modèle) et lance son calcul. |
| `produce_general_assembly` | Crée une AG et lance le PowerPoint : il faut un bilan calculé (sinon refus qui renvoie au bilan) et un PowerPoint modèle (par défaut l'AG officielle de la saison précédente, sinon le modèle général ; ou `template` : une AG désignée par son nom ou sa saison, « modèle général »). |
| `produce_forecast` | Crée un prévisionnel (date de départ facultative, vérifiée dans la saison) et lance son calcul. |

Pas d'action pour importer des relevés : il faut un fichier, que l'assistant ne transmet pas
aux actions.

**Tout le Financier ouvert à l'assistant (Seb, 30 octobre 2026).** Le code est dans
`finances_contretemps/lectures.py`, et Pièces dans `notes_frais_contretemps/actions.py`.

- **Lectures** (réponse sans carte, en JSON calculé par l'appli) :
  - le plan des écrans et des boutons, et les règles de l'appli (à classer, Simple / Complet,
    lettrage) : `finances_contretemps/guide.md`, lu par l'outil `app_guide` de l'assistant ;
  - `finance_bank_accounts`, `finance_operations` (filtres saison, dates, libellé, compte du
    plan, sans compte, sans pièce), `finance_operation` (fiche et écritures d'une ligne) ;
  - `finance_chart` ;
  - `finance_reports`, `finance_report` (contenu du bilan, analyse, rapport financier rédigé) ;
  - `finance_ag_document` (synthèse, balance, grand livre, honoraires) ;
  - `finance_assemblies`, `finance_assembly_slides` (texte de chaque diapo) ;
  - `finance_forecasts` ;
  - `expense_notes` (pièces à valider, à payer, terminées).
- **Écritures** (carte Faire / Annuler) :
  - `set_operation_accounts` : confirmer le compte de lignes choisies par numéro ou par
    libellé ; sans compte donné, l'appli confirme ses propositions ;
  - `recalculate_financial_report`, `write_financial_statement`, `store_ag_document` ;
  - `edit_chart_account` (ajouter, renommer, mots-clés, activer), `delete_chart_account`
    (supprime un compte jamais utilisé, désactive sinon ; un compte de tiers est toujours désactivé,
    jamais supprimé : son numéro reste pris, Seb 10 novembre), `set_accounting_level` (Complet,
    sans retour) ;
  - `review_expense_notes` : valider et refuser plusieurs pièces sur une seule carte. On
    demande « propose-moi les validations » ; l'assistant lit les pièces à valider, explique
    chaque proposition, puis présente la carte ;
  - `mark_expense_notes_paid`.
- **Laissés aux écrans** (gestes rares) : clôture, import de relevés et connexion à la banque.

**Le reste du Financier (Seb, 20 novembre 2026 : « tout le Financier »).** Code dans
`finances_contretemps/preparer.py` ; mêmes services et mêmes droits que les routes des écrans.

- **Lectures** : `finance_balance` (Comptes › Balance, puces Balance | Grand-livre | Compte de
  résultat, saison et dates au choix ; le Compte de résultat à côté de la saison d'avant) ;
  `finance_ag_document` prend aussi `bilan` (Bilan actif-passif, Engagement) et dit que `synthese`
  est le « Compte de résultat » de l'écran ; `finance_preparation` (une partie de Bilan › Préparer :
  etapes, releves, soldes_depart, fin_annee, ecritures_main, budget, documents) ; `finance_cash` ;
  `finance_chart_proposals`.
- **Écritures** (carte Faire / Annuler) : `set_season_budget` (montants prévus, « Reprendre le
  réalisé ») ; `validate_year_end_entries` (« Valider mes choix », le choix conseillé par défaut) ;
  `create_proposed_accounts` ; `correct_financial_statement` (« Corriger » par consigne) ;
  `add_cash_line` ; `add_manual_entry` ; `set_opening_balances` (soldes donnés, ou lus dans la
  Balance de l'an dernier dans Docs ; les autres comptes gardent leur solde, la différence va dans
  110) ; `set_season_documents` (étape 6 : Comme l'an dernier, Nouveau, Non) ;
  `produce_general_assembly` prend aussi un PowerPoint (.pptx) rangé dans Docs comme modèle
  (`docs_file_id`), lu avec les droits Docs de la personne.
- **Restent à la personne** : clôturer / rouvrir, « Repartir à zéro », la banque, l'import de
  relevés, les suppressions (bilan, AG, prévisionnel, écriture à la main, ligne de caisse), et
  « Produire » un document de l'étape 6 : c'est un téléchargement, rien n'est rangé dans Docs
  (`store_ag_document` range, lui, un document dans Docs › Financier › AG).

## 8. Pièces et comptabilité (28 octobre 2026)

Étude « documents comptables de l'AG » (fil du 28 octobre, maquette validée par Seb :
https://claude.ai/artifact/5nieoHKtypLrvyrgnsuPaM). Point de départ : les quatre documents que
la trésorière de Contretemps (comptable de métier) produit pour l'AG, édités le 9 novembre 2025
par son logiciel comptable pour 2024-25 : **Balance**, **Grand livre**, **Rapport financier**
(Word) et **Synthèse Dépenses-Recettes** (Excel). Ce sont les modèles de forme à reproduire.

**Dossiers de Docs › Privé › Saison › Financier (Seb, 30 octobre 2026)**, noms en majuscules sans
accent, créés vides par l'appli quand un trésorier ouvre le Financier (saison en cours et saisons
ouvertes ; une demande à la fois, sinon les demandes simultanées de l'écran créaient « ACHATS (2) »,
« ACHATS (3) », Seb 9/11) :

- **RELEVES BANCAIRES** › un dossier par compte en banque (le nom de sa puce dans Comptes) : le PDF de
  chaque relevé importé y est rangé, dans la saison de sa date de fin ; une saison passée absente est
  créée avec les dates validées dans la revue de l'import (§3.1 ; la saison qui contient la date de fin,
  un relevé du 31 août va dans la saison qui se termine) ; une saison terminée et fermée le reçoit aussi (Seb, 9/11 : on archive le
  document de la banque, les comptes de la saison ne changent pas). Le dossier est celui du compte
  validé dans la revue de l'import (§3.1).
  Réimporter un relevé déjà importé range son PDF sans recréer ses lignes : c'est ainsi qu'on range les
  relevés importés avant le 30 octobre (leur PDF n'avait pas été gardé).
- **ACHATS** › un dossier par mois de la pièce, « MM.AAAA » (« 08.2026 »), créé avec la première pièce
  du mois : les achats payés avec les comptes de l'association.
- **HONORAIRES** › un dossier par prof, « PRENOM NOM » › un dossier par note d'honoraires (une note
  regroupe des dépenses, une par facture, comme une note de frais).
- **Notes de frais** : inchangé (par personne, puis par note).
- **VENTES** › **COTISATIONS**, **COURS**, **PARTICIPATION GALA** (vides : pas encore de pièces de vente).

Les pièces rangées avant le 30 octobre restent dans les anciens dossiers « Achats » et « Honoraires ».

Objectif : les produire dans l'appli à partir des comptes en banque (§3) et des justificatifs, sans
ressaisie, et sans que l'assistant écrive un chiffre. Ce que l'association a : des dossiers papier
par nature de pièce, que la trésorière a fait créer dans Docs › Privé › Saison <saison> › Financier
le 28 octobre 2026 : **Achats**, **Honoraires**, **Notes de frais**, **Ventes**. Ce sont exactement
les journaux de son grand livre (AC, HO, NF, VE).

### 8.1 Deux niveaux, un réglage

Admin › École › Personnalisation › Fonctionnalités, ligne Financier : **Simple** ou **Complet**,
par organisation. Pas de troisième cas.

**Noms à l'écran (Seb, 20/11)** : **Trésorerie (recettes-dépenses)** pour Simple et **Engagement
(partie double)** pour Complet, les mots des pros. Dans le code et la base, `simple` / `complet`
restent ; dans cette spec, Simple = Trésorerie, Complet = Engagement. On ne revient pas d'Engagement
à Trésorerie.

- **Simple** (comptabilité de trésorerie ; une association loi 1901 sous les seuils n'a rien
  d'autre à tenir) : comptes en banque, caisse, pièces rattachées, plan comptable, Synthèse,
  Rapport financier. Le Sambo reste en Simple.
- **Complet** (partie double) : en plus, comptes de tiers (401 Fournisseurs, 411 Adhérents, un
  467x par prof, 471 Attente), écritures à deux lignes générées par l'appli, lettrage, soldes de
  départ, clôture, Grand livre et Balance au format de la comptable, relevé des honoraires par prof
  (DAS-2). Contretemps passe en Complet.

Passer de Simple à Complet est possible à tout moment : l'appli génère les écritures manquantes à
partir des pièces déjà rattachées. L'inverse n'existe pas.

### 8.2 Plan comptable

Comptes ⋯ › **Plan comptable** : la liste des comptes de l'organisation, numéro du plan comptable
associatif + libellé de l'organisation (« 613 Location Galli », « 6226 Honoraires des
professeurs »), groupés Dépenses / Recettes / Tiers et attente (Complet). Repris au départ de la
Balance 2024-25 de la comptable (pour une nouvelle organisation : liste par défaut courte,
`finances/chart.py`). Un compte peut être marqué « gala » (ou autre événement) pour le bloc
« Ressources / Coût » de la Synthèse. Ajout, renommage ; un compte utilisé ne se supprime pas.
**Nature libre** (Seb, 10 novembre 2026) : dans la fiche d'un compte, Nature › « Autre nature… », un
nom au choix (« Immobilisations »), puis « Pour le résultat, ce compte est » : une dépense, une recette,
ou hors résultat (Balance et Grand livre seulement, nature de base « attente »). Le calcul suit la nature
de base ; le nom (`fin_chart_accounts.nature_label`) groupe les comptes dans le Plan comptable et se
propose ensuite dans le menu Nature. Gardé par la copie mémorisée du plan.
Le menu Nature propose aussi les **rubriques du plan comptable des associations** (règlement ANC
2018-06 : « 21 Immobilisations corporelles », « 61 Services extérieurs », « 75 Cotisations, dons… »,
« 86-87 Contributions volontaires en nature » ; `finances/chart.py`, `OFFICIAL_NATURES`), chacune déjà
réglée d'après son numéro : 6 dépense, 7 recette, le reste hors résultat. Pour un nouveau compte hors
classes 6 et 7, la rubrique se propose d'après le numéro tapé (2183 → 21 Immobilisations corporelles).
**Classes** (Seb, 10/11) : le Plan comptable s'affiche par classe (premier chiffre du numéro : Classe 1
Capitaux… Classe 7 Produits, 8 Contributions volontaires ; `CLASSES` dans `chart.py`), puis par nature dans
la classe. Une nature appartient à la classe des comptes qui la portent : dans la fiche, le menu Nature
ne montre que les rubriques et natures de la classe du numéro, et « Créer une nature dans la classe N… »
en crée une (nom libre ; « pour le résultat » réglé d'après la classe, modifiable).

Les catégories par mots-clés de §3.2 (`categories.py`) restent pour l'écran Comptes ; chaque
compte du plan porte ses mots-clés de proposition (repris et enrichis par l'historique confirmé :
même fournisseur → même compte). Pas de « type » à l'écran : on dit « compte » et « nature ».

### 8.2 ter Proposer des comptes (Seb, 20 novembre 2026)

Maquette https://claude.ai/artifact/1i4V8WhNst2j8mQup5SvSH. En bas du Plan comptable, le bouton principal
**« Proposer des comptes »** (« Ajouter un compte » passe en second) ouvre **Comptes proposés** : des
sous-comptes qui rendraient la Balance plus claire. **Règles fixes, pas de modèle** (`Accounting._groups`) :
dans un compte de dépenses ou de recettes, sur les douze derniers mois, les transactions confirmées sur ce
seul compte dont le nom (libellé de banque sans dates, numéros ni mots de la banque : VIR, SEPA, CARTE…)
revient **au moins trois fois sans être tout le compte**, hors saisons clôturées, et qui n'est pas déjà le
mot-clé d'un compte. Numéro : celui du compte suivi du premier chiffre libre (613 → 6131). Chaque
proposition : case cochée, numéro « sous 613 Locations », nom modifiable (le nom lu dans la banque), « 9
transactions « MAIRIE LA CIOTAT », toutes de 120,00 € », et l'effet « ces 9 transactions passent de 613 à
6131 ; mot-clé : … ». **Rien n'est créé avant « Créer les comptes cochés (n) »** : le compte est créé avec la
nature du compte d'origine et son mot-clé, et ses transactions y passent. Retour au plan avec le bandeau
« n comptes créés · **Annuler** » pendant 10 secondes (les transactions reviennent, les comptes disparaissent)
et la marque « Nouveau ». `GET` / `POST /finances/chart/proposals`, `POST /finances/chart/proposals/undo`.
Pas de table nouvelle. Écart avec la maquette : le nom proposé est celui de la banque, pas un nom rédigé
(« Honoraires des professeurs ») ; on le change dans la case.

### 8.2 bis Proposer un compte quand aucun ne convient (Seb, 19-20 novembre 2026)

Demande de Seb : « lorsqu'il lit une facture, qu'il propose un compte du plan comptable s'il existe,
ou sinon qu'il propose d'en créer un ». Le premier cas existait (mémoire du même fournisseur, sinon
la lecture choisit parmi les comptes). **Codé le 20 novembre 2026** pour le second, dans **la même
lecture** (pas de requête de plus, même coût) : quand aucun compte de la liste ne convient, la
lecture renvoie aussi `compte_propose`, un compte du plan comptable des associations (numéro de 3 à
6 chiffres, classe 6 pour une dépense, 7 pour une vente, et un libellé court). Il est gardé sur la
ligne (`nf_depenses.suggested_account`, « 6068 Fournitures de danse ») tant qu'aucun compte n'est
choisi. La fiche de la pièce le montre sous le compte : « Aucun compte ne convient. Proposé : 6068
Fournitures de danse » et **« Créer ce compte »**, qui l'ajoute au plan (ou le réactive s'il y est,
inactif), le pose sur la ligne et range la pièce en conséquence. Rien n'est créé sans ce toucher ;
choisir un autre compte suffit à ignorer la proposition. Une proposition de la mauvaise classe (un
compte de charges pour une vente) est écartée. Port `Ports.creer_compte` (adapter Contretemps : table
`fin_chart_accounts`). Route `POST /notes-frais/depenses/{id}/creer-compte`, trésorier.

### 8.2 quater Plan de départ : général ou associatif (Seb, 11 décembre 2026)

Maquette https://claude.ai/artifact/A1Jg57h2kCCeJUfQVt8pJ8. Demande de Seb : « pour une association,
pouvoir choisir de partir du plan comptable général ou du plan comptable associatif » ; « on part d'un plan
général resserré » ; « le plan général doit se choisir au début de la création de l'école ».

- **Deux plans de départ** (`finances/chart.py`) : **associatif** (`DEFAULT_CHART`, 25 comptes, celui d'avant)
  et **général** (`GENERAL_CHART`, 26 comptes : les mêmes numéros avec les libellés du plan général, plus 615,
  661 et 708, sans 754 ni 756). Le plan général n'a pas de compte Cotisations ni Dons (son 756 veut dire gains
  de change) : **les cotisations vont en 706, les dons en 758** (validé par Seb), avec leurs mots-clés.
- **Quand** : la première fois qu'un trésorier ouvre le Financier d'une nouvelle organisation (Comptes, ou le
  Plan comptable d'où qu'il s'ouvre), l'écran **« Plan comptable de départ »** passe devant : deux touches
  « Plan comptable général » / « Plan comptable associatif », les comptes par classe, les lignes qui changent
  d'un plan à l'autre en couleur, la case « Seulement ce qui change entre les deux », et le bouton principal
  **« Utiliser ce plan »**. Le choix se fait une fois (`fin_settings.chart_base`, vide = pas encore choisi).
  Le choix est dans le Financier et pas sur l'écran « Créer l'école » : le core ne connaît pas les modules
  (`core.md` §9 bis), et une école peut ne pas avoir le Financier.
- **Organisations d'avant** : la migration les marque « associatif » (ce qu'elles ont), elles ne voient pas
  la question. Rien ne change pour Contretemps ni Le Beausset.
- **Passer une organisation qui a déjà classé au plan général** (ASC La Ciotat) : commande
  `python -m app.plan_comptable_general --ecole N` (`--essai` : affiche sans écrire), qui appelle la même
  fonction que l'écran (`Accounting.apply_base`). Les comptes du plan général qui manquent sont ajoutés ; un
  compte de départ jamais renommé prend son libellé du plan général, un libellé de l'organisation reste ;
  les comptes 756… et 754… passent sur 706… et 758… (7561 → 7061) avec leurs mots-clés et leurs lignes
  (banque, caisse, écritures à la main et de fin d'année) **des saisons ouvertes** ; une saison clôturée ne
  bouge pas, et le compte qui y sert encore reste, inactif. Les autres comptes ne bougent pas.
  **`--toutes-saisons`** (Seb, 11 décembre, pour ASC : « mettre toutes les saisons dans ce moule », le
  logiciel est nouveau et les Balances d'ASC viennent déjà du plan général) : les lignes des saisons
  clôturées passent aussi ; leur Balance et leur Grand-livre recalculés montrent 706 et 758 au lieu de
  756 et 754, les totaux et le résultat ne changent pas. Les fichiers déjà déposés ne sont pas refaits.
  Seb, 11 décembre : seules les lignes **déjà classées** changent de compte ; une transaction « À
  catégoriser » n'est pas touchée et aucune catégorisation automatique n'est lancée (« on va y aller
  doucement et manuellement »). Lancement : action GitHub **« Maintenance du VPS »**, tâches « Passer une
  école au plan comptable général (essai à blanc) » puis « Passer une école au plan comptable général »,
  avec le numéro de l'école (donné par « Lister les écoles… ») ; toujours toutes les saisons.
- **Fin d'année** (§8.14) : au plan général, les cotisations encaissées en fin de saison se cherchent en 706
  (756 au plan associatif).
- `PUT /finances/chart/base` ; `GET /finances/chart` rend `base`, `baseToChoose` et, tant que le choix
  n'est pas fait, `startingCharts`.
- Écarts avec la maquette : pas de recherche dans le plan complet (il faudrait la liste officielle des
  comptes) : « Ajouter un compte » accepte déjà n'importe quel numéro. Les comptes que l'appli tient
  elle-même (banques 512, caisse 530, report 110, virements internes 580, paie, écritures de fin d'année)
  ne sont pas dans la liste de départ : ils existent déjà ou se créent quand ils servent. Le menu Nature
  garde les rubriques du plan associatif.

### 8.3 Pièces (sous-onglet)

Financier › **Pièces** : le classeur des justificatifs. Puces **Achats** · **Honoraires** ·
**Notes de frais** · **Ventes** : les quatre dossiers de l'association dans Docs (ci-dessus), ni
plus ni moins, qui donnent le journal (AC, HO, NF, VE) ; plus **Virements**. La puce À rattacher
a quitté Pièces le 31 octobre (Seb : une pièce n'est pas une ligne de banque) : les lignes sans
compte se traitent dans Comptes (« À catégoriser »), avec le badge sur le sous-onglet Comptes, saison
en cours. Sur téléphone, les cinq puces tiennent en deux lignes de trois, sans défiler. **Badges (Seb, 29/10)** : une pastille ronde
compte ce qui attend une action de la personne qui regarde, rien quand c'est zéro ; Achats,
Honoraires et Notes de frais = À valider ; Virements = À payer, Préparés pour elle, Envoyés vus sur
le compte ; le sous-onglet Pièces montre la somme. Pas comptés : Refusé et Brouillon (au membre),
Envoyé pas encore vu (la banque), Payé. Bouton principal
**+** (voir §8.3 bis « Établir une dépense ») : Photo du ticket, Choisir un fichier, ou « Choisir
dans Docs » (PDF reçu par mail). Chaque photo est un fichier du dossier
Docs › Privé › Saison <saison> › Financier › <dossier>, nommé par l'appli
(« 2025-02-09 Facture Amazon 39,90.jpg », voir notes-de-frais.md §7 bis « Nom des fichiers ») une fois lue. **La saison est celle de la date de la pièce**
(date de la facture, pas du paiement : une charge appartient à l'exercice de sa facture, Seb
29/10), **tant que cette saison n'est pas clôturée au Financier** (§8.7) : les trésoriers
travaillent sur l'ancienne saison pendant la nouvelle, sans rien rouvrir dans Admin › Saisons
(Seb, 1er/11 ; l'appli range dans le Financier d'une saison terminée même si son dossier Docs est en
lecture seule pour les gens). Saison clôturée : la pièce va dans la saison en cours et sa fiche le
dit (« Saison de la pièce clôturée au Financier : rangée dans la saison en cours ») ; rouvrir la
clôture si on y tient. Date, personne ou fournisseur corrigé : le fichier suit (dossier et nom) ; une photo pas encore lue attend dans Ventes
ou Achats selon le sens, et change de dossier si la lecture dit autrement.

Trois origines de pièces :
- **photographiées** (factures, tickets, notes d'honoraires, bordereaux de chèques) ;
- **produites par l'appli** : note de frais validée (`notes-de-frais.md`, journal NF, déjà
  rattachée à son virement de remboursement), virement HelloAsso (`helloasso.md`, ventilé
  Cotisations / Cours par les inscriptions de la saison) ; plus tard, notes d'honoraires calculées
  par la présence des profs (module à part) ;
- **caisse** (§8.5).

Cas de la **remise de chèques** (dossier Ventes ; vu chez la trésorière de Contretemps le
28 octobre) : le ticket de dépôt de la banque (« 25 chèques, 3 795,00 € ») et la page du cahier
qui liste chaque chèque (nom de la famille, banque, numéro, montant) forment une seule pièce,
photographiée en deux fois et lue ensemble. Elle se rattache à la ligne « REM CHQ » du relevé,
avec une **sous-ligne par chèque** : nom rapproché d'une fiche de l'appli (famille, par le
payeur ; proposition à confirmer), montant, compte Cotisations ou Cours déduit de l'inscription
de l'élève (ou choisi). La somme des sous-lignes doit faire le montant de la banque. Le paiement
apparaît sur la fiche de l'élève ; le trésorier voit qui n'a pas payé.

**Lecture et proposition** (modèle de langage, jamais nommé « IA » à l'écran, coût noté dans
Ressources « Financier : lecture des pièces ») : la pièce est lue (fournisseur, date, montant,
numéro, objet), rangée dans un dossier, et l'appli propose **la ligne de banque** (même montant,
date proche, nom) et **le compte** du plan. Le trésorier **Confirme**, choisit **Autre ligne**,
ou dit **Pas encore payée** / **Payée en espèces**. Rien n'est rattaché sans confirmation, **sauf**
quand la ligne est sûre (même montant et même nom, Seb 31 octobre : « la banque décide »,
`notes-de-frais.md` §7 quinquies) : rattachée toute seule, la pièce attend « Valider : Payée » d'un
trésorier, détachable tant que la saison n'est pas clôturée ; la ligne garde « proposé par l'assistant, confirmé par X le … ». Le montant lu sert à chercher la
ligne, jamais à écrire un chiffre dans les comptes : le montant comptable est celui de la banque
(ou de la caisse). Une différence pièce / banque est signalée, pas corrigée.

Une pièce « pas encore payée » reste dans son dossier et compte dans « Fournisseurs à payer » de
la Synthèse (Simple) ou dans 401 (Complet).

**Repères pièce / transaction (Seb, 17 décembre 2026 ; maquette « Pièce ou transaction »).** Une
pièce = icône document jaune ; une transaction bancaire = icône banque bleue (liseré bleu dans
Rapprocher). Chaque pièce a un trombone qui ouvre son fichier, sans afficher son nom. Listes de
pièces : case discrète « Transactions liées », cochée par défaut, retenue sur l'appareil, qui montre
sous chaque pièce sa transaction en bleu (rattachée ou proposée). Rapprocher : la pièce, puis la
transaction proposée dessous. Comptes › Transactions : la pièce de la transaction dessous, en jaune,
avec son trombone.

### 8.3 bis Virements (puce de Pièces, 29 octobre 2026)

Étude et maquette retenues par Seb le 29 octobre 2026 (fil « Module : Virements depuis l'appli »,
https://claude.ai/artifact/B9Udrp2K2KGb92vgQ69yHh). Besoin : savoir ce qui attend d'être payé et
où en est chaque paiement ; aider à faire le virement ; le faire faire par quelqu'un d'autre (chez
Contretemps, la trésorière prépare et la trésorière adjointe, qui a l'appli CIC, paie).

**L'appli ne paie pas.** Lancer un virement par API demande une licence d'établissement de
paiement (Enable Banking la réserve aux sociétés agréées) ou un contrat avec un prestataire agréé
(Bridge : sur devis, CIC à confirmer). Écarté pour l'instant ; la banque fait de toute façon
valider chaque virement dans son appli. L'assistant ne remplit pas l'appli de la banque (Android
et la banque l'interdisent ; l'assistant n'écrit jamais un chiffre).

Financier › Pièces › puce **Virements** (première puce, avant À rattacher ; badge = ce qui
reste à faire, voir ci-dessus). Quatre états, une partie chacun, qui se déroule et se replie (À payer ouvert,
les autres repliés avec leur nombre ; une partie vide n'apparaît pas) :

1. **À payer** : pièce de dépense reçue, rien de préparé ;
2. **Préparés, en attente d'envoi** : préparé, la personne qui paie ne l'a pas encore fait ;
3. **Envoyés** : « J'ai fait le virement » touché, pas encore vu sur le compte ;
4. **Payés** : l'opération est vue sur le compte, la pièce y est rattachée (= « rattachée »).

**Machine à états** (schéma de Seb, 29 octobre : `/mnt/project-files/appbase/captures/virements-schema-seb.jpg`),
la même pour les trois natures de dépense :

```
Note de frais ──┐                              Achat (établi par le trésorier)
Honoraires ─────┴─▶ À valider                              │
   (établis par l'auteur,  │                            À valider
    ou le trésorier        ▼                               │
    pour lui)       Validation trésorier       Déjà payé ? (vérifié sur les comptes)
                     │ non         │ ok            │ non              │ oui
                     ▼             ▼               ▼                  │
              Refusé (motif)    À payer ◀──────────┘                  │
                                   ▼                                  │
                           Virement préparé ──▶ (demande au trésorier qui a la carte)
                                   ▼                                  │
                                Envoyé                                │
                                   ▼                                  ▼
                                 Payé ◀───────────────────────────────┘
```

Marche arrière (Seb, 31 octobre) : un trésorier ramène une pièce une étape en arrière ou l'annule
(`notes-de-frais.md` §7 quinquies) ; jamais une pièce Payé rattachée à la ligne du compte sans la
détacher d'abord. Toute dépense commence **À valider**, dès qu'elle est établie. Les notes de frais suivent cette
machine (plus de statuts à part, `notes-de-frais.md` §5) et le sous-onglet Notes de frais de
Financier disparaît : les notes sont dans la puce Notes de frais de Pièces (`notes-de-frais.md` §7),
le côté membre ne change pas.

**Une seule structure « dépense »** (décision de Seb, 29 octobre) : note de frais, note d'honoraires
et achat sont la même chose, avec une **nature** (frais / honoraires / achat), portée par le module
Notes de frais déjà codé (`nf_notes` + `nf_depenses`, qui gardent leur nom ; on ajoute la nature et,
pour un achat, le fournisseur à la place de la personne). **Deux niveaux pour les trois natures**
(Seb, 29 octobre) : la **dépense** = un ticket ou une facture (photo, montant, compte) ; la **note** =
ce qu'on paie en une fois, qui porte l'état et le RIB, et qui passe par Virements. Notes de frais :
inchangé. Honoraires : la note d'un prof a le plus souvent une ligne (le mois), parfois deux. Achats :
une photo crée une note avec une seule dépense ; plusieurs factures réglées d'un seul virement se
regroupent avec **« Ajouter une dépense à cette note »** depuis la note.

**Saisir le moins possible** (Seb, 29 octobre) : la photo fait le travail. La lecture remplit tout ce
qu'elle peut (personne ou fournisseur, date, montant, période, compte, description) et l'écran ne
demande que de **valider ou corriger**, jamais de ressaisir ; une dépense lue sans doute s'enregistre
d'un seul toucher. Les puces Notes de frais,
Honoraires et Achats de Pièces sont trois filtres sur cette nature ; Ventes reste à part (recettes).
Partagé tel quel : la fiche (qui, titre, photos agrandissables, total, RIB), l'envoi, Valider et
Refuser avec motif, « Saisir pour quelqu'un », les badges d'état, le rangement dans Docs, l'export
Excel, et la **recherche du paiement sur les comptes** à l'établissement, pour les trois natures (une
note de frais ou des honoraires déjà virés passent directement Payé, comme un achat). Ce qui diffère :
honoraires = l'auteur est un prof, une seule ligne (période, montant), journal HO ; achat = établi par
le trésorier, « qui » est un fournisseur, RIB demandé seulement quand il y a à payer, journal AC.

**Établir une dépense : le « + »** (Seb, 29 octobre). Un seul bouton principal sur Pièces, **+**,
qui reprend l'écran « Nouvelle dépense » de `notes-de-frais.md` §4.2, tel qu'il est codé
(`DepenseModal.jsx`) : deux boutons, **Photo du ticket** (appareil photo) et **Choisir un fichier**
(image ou PDF), plus « Choisir dans Docs » ; lecture par l'appli qui pré-remplit avec la mention
« Rempli d'après le ticket, à vérifier », on corrige, **Enregistrer**. La nature est celle
de la puce où l'on est (Notes de frais, Honoraires, Achats) ; depuis Virements, À rattacher ou
Ventes, le « + » demande d'abord la nature. Les champs changent avec la nature, le reste est commun :
- **Note de frais** : d'abord « Pour qui ? » (§7 ter de `notes-de-frais.md`), puis date, montant,
  catégorie, description ; plusieurs dépenses forment une note (titre) ;
- **Honoraires** : « Pour qui ? » (un prof), période (mois), montant ; une ligne = une note, pas de
  catégorie (compte 6226) ;
- **Achat** : fournisseur (lu sur la facture), date, montant, compte du plan proposé, description ;
  pas de « Pour qui ».
Une dépense établie par le trésorier est validée en même temps. Le bouton « Photographier des
pièces » de §8.3 et des écrans d'exemple n'existe plus : c'est le « + », avec « Photo du ticket »
dedans.

**Depuis le 31 octobre** (`notes-de-frais.md` §7 quinquies) : le « + » ne demande plus la nature,
on photographie d'abord (rafale ou paquet de fichiers), l'appli lit et **propose** la nature (prof →
Honoraires, autre personne → Note de frais, personne → Achat) et la ligne du compte qui la paie ;
puis revue pièce par pièce. Ce qui suit décrit l'étape d'avant.

**Rafale** (Seb, 29 octobre) : pour une note de frais, une photo = une dépense, avec le formulaire
tout de suite (comme aujourd'hui). Pour **Achats** et **Honoraires**, le trésorier a souvent une pile
de papiers : « Photo du ticket » enchaîne les photos sans formulaire entre deux, **une photo = une
dépense**, chacune créée aussitôt (À valider, « Lecture en cours… ») et lue en arrière-plan ; après
chaque photo, **Pièce suivante** (par défaut) ou **Encore une page de celle-ci** (facture de deux
pages, ticket de dépôt + page du cahier). On revient ensuite à la liste de la puce, où chaque ligne
porte ce qui a été lu (fournisseur ou prof, date, montant, compte proposé) : on touche une ligne pour
vérifier ou compléter, le reste est déjà rangé dans Docs. Pour les honoraires, la lecture reconnaît le
nom du prof et le rapproche d'une fiche ; en cas de doute la ligne demande « Pour qui ? ». Même chose
avec « Choisir un fichier » et « Choisir dans Docs » quand on sélectionne plusieurs fichiers, et, sur
ordinateur, en **glissant des fichiers** depuis le bureau sur la liste de la puce (Achats, Honoraires
ou Notes de frais) : chaque fichier déposé = une dépense de cette nature, comme un import. Pas sur
téléphone. **Zone de dépôt visible** (Seb, 16 décembre, maquette https://claude.ai/artifact/CUk9m2uTsJVpX3dXC9hsTR,
étape 1) : sur ordinateur, un cadre en pointillés « Déposez vos pièces ici » en haut de la liste
(jaunit au survol, lien « ou choisir des fichiers ») montre que l'écran reçoit les fichiers. Étapes
suivantes, même maquette : 2. la pièce À valider propose compte, transaction bancaire, nom et dossier
(selon « Rangement des pièces ») ; le fichier n'est renommé et rangé qu'à la validation : copié s'il
vient de l'extérieur (ordinateur, mail, HelloAsso), déplacé s'il vient d'un dossier d'un drive du club
(A TRAITER, source d'une importation automatique) ; 3. « + › Choisir sur un drive » (cocher des
fichiers d'un drive ou de Docs, un fichier déjà traité est grisé). **Étape 2 faite** : rien n'est
rangé tant que la pièce est À valider (notes de frais des membres comprises) ; la revue montre d'abord,
en jaune, Compte et Transaction bancaire, puis Nature, Qui, Nom (`nom_propose`) et Dossier ; la fiche
dit « À la validation : « nom », rangée dans … ». Importation automatique : `import-auto-pieces.md` §4. **Étape 3 faite** :
« + » › « Choisir sur un drive » (si l'Importation automatique de pièces est allumée) : Docs ou un drive
du club, on descend dans les dossiers, on coche des PDF ou photos (« Déjà une pièce » grisé), « Créer N
pièces » ouvre la revue. Le fichier reste dans son dossier jusqu'à la validation, puis il en sort (déplacé),
comme A TRAITER (`import-auto-pieces.md` §4).

**Rangement dans Docs** (Seb, 29 octobre, revient sur `notes-de-frais.md` §7 bis et « Rangement sur le
disque » du 16-17 octobre) : **un seul endroit**, Docs, dans les dossiers de la trésorière ; la
photo y est rangée à l'établissement et **n'en bouge plus**. **L'état ne se voit que dans l'appli**,
sur la ligne de la dépense : dans Docs le fichier n'a pas de badge et ne change pas. **L'appli ne
range dans Docs que les fichiers qu'on lui donne** (Seb, 10 novembre) : plus de PDF récapitulatif
rangé au paiement ; il se fait seulement sur demande (« Télécharger »). Plus d'enveloppes à part sur le disque du serveur (`NOTES_FRAIS_DIR`)
: Docs range déjà ses fichiers sur le disque. Chemins :
- Notes de frais : `Notes de frais › <n° personne> <Nom> › <date> <titre> (<n°>)`, comme aujourd'hui ;
- Honoraires : par personne aussi, `Honoraires › <n° personne> <Nom> › <date> <titre> (<n°>)` ;
- Achats : pas par personne, `Achats › <date> <fournisseur> <montant>` (le fichier lui-même, comme
  « 2025-02-09 Facture Amazon 39,90.jpg » de §8.3 ; un dossier seulement quand l'achat a plusieurs pièces).

- **Note de frais** et **note d'honoraires** sont établies (saisies, photographiées ou importées
  d'un fichier) par leur auteur (le membre, le prof), ou par le trésorier pour lui ; la validation du trésorier les fait passer d'À valider à À payer,
  ou à **Refusé** avec un motif (comme `notes-de-frais.md` §5). Quand c'est le trésorier qui
  établit pour la personne, la validation est faite en même temps : la pièce passe directement
  À payer.
  Le RIB vient de `nf_ribs` s'il est déjà donné. Plus tard, les honoraires seront calculés par la
  présence des profs.
- **Achat** : établi (saisi, photographié ou importé) par le trésorier, À valider le temps que
  l'appli cherche le paiement sur les comptes.
  Trouvé (carte du club, prélèvement, virement fait avant la facture, comme le camping) : la pièce
  se rattache à l'opération et est **Payé** sans passer par Virements. Pas trouvé : **À payer**
  (c'est ce que dit le bouton « Pas encore payée » de §8.3). Un achat réglé avec la carte
  personnelle du trésorier n'est pas un achat mais une note de frais.
- On peut aussi **préparer un virement sans pièce** (demande ou devis) ; la facture s'y rattache
  quand elle arrive (« Ajouter la facture »).

Dans Achats, Honoraires, Notes de frais, chaque dépense montre son état (badge À valider / Refusé / À payer / Préparé /
Envoyé / Payé) ; payée par carte ou déjà vue sur le compte : directement Payé.

**Aide au virement** : toucher une ligne ouvre « Virement à faire » : bénéficiaire, IBAN, montant,
libellé (« Contretemps honoraires oct 2026 »), chacun avec **Copier**, dans l'ordre de l'écran de
la banque ; le compte à utiliser (403 pour les honoraires) et la pièce. Bouton principal
**J'ai fait le virement** (→ Envoyés) ; **Faire payer par <nom>** (→ Préparés). Pas de RIB :
**Photographier** le RIB (ou le choisir dans Docs), IBAN, BIC et titulaire lus et vérifiés à
l'écran. Guide « Faire un virement dans l'appli CIC » (4 étapes) montré au premier virement, puis
derrière « Comment faire » ; écrit pour le CIC seulement au départ. À tester sur le téléphone de
Seb : « Tout copier » via l'historique du presse-papier du clavier.

**Faire payer par quelqu'un** : réglage **Qui paie** sur la ligne Financier d'Admin › École ›
Personnalisation › Fonctionnalités (une ou plusieurs personnes ; par défaut les trésoriers).
« Faire payer par Anne » lui envoie une notification « Virement à faire : Lucie Martin, 480,00 € »
qui ouvre l'aide au virement, avec « Préparé par Claire Petit le … · RIB enregistré par … le … ».
Si celle qui prépare paie elle-même, pas de notification. Quand le virement est vu sur le compte,
celle qui l'a préparé est prévenue (« Payé »).

**Vu sur le compte** : à chaque lecture de la banque (§3.5) ou import de relevé, une opération de
débit du même montant, au nom du bénéficiaire, après la date d'envoi, est proposée ; rattachée sur
confirmation, comme toute pièce (§8.3). Sans connexion bancaire, Envoyés attend le relevé.

**Sécurité** : le risque est le RIB changé. Enregistrer ou changer un RIB, et préparer un
virement, demandent la clé d'accès (empreinte) de la personne quand l'étude double
authentification sera codée (en attendant : trésoriers et Super User seulement) ; qui et quand
sont gardés et montrés à celle qui paie. Seuls nom, IBAN, BIC sont gardés ; aucun mot de passe
de banque.

### 8.3 ter Catégories des pièces = plan comptable (Seb, 30 octobre 2026)

Les catégories des dépenses (notes de frais, honoraires, achats) sont les **comptes de charges
actifs du plan comptable** (classe 6, chez Contretemps de 6063 Autres fournitures à 658 Charges
diverses de gestion), dans l'ordre des numéros (`nf_categories.code` = numéro du compte, port
`Ports.plan` du module Notes de frais). Ajouter, renommer ou retirer un compte de charges change la
liste ; les anciennes catégories libres sont désactivées et restent sur les anciennes dépenses. Dans
Pièces, la fiche d'un achat ou d'honoraires a un champ Catégorie et un **crayon** qui ouvre le plan
comptable. Une pièce dont toutes les dépenses ont la même catégorie fait **proposer ce compte** sur
la ligne de banque qui la paie (« la pièce « Castorama » est classée dans ce compte »), avant
l'historique et les mots-clés. Ventes : leurs comptes sont les comptes de produits (classe 7,
756 Cotisations à 768 Intérêts du livret), et un compte de tiers si besoin (4671), voir §8.12.

### 8.4 Comptes : compte et pièce sur chaque ligne

Comptes se filtre par catégorie, par **mois** (menu « Tous les mois » : chaque mois depuis la
première opération, le plus récent en tête ; Seb, 10 novembre 2026) et par recherche ; les
filtres se cumulent et le graphique montre alors le cumul des opérations retenues.
Dans Comptes › Tableau, chaque opération porte son **compte** et l'un de **trois états** (Seb, 20 novembre
2026, comme les logiciels du métier) : **À catégoriser** (pas de compte confirmé ; la proposition « 606 Achats ? »
reste affichée), **Justificatif manquant** (un compte, ni pièce rattachée ni « Justifier sans facture »),
**Justifiée** (un compte et des pièces rattachées qui font **tout** le montant, ou justifiée sans facture dans
Rapprocher ; une transaction de 300 € avec 200 € de pièces reste « Justificatif manquant · reste 100,00 € ») ; puces
**À catégoriser** et **Justificatif manquant** avec compteur.
**La catégorisation peut être automatique (Seb, 20/11, comme les logiciels du métier)** : à l'arrivée des
transactions (import de relevés ou synchronisation de la banque), une transaction sans compte, sans pièce
rattachée, hors remise de chèques et hors saison clôturée reçoit le compte proposé **seulement si la proposition
est sûre** : une **habitude** (le même libellé déjà mis par le trésorier au moins **2 fois** dans ce compte et
jamais dans un autre, toutes saisons de l'appli confondues ; ce que l'appli a posé elle-même ne compte pas) ou
un **mot-clé** du compte (règles explicites du trésorier, dans Plan comptable). Le compte posé porte la marque
**auto** (colonne `fin_operation_accounts.auto`), se modifie comme un autre, et se valide en lot dans Bilan ›
Préparer, étape 3 (« Posé automatiquement », compté parmi les transactions à valider) ; une fois validé ou
modifié, la marque disparaît. Une pièce rattachée ensuite remplace un compte auto (la pièce impose son
compte) ; un compte confirmé n'est jamais touché. Une proposition incertaine reste « 627 ? », à confirmer.
**Après une catégorisation dans Comptes (Seb, 4 décembre 2026)** : Seb a catégorisé un virement de salaire et
s'attendait à voir les autres suivre. Deux changements. (1) Quand le trésorier pose un seul compte sur une
transaction, un bandeau propose **« Mettre aussi les N autres « Libellé » dans <compte> ? » Oui / Non** : les
autres transactions au même libellé (sans les mots à chiffres : dates, références) et dans le même sens,
encore sans compte, sans pièce, hors remise de chèques, virement interne et saison clôturée. « Oui » les
confirme au nom du trésorier (pas de marque auto), puis **« Annuler »** pendant 10 s retire ces comptes.
(2) La catégorisation automatique **repasse aussi sur les transactions déjà là** après chaque compte posé à la
main (fiche, « Oui » du bandeau, « Valider le compte » de Préparer), avec la même règle de sûreté : dès la
deuxième fois, les autres suivent seules, et le bandeau dit « N autres transactions catégorisées
automatiquement, d'après vos habitudes ». Retirer un compte ne déclenche rien. Routes : `PUT
/finances/operations/{id}/accounts` rend en plus `similar` ({operationIds, name}) et `autoDone` ;
`POST /finances/operations/confirm-accounts`, `POST /finances/operations/unconfirm-accounts`.
**D'où viennent les montants de la Balance (Seb, 20/11)** : la Balance, le Grand livre et le Compte de
résultat partent des **transactions bancaires** (et de la caisse), jamais des pièces : chaque transaction
fait 512 d'un côté et, de l'autre, **le compte de la ou des pièces rattachées** (écrit sur la transaction au
rattachement quand les pièces font le montant), sinon **le compte donné à la transaction** dans Comptes, sinon
« Dépenses à classer » 65900 / « Recettes à classer » 75900. Une pièce sans transaction n'entre qu'au niveau
Complet (facture due, 401 / 467). Dans Pièces, une pièce vérifiée (ni À valider ni
Refusé) dont une ligne n'a pas de compte porte en plus le badge orange **À catégoriser** ; l'état payé se
dit **Payée** (« Valider : Payée », « À valider → Payée »). Un appui
ouvre la **fiche de l'opération** : compte (proposé, à confirmer), pièce (changer, détacher,
photographier, choisir dans Docs), et, en Complet, les **écritures** générées (achat du jour de la
facture : 6xx contre 401 ; paiement : 401 contre 512x ; lettre de rapprochement ; virement entre
deux comptes : 512a contre **580 Virements internes**, puis 580 contre 512b, forme des logiciels
de comptabilité, Seb 10 novembre 2026 ; en Simple, 512a contre 512b). Une ligne
HelloAsso ou une remise de chèques se ventile sur plusieurs comptes (montants qui doivent faire
le total ; vérifié par l'appli).

### 8.5 Caisse

Une puce **Caisse** à côté des comptes en banque : le seul compte saisi à la main (une dizaine
de lignes par an : fond de caisse, entrées du gala en espèces, défraiements). Une ligne = date,
libellé, montant, compte, pièce. Un retrait d'espèces au distributeur = virement interne banque →
caisse. Dérogation au §3.1 (« pas de saisie manuelle ») limitée à ce compte.

### 8.6 Documents de l'AG (dans Bilan)

Le Bilan (§4) additionne désormais **par compte du plan** (plus par mots-clés), virements
internes exclus ; l'analyse en cinq lignes reste. Sous le bilan produit, le bloc **Documents de
l'AG** :

| Document | Forme | Niveau |
|---|---|---|
| Synthèse Dépenses-Recettes (à l'écran : **Compte de résultat**, Seb 20/11 ; le fichier garde son nom) | Excel + à l'écran : charges et produits par compte groupés par classe (60, 61, 62…), total, résultat ; trésorerie par compte et caisse ; fournisseurs à payer ; un bloc par événement marqué (« Ressources du gala / Coût du gala / Bénéfice ») | Simple |
| Rapport financier | Word + PDF, forme du modèle (A Recettes, B Dépenses, points à revoir, conclusion). Texte rédigé par le modèle d'après le bilan et les consignes ; **chaque montant et chaque pourcentage est placé par l'appli** (gabarit `{{…}}`) et vérifié comme dans l'AG (§5.1) | Simple |
| Grand livre | PDF, format comptable standard (celui du logiciel de la trésorière, 10 novembre 2026) : bandeau nom de l'association + « Édition du », titre et période, « Comptes … à … », « Devise : EUR » ; un bloc par compte (numéro, libellé) avec Type (cadenas = validée par la clôture), date, journal, pièce (numéro de pièce), libellé, lettre, débit, crédit, solde ; « Total pour le compte n » ; « Total du Grand-Livre » | Complet |
| Balance | PDF, même en-tête ; colonnes N° Compte, Intitulé, Total Période (débit, crédit), Solde Période (débit, crédit) ; « Total des comptes de Bilan » (classes 1 à 5), « Total des comptes de Résultat » (6 et 7), « Total de la Balance » | Complet |
| Bilan actif-passif | PDF, au dernier jour de la saison, forme simplifiée des petites associations (PCA 2018) : **actif** = soldes débiteurs des comptes de bilan (créances 4xx, trésorerie 5xx), **passif** = fonds associatifs (comptes 1, report à nouveau, **résultat de la saison** porté ici) et dettes (soldes créditeurs 4xx) ; totaux égaux, sinon l'écart est écrit (ligne sans compte, soldes de départ incomplets). Codé le 10 novembre 2026 | Complet |
| Honoraires versés aux professeurs (DAS-2) | Excel : total par prof et par mois, pour la DAS-2 ; à l'étape 6 seulement par « Ajouter un document » | Complet |
| FEC (à l'étape 6 seulement par « Ajouter un document ») | Fichier des écritures comptables (art. A47 A-1 du LPF) : texte, 18 colonnes séparées par une tabulation, dates AAAAMMJJ, montants à virgule, ISO-8859-15. Les écritures du Grand livre (§8.7), regroupées en écritures numérotées par date (même journal, même jour, même opération ; les à-nouveaux en une seule). Pièce vide : le numéro d'écriture. Comptes de tiers dans CompteNum (pas de CompAux pour l'instant) | Simple |

**Corriger le Rapport financier par une consigne** (Seb, 20/11 ; maquette
https://claude.ai/artifact/SSZArsbq9CQtTU1cE2vzkz) : Bilan › Préparer › étape 6 › Rapport financier › **Voir** ouvre
le texte du rapport dans l'appli (« ← Étapes du bilan » revient), Word et PDF dessous, puis la case **« Ce qu'il faut
changer »** et le bouton **Corriger**. Le modèle reçoit le rapport tel qu'il l'a rédigé (avec ses repères `{{clé}}`)
et la consigne ; il n'applique que la consigne, le reste est recopié ; les montants restent des repères placés par
l'appli. Il peut **lire l'appli** par les lectures de l'assistant, limitées ici aux comptes d'ensemble (résumé de
l'école : élèves, professeurs, cours ; liste des cours ; saisons ; d'une autre saison au besoin), jamais une fiche ni un
contact, même pour un trésorier qui n'est pas administrateur (`finances_contretemps.adapter.lectures_du_rapport`, port
`WrittenReports.readings`). Une partie nouvelle (un comparatif) va dans `complements` (titre, paragraphes, tableau),
placée avant la conclusion, dans le Word et le PDF aussi. Une donnée introuvable : rien n'est changé et l'écran le dit.
Le passage changé est surligné ; **« Annuler la dernière correction »** rend le rapport d'avant. Pas de liste des
consignes passées (Seb). Chaque correction est une ligne de `fin_written_reports` (le brouillon à repères et la
consigne sont dans son JSON, pas de migration) ; `POST` / `DELETE /finances/reports/{id}/rapport/correction`. Ce n'est
pas l'assistant du haut : la case sait déjà de quel rapport et de quelle saison on parle.

**Balance | Grand-livre | Compte de résultat** (Seb, 20/11 ; maquette
https://claude.ai/artifact/RfYkidna3tjwFtmnsJ4E4Q) : Comptes réunit ce qui sert à tout moment de l'année.
Trois puces à côté de Graphique et Tableau ouvrent le même écran (puces en haut, même Saison / Du / Au).
**Grand-livre** : un compte, ses écritures et le solde au fil des lignes. **Compte de résultat** (le vrai
nom de la Synthèse Dépenses-Recettes) : classes 6 puis 7, par classe et par compte, Excédent ou Déficit,
**comparé à la saison d'avant comme le font les logiciels du métier (N et N-1)** ; saison en cours : jusqu'au
dernier jour connu des banques, comparée aux **mêmes dates un an plus tôt**, et l'écran l'écrit en clair ;
saison finie : entière contre entière (`AgDocuments.income_statement`, `GET /finances/income-statement`).
La Balance et le Grand-livre ne se comparent pas (Seb, 20/11). **Sans soldes de départ** (niveau Complet, ni
repris ni reportés par une clôture, `AgDocuments.opening_missing`), la Balance et le Grand-livre ne sont pas
exacts : une ligne orange le dit en haut de ces deux écrans (pas du Compte de résultat, qui ne dépend que des
charges et produits), avec un lien vers Bilan › Préparer, étape 2, sur la saison choisie (Seb, 20/11). Toucher un compte du Compte de résultat
ouvre son Grand-livre.

**Écran Balance** (Seb et la trésorière, 10 novembre 2026 ; maquette
https://claude.ai/artifact/N1EtPWMPcDvo381hcZyB3M) : Comptes › ⋯ › **Balance**, à tout moment, pas
seulement à l'AG, et par la puce **« Balance »** à côté de Graphique et Tableau (Seb 12/11, à la place du
bouton « Voir la Balance » ; visible aussi dans le volet Comptes à côté du bilan). Recalculée **chaque fois qu'on ouvre l'écran** avec tout ce qui est enregistré
(rien n'est figé ni rangé dans Docs). La **période est dite en clair** sous le titre (« Période : du
1er septembre 2025 au 31 août 2026 »), avec la date des dernières transactions bancaires connues si
elle est plus tôt. Saison par défaut : **la dernière saison terminée si elle n'est pas clôturée** (celle dont on
prépare le bilan ; les vieilles saisons des relevés jamais clôturées ne comptent pas, Seb 10/11), sinon la saison en cours ; menu Saison, dates Du / Au pour
regarder une partie de la saison (bornées à la saison). Puces Tous les comptes / Bilan (classes 1 à
5) / Résultat (classes 6 et 7) ; tableau par classe, colonnes Compte, Libellé, Total période (débit,
crédit), Solde (débit, crédit), total par classe, totaux de Bilan, de Résultat et de la Balance ; un
compte touché montre ses écritures (date, pièce, libellé, débit, crédit, lettre) comme au Grand
livre, et **une pièce touchée ouvre sa fiche** par-dessus la Balance (la fermer y revient) ; « ✓ Équilibrée » ou l'écart. « Télécharger le PDF » : la Balance ci-dessus pour la même
période (téléchargée, pas rangée dans Docs). Les deux niveaux (Simple : trésorerie contre charges
et produits). API : `GET /finances/balance?season_id&start&end`, `GET /finances/balance/pdf`.

**Contrôle du FEC** (Seb, 30/10) : sous la ligne FEC, « FEC juste : n écritures équilibrées » ou
« FEC à corriger » avec la liste : écritures déséquilibrées, débit ≠ crédit, lignes à classer
(65900 / 75900 : Comptes › À catégoriser), écritures hors saison, numéros hors plan (classe 1 à 7,
3 chiffres au moins), comptes sans libellé, lettrage qui ne s'équilibre pas. À savoir sans être
faux : niveau Simple (trésorerie, sans tiers ni lettrage), pas d'à-nouveaux. L'assistant le lit
(`finance_ag_document`, document `fec`). Pas d'œil pour le FEC (fichier texte) : téléchargement
et Docs. À venir : import du FEC d'EBP (plan, tiers, à-nouveaux, rapprochement des lignes) quand la
trésorière aura donné le sien.

**Cap (Seb, 30/10)** : un logiciel de comptabilité aux normes françaises des associations (plan
comptable associatif, règlement ANC 2018-06, partie double, FEC), comme EBP ; pas d'IFRS. Reste à
faire pour y arriver : validation des écritures (irréversible, numérotation continue), écritures
saisies à la main (OD), lettrage à la main, bilan actif / passif, amortissements (codés le 20 novembre
2026, §8.14).

Les fichiers vont dans Docs › Privé › Saison <saison> › Financier › AG, avec le badge Brouillon / Validé /
Officiel du bilan ; l'AG (§5) les joint à la convocation.

À l'écran (Seb, 29/10) : le bilan produit est replié, il se déplie d'un toucher sur « Résultat ». Chaque
document a un œil (le fichier est produit, rangé dans Docs et ouvert comme dans Docs : Word et Excel dans
OnlyOffice, PDF dans la visionneuse du téléphone), un téléchargement et une icône Docs qui ouvre
Financier › AG.
Fermer l'aperçu (←) ramène au Bilan, sur le même bilan, aux Documents de l'AG (Seb, 29/10).

### 8.7 Complet : écritures, soldes de départ, clôture

- **Écritures** : journaux AN/AC/HO/NF/BQn/CA (date, pièce, libellé, lettre ; compte, débit,
  crédit en centimes, opération bancaire ou ligne de caisse d'origine). **Décision du 29 octobre
  2026** : elles ne sont pas stockées (pas de `fin_entries`) mais recalculées à chaque fois depuis
  les lignes de banque, de caisse, les comptes confirmés et les pièces (`ag_documents.books`) :
  toujours justes, rien à régénérer en passant de Simple à Complet. Seules la clôture
  (`fin_closings`), les soldes de départ (`fin_opening_balances`) et les écritures à la main du
  trésorier (`fin_manual_entries`, journal OD, §8.10 étape 4 : 411, 471) sont écrites.
- **Soldes de départ** (Comptes ⋯ › Soldes de départ, et Bilan › Préparer étape 2) : première saison
  dans l'appli, repris de la Balance de l'an dernier déposée dans Docs ; saisons suivantes : reportés
  par la clôture. **Règle (Seb, 10 novembre 2026, « que ferait un pro »)** : les soldes de départ sont
  les soldes de clôture de l'an dernier pour tous les comptes de bilan (banques, caisse, dettes 401 /
  467x, créances 411, fonds et report) ; les relevés ne servent qu'à **vérifier** les 512x. **Sous
  chaque solde qui n'est pas à zéro, une phrase dit ce qu'il veut dire** (Seb, 10/11 ; règles fixes du
  plan, jamais un chiffre inventé) : banque / caisse « l'argent au <veille> », ✓ si égal aux relevés ;
  401 « factures reçues, pas encore payées », avec les pièces non payées datées d'avant la saison
  (« donnent exactement ce total » quand c'est le cas) ; 467x ce que l'on devait à la personne ; 411 ce
  que des adhérents devaient ; 471 en orange « argent pas encore classé : un compte d'attente doit être
  vide, demandez à la trésorière » ; 110 « les fonds de l'association ». Piste en plus : une transaction
  bancaire des trois premiers mois du même montant (« Transaction bancaire du même montant : date,
  libellé ») ; `GET /finances/opening-balances/{saison}` rend `earlyTransactions` et `unpaidBefore`. Tant que
  rien n'est repris, l'appli ne connaît que la trésorerie des relevés : l'écran le dit en orange
  (« les soldes de l'an dernier ne sont pas encore repris ») et l'étape 2 de Préparer reste à faire au
  niveau Complet (`toCarry`). **« Reprendre les soldes de la Balance <saison précédente> (Docs › Financier) »** (le
  bouton nomme sa source, Seb 10/11 ; `GET
  /finances/opening-balances/{saison}/previous`) : l'appli cherche dans Docs › saison précédente ›
  Financier (tous sous-dossiers), sinon dans le Financier de la saison en cours (le dossier d'une
  saison terminée est en lecture seule à l'écran), le PDF le plus récent dont le nom contient « balance », lit ses
  colonnes Solde Débit / Crédit (`finances/balance_reader.py`, format d'EBP et le nôtre) ; si les
  colonnes ne se lisent pas (autre logiciel, scan, photo), le même lecteur que les factures lit le
  document et l'écran dit « lus par l'appli : à vérifier ligne par ligne ». Ne sont proposés que les
  comptes de bilan à solde non nul, hors 110 / 120 / 129 que l'équilibre recalcule. Les cases se
  remplissent, la vérification des 512x contre les relevés s'affiche (écart = chèque pas encore
  débité ou erreur, à expliquer), et **rien n'est écrit avant « Utiliser ces soldes »**. Sans Balance
  dans Docs : le message dit où la déposer, et les cases se remplissent à la main.
- **Clôture** (Bilan, bilan Officiel) : résultat reporté (120 / 129 → 110), écritures d'à-nouveaux
  de la saison suivante, saison verrouillée (plus de rattachement sans la rouvrir, trace gardée).
  **Le cadenas (10 novembre 2026, modèle EBP)** : la clôture **valide** toutes les écritures de la
  saison. Tant qu'elle n'est pas rouverte : aucun compte ne change sur une transaction bancaire ou
  une ligne de caisse de la saison (déjà), aucune pièce ne s'y rattache ni ne s'en détache (le
  rattachement automatique à l'import d'une pièce s'abstient aussi), un relevé dont la période touche
  la saison n'entre pas (compte rendu d'import : « Saison clôturée le … »). À l'écran : cadenas sur
  les lignes de Comptes des saisons clôturées, bandeau et Enregistrer grisé dans la fiche de la
  transaction ; Grand livre : colonne **Type** avec le cadenas sur chaque écriture et « Écritures
  validées par la clôture du … » en tête ; FEC : `ValidDate` = la date de la clôture (sinon la date
  de l'écriture). Bilan › Clôture garde la trace des clôtures rouvertes (« Clôturée le …, rouverte
  le … »). Pas de validation écriture par écriture : la saison se valide d'un bloc.
- **Un compte manque au plan (10 novembre 2026)** : depuis la fiche d'une pièce (« Modifier les
  catégories ») comme depuis la fiche d'une transaction bancaire (crayon à côté de « Compte »), le
  Plan comptable s'ouvre à la place de la fiche ; fermer revient à la saisie en cours, le nouveau
  compte dans la liste. Le plan s'enrichit au fil du classement, sans interrompre la tâche.
- **Numéro de pièce (10 novembre 2026, modèle EBP : colonne Pièce)** : chaque pièce reçoit à sa
  validation un numéro par saison et par journal, « AC-2025-001 » (AC achats, HO honoraires, NF
  notes de frais ; saison = septembre → août, l'année du début), donné une fois, jamais repris ni
  réattribué (`nf_notes.piece_number`). Il s'affiche sur la fiche de la pièce (« Pièce n° … »), dans la
  colonne Pièce du Grand livre et dans `PieceRef` du FEC ; sans numéro (pièce pas encore validée), le
  titre de la pièce. Le nom du fichier dans Docs ne change pas. **Numéro saisi** (Seb, 10 novembre) :
  la fiche d'une pièce (saisie à la main ou à vérifier) a un champ facultatif « Numéro de pièce » ;
  rempli, il remplace le numéro de l'appli (unique dans l'école, 20 caractères, majuscules
  indifférentes) ; vide, l'appli numérote à la validation, saisie à la main validée d'un coup comprise.
- **Comptes de tiers des profs (10 novembre 2026)** : une facture d'honoraires va au compte 467x
  dont le libellé porte le nom du prof. Un prof qui n'en a pas encore : à sa première facture, les
  livres créent « 467n Honoraires Nom » au prochain numéro libre (jamais le compte d'un autre prof).
  Un prof parti : on **désactive** son compte (case « Compte actif » du Plan comptable) ; Retirer
  sur un compte de tiers fait la même chose, un numéro de tiers ne se libère jamais, l'histoire du
  prof reste dans les Grands livres passés et dans la comparaison N-1.
- **Repartir à zéro sur cette saison (10 novembre 2026)** : Seb s'exerce sans la trésorière, se
  trompe, recommence. Bilan › Clôture, bouton « Repartir à zéro », le nom de la saison retapé
  confirme (trésorier seulement, `POST /finances/seasons/{id}/reset`). Pour la saison choisie
  seulement, **part** : les pièces datées de la saison quel que soit leur état (défaites comme
  « Annuler cette pièce » : fichiers à la corbeille de Docs, une note envoyée par un membre lui
  revient, numéros de pièce libres) et leurs rapprochements ; les comptes confirmés sur ses
  transactions bancaires et les justifications « sans facture » ; les écritures à la main, les soldes
  de départ, les explications, la clôture ; le plan comptable revient à sa copie mémorisée s'il y en a
  une. **Reste** : relevés et transactions bancaires, comptes en banque (nom, numéro au Grand
  livre), caisse, bilans calculés, autres saisons. Seb (10/11 13h27) : la fenêtre dit tout cela en
  clair, poste par poste, avant « Tout effacer ».
  **Mémoriser le plan comptable** (Comptes › ⋯ › Plan comptable, Seb 10/11 midi) : chaque copie
  entre dans un **journal** (`fin_chart_snapshots` : date, commentaire, comptes) affiché sous
  « Copies du plan » ; le commentaire est pré-rempli avec ce qui a changé depuis la copie précédente,
  calculé par l'appli (« 2 comptes ajoutés (6061 Eau, 6062 Gaz), 1 libellé modifié (606) » ;
  première copie : « Plan de départ »), le trésorier le garde ou le réécrit. Repartir à zéro propose
  la copie à remettre (la plus récente par défaut) ; la remise reprend libellés, natures, mots-clés et
  actif par numéro, recrée les comptes retirés, supprime les comptes ajoutés depuis (inactifs s'ils
  ont servi ailleurs). Sans copie, le plan ne bouge pas. Pas de « tag » plus fin :
  revenir à un instant précis rejouerait aussi Docs et ce que d'autres ont fait entre-temps ; la
  version honnête est une copie de la base sur le VPS.
- **Lettrage** : lettre de trois caractères par paire facture / paiement, comme le modèle ;
  paiement en plusieurs fois accepté (somme). **Depuis le 10 novembre 2026** : la facture entre au
  tiers à son montant (le total des pièces rattachées à la transaction), le paiement au montant de la
  banque ; la lettre n'est posée que si les deux sont égaux, sinon les deux lignes restent ouvertes
  sur le tiers (acompte, écart « à régler » dans la fiche de la pièce : `notes-de-frais.md` §7
  septies) et la charge est au montant de la facture. Un **« Reste dû »** (`settles` dans le port des
  pièces) n'est qu'un paiement de plus sur le tiers : la lettre se pose sur la facture et tous ses
  paiements quand leur somme fait la facture, sinon tout reste ouvert (10 novembre 2026). **Lettrage à la main** : dans Rapprocher,
  « Rattacher à une transaction bancaire… » sur une facture sans paiement ouvre la liste des
  transactions bancaires sans facture de la période (montants les plus proches en premier) ; le
  trésorier choisit, tout débit libre est accepté (`POST …/payee` avec `manuel`), l'écart reste.

### 8.8 Données et routes

Tables `fin_chart_accounts` (organisation, numéro, libellé, nature dépense / recette / tiers /
banque / caisse / attente, événement, mots-clés, actif), `fin_documents` (organisation, saison,
dossier HO/AC/NF/VE/CA, fichier Docs, lecture JSON, état à rattacher / rattachée / non payée /
espèces, opération bancaire ou ligne de caisse, origine photo / docs / notes de frais / helloasso,
proposé par, confirmé par et quand), `fin_operation_accounts` (opération, compte, montant :
ventilation), `fin_cash_lines` (caisse), `fin_entries` / `fin_entry_lines` (§8.7),
`fin_opening_balances`, `fin_payees` (§8.3 bis : organisation, nom, IBAN, BIC, fichier Docs du
RIB, enregistré par et quand ; le RIB d'un membre reste dans `nf_ribs`) ; dans `fin_documents`,
l'état de paiement à payer / préparé / envoyé, bénéficiaire, libellé, préparé par, payé par, dates
(payé = rattachée). Routes sous `/finances/chart`, `/finances/documents`
(`POST …/upload`, `POST …/{id}/confirm`, `…/unpaid`, `…/cash`), `/finances/cash`,
`/finances/entries`, `/finances/reports/{id}/documents?kind=synthese|rapport|grand-livre|balance|honoraires`.

### 8.9 Étapes (une PR chacune, sur le « vas-y » de Seb)

1. Plan comptable, Pièces (photo, lecture, proposition, confirmation), compte et pièce sur chaque
   ligne de Comptes, caisse, réglage Simple / Complet. Suffit pour la Synthèse.
   **Codée le 29 octobre 2026** (`finances/chart.py`, `finances/accounting.py`, tables `fin_settings`,
   `fin_chart_accounts`, `fin_operation_accounts`, `fin_cash_lines` ; écrans `finances/compta/`) :
   plan par défaut d'une association (`DEFAULT_CHART`) et commande
   `python -m app.plan_comptable_contretemps --ecole <id>` pour les comptes de la Balance 24-25 ;
   compte proposé d'après l'historique confirmé (même libellé sans ses chiffres) puis les mots-clés,
   jamais écrit sans confirmation ; fiche de l'opération avec ventilation (la somme doit faire la
   banque) ; puces Sans compte / Sans pièce ; la pièce d'une ligne = la dépense payée par cette
   opération (`nf_notes.bank_operation_id`) ; badge « Sans compte » sur le sous-onglet Comptes
   (saison en cours) ; caisse avec retrait au distributeur = virement interne ; niveau Simple /
   Complet dans Comptes › ⋯ › Plan comptable et, depuis le 29 octobre, sur la ligne Financier
   d'Admin › École › Personnalisation › Fonctionnalités (« Passer en Complet »). Reste : remise de
   chèques avec une sous-ligne par chèque rapprochée d'une famille, pièce choisie dans Docs ou
   photographiée depuis la ligne de Comptes, pièce sur une ligne de caisse.
1 bis. Virements (§8.3 bis) : puce, quatre états, aide au virement, RIB, Qui paie, notification.
   **Codée le 29 octobre 2026**, dans le module Notes de frais (`nf_notes.nature`, `supplier`,
   `prepared_*`, `payer_id`, `transfer_sent_*`, `bank_operation_id` ; `nf_pieces.doc_node_id` ; table
   `nf_payers` pour Qui paie) : puces Virements, Notes de frais, Honoraires, Achats réelles (À rattacher
   et Ventes restent des exemples) ; « + », rafale, « Encore une page », import de plusieurs fichiers,
   glisser-déposer sur ordinateur (Honoraires, Achats) ; Docs seul rangement et commande
   `python -m app.ranger_notes_frais` pour les anciennes enveloppes ; aide au virement, Qui paie,
   notification ; « Vu sur le compte » et « C'est payé ». Pas de `fin_payees` : le RIB d'un fournisseur
   est sur la pièce et repris du dernier achat chez lui. Reste : « Choisir dans Docs », lecture d'une
   photo de RIB, glisser-déposer sur Notes de frais (il faut « Pour qui ? »), « Ajouter une dépense à
   cette note » pour un achat, virement sans pièce, la pièce visible sur la ligne de Comptes (§8.4),
   la clé d'accès pour le RIB.
2. Documents de l'AG : Synthèse, Grand livre, Balance, Honoraires par prof ; Bilan par compte.
   **Codée le 29 octobre 2026** (`finances/ag_documents.py`, bloc `compta/DocumentsAG.jsx` sous un
   bilan, routes `GET /finances/reports/{id}/documents` et `…/documents/{synthese|balance|grand-livre|honoraires}`) :
   grand livre en mémoire depuis les lignes de banque (compte confirmé contre 512x, une ligne sans
   compte va dans « Dépenses / Recettes à classer ») et la caisse (530 ; un retrait = banque → caisse),
   soldes de départ de la trésorerie repris dans 110 « Report à nouveau » pour que la Balance soit
   équilibrée ; Synthèse par classe (60, 61…), trésorerie, fournisseurs à payer (dépenses validées pas
   encore payées), un bloc par événement ; Balance et Grand livre en PDF ; Honoraires par prof et par
   mois (notes d'honoraires payées) en Excel ; chaque fichier produit est rangé dans Docs › Financier ›
   AG (saison en cours, remplacé à chaque production). Le Bilan additionne par compte confirmé, l'IA ne
   classe plus que les lignes sans compte. Reste : badge Brouillon / Validé / Officiel sur les fichiers,
   dossier de la saison du bilan plutôt que la saison en cours, écritures de tiers (étape 4).
3. Rapport financier (gabarit Word du modèle, texte par le modèle, chiffres par l'appli).
   **Codée le 29 octobre 2026** (`finances/written_report.py`, table `fin_written_reports`, routes
   `GET/POST /finances/reports/{id}/rapport` et `…/rapport/download?format=docx|pdf`, ligne
   « Rapport financier » du bloc Documents de l'AG avec « Rédiger », Voir, Word, PDF) : le modèle
   reçoit les chiffres de la saison et de la précédente (chaque poste de la Synthèse, écart et %,
   totaux, résultat, trésorerie, événements), l'analyse du bilan et les consignes du trésorier ; il
   rédige dans la forme du rapport 2024-25 (introduction, A - Recettes, B - Dépenses, Points à revoir,
   conclusion) en citant les chiffres par des repères `{{clé}}` que l'appli remplace par ses propres
   montants ; un montant ou un pourcentage qu'il aurait écrit lui-même est signalé « à vérifier »
   (comme les diapos de l'AG, §5.1), un repère inconnu est effacé. Le texte est gardé (la dernière
   rédaction fait foi), relu à l'écran, produit en Word (python-docx) et PDF, rangé dans Docs ›
   Financier › AG ; coût noté dans Usage ressources (« rapport financier »). Reste : reprendre le
   gabarit Word de la trésorière tel quel (en-tête, police) plutôt qu'un Word simple, retouche du
   texte à l'écran avant le Word.
4. Complet : écritures, soldes de départ, lettrage, clôture.
   **Codée le 29 octobre 2026** (`ag_documents.py`, tables `fin_opening_balances` et `fin_closings`,
   routes `GET/PUT /finances/opening-balances/{saison}`, `POST/DELETE /finances/reports/{id}/close`,
   `GET /finances/operations/{id}/entries` ; écrans `compta/SoldesDepart.jsx`, bloc Clôture dans
   Documents de l'AG, écritures dans la fiche de l'opération) : au niveau Complet, une ligne de banque
   confirmée qui a une pièce passe par le tiers (achat : 6xx contre 401 le jour de la facture, puis
   401 contre 512x au paiement ; honoraires et notes de frais : 467x, celui dont le libellé porte le
   nom de la personne, sinon le plus court), avec une lettre AAA, AAB… commune aux deux lignes ;
   colonne Lettre du Grand livre. Soldes de départ : Comptes › ⋯ › Soldes de départ, par saison,
   prérempli par la trésorerie des relevés (ou les soldes reportés par la clôture précédente), un
   solde par compte du bilan, « Utiliser ces soldes au <début de la saison> », vérification des 512x contre les relevés,
   différence dans 110. Clôture (Bilan › Documents de l'AG, Complet) : résultat dans 110, soldes des
   comptes de bilan reportés sur la saison suivante, saison verrouillée (rattachement et caisse
   refusés tant qu'elle n'est pas rouverte ; « Rouvrir » garde la trace). Reste : lecture de la
   Balance PDF de l'an dernier pour préremplir, pièces « pas encore payées » dans 401 (elles restent
   dans « Fournisseurs à payer » de la Synthèse), écritures OD de régularisation.

À demander à la trésorière (vendredi 31 octobre) : son logiciel et si elle veut un export vers
lui ; si elle confirme elle-même dans l'appli (compte Trésorier) ; son plan comptable 2025-26 ;
qui tient la caisse ; les 717,50 € du compte d'attente ; qu'une pièce va dans la saison de sa
facture et non de son paiement (comptabilité d'engagement).

### 8.10 Le bilan en parcours (Seb, 9 novembre 2026)

But : produire depuis l'appli les documents de Docs › Privé › Saison › Financier › BILAN FINANCIER
(Balance, Grand-Livre général, Recettes-Dépenses, Rapport financier, plus Honoraires par prof et
FEC), **dans la même forme que ceux de la trésorière** (modèles 2024-25), sans rien de magique :
la trésorière valide point par point. Maquette : https://claude.ai/artifact/SvQXof5zZJRt51t6MLjPrY.
**Comptes ou Pièces à côté du bilan** (Seb, 10/11 ; maquette https://claude.ai/artifact/1LscgY7ak4mT7fKHU4bD4C) :
en tête du Bilan, une rangée « Bilan · Comptes · Pièces · Docs », Bilan à gauche et toujours allumé ; toucher
Comptes, Pièces ou Docs (l'écran Docs de l'appli, donné par l'hôte) l'ouvre à côté (il s'allume aussi), toucher Bilan ou ← referme. Sur ordinateur (≥ 900 px),
un volet s'ouvre à droite dans la même fenêtre, avec son propre fond, un cadre orange et le titre « À côté
du bilan : Comptes » ; la puce Bilan reste choisie, chaque moitié défile seule. La barre orange du milieu se
fait glisser (le volet prend de 25 à 75 % de la largeur), ou ⅓ ½ ⅔ en un geste ; ← referme le volet. Sur
téléphone, l'écran choisi s'ouvre en entier avec « ← Revenir au bilan ».
Contre-calcul indépendant de la saison 2025-26 depuis les relevés PDF du CIC (Balance, Synthèse,
questions) : `appbase/bilan/contre-calcul/` dans les fichiers du projet ; il servira de comparaison
avec ce que l'appli calcule (trésorière avec EBP, appli, contre-calcul : à trois).

**Financier › Bilan** = **Préparer** (sept étapes depuis l'étape de code 6 ci-dessous ; avant : trois onglets Préparer | Documents | Clôture). Préparer = six
étapes sous le titre « Étapes du bilan <saison> », chacune nommée par un verbe à l'infinitif sur la chose
(Seb 10/11), avec son compteur, dans l'ordre ; une étape montre ce qui reste, rien ne se calcule
sans que la trésorière l'ait vu :

1. **Obtenir les relevés** : la grille des relevés (§3) toute verte pour la saison.
2. **Reprendre les soldes de départ** au premier jour de la saison (§8.7) : repris de l'an dernier (ou reportés par
   la clôture) et 512x = relevés ; au Complet, « trésorerie des relevés seulement » reste orange.
3. **Rapprocher les factures et classer les transactions bancaires** (le titre dit quoi, Seb 10/11) :
   l'écran Rapprocher de Pièces (`notes-de-frais.md` §7 septies),
   filtré sur la saison, puis **un compte sur chaque ligne de banque** : d'abord les lignes où
   l'appli n'est pas sûre (proposition en bleu avec « ? », une par une : choisir le compte,
   rattacher la facture qui tranche, ou ventiler une remise de chèques entre Cours / Cotisations /
   Gala), puis les comptes sûrs par le libellé, validés **par compte entier** (« Valider le compte
   6226 Honoraires : 48 lignes »). Un numéro de compte ne s'affiche jamais seul : toujours avec son
   libellé.
4. **Compter la caisse et les factures non payées** : caisse, factures non payées au 31/08 (401), cotisations dues (411), compte
   d'attente (471) ; saisi à la main, une ligne par question.
5. **Passer les contrôles**, affichés en clair : solde de début + mouvements = solde de fin pour chaque compte
   bancaire ; aucune ligne sans compte ; Balance équilibrée ; résultat de la Synthèse = résultat de
   la Balance ; FEC juste. Un contrôle rouge bloque les documents.
6. **Produire les documents** (§8.6) **et comparer à l'an dernier** compte par compte, écart de
   plus de 30 % marqué « ? » : la trésorière l'explique en une ligne (reprise dans le Rapport) ou
   retourne pointer.
   **Budget prévisionnel de la saison suivante** (Seb, 20/11 ; maquette
   https://claude.ai/artifact/CZxrkQGxWLxEwepgf8jkSW, Budget.dc.html ; niveaux Simple et Complet) : une ligne
   toujours présente parmi les documents, « Budget prévisionnel : Budget prévisionnel 2026-2027.xlsx », « À
   remplir » tant que rien n'est tapé. Elle ouvre un tableau : une ligne par compte de charges et de produits actif
   du plan (sans « à classer »), le **réalisé** de la saison en face (même à 0), la case **Prévu** tapée et
   gardée tout de suite (pas de bouton Enregistrer) ; totaux et résultat prévu calculés. « Reprendre le
   réalisé » remplit chaque ligne avec le chiffre de la saison, à corriger. « Produire le document » télécharge
   l'Excel (Compte, Libellé, Réalisé N, Prévu N+1, totaux, résultat) ; Voir / Télécharger comme les autres ; le
   dépôt de l'étape 7 l'emporte seulement s'il est rempli. L'appli ne décide d'aucun chiffre. Rattaché à la
   saison qu'on clôture (`fin_budget_lines`, par numéro de compte), nommé avec la saison suivante (celle qui
   existe, sinon les années avancées d'un an). Le Prévisionnel (onglet) reste la prévision de trésorerie.

**Documents de référence** (question de Seb) : pas « voici un PDF, refais pareil ». Ceux de l'an
dernier servent à trois choses : le plan comptable et les regroupements (déjà installés chez
Contretemps ; pour une autre association, l'assistant les lit et propose un plan que la trésorière
valide), les soldes de départ, et la comparaison N-1. Les documents de l'appli restent un catalogue
fixe paramétré par le plan ; la mise en page suit le gabarit de la trésorière (Rapport : reste à
faire, §8.9 étape 3).

**Pièces** : pas nécessaires au compte d'exploitation (la banque donne tous les montants) ; elles
tranchent le compte des lignes ambiguës (Amazon, Temu, Carrefour), portent les factures non payées
au 31/08 et sont à conserver. Des scans médiocres suffisent (date, montant, fournisseur). Le bilan
n'attend jamais une pièce : une ligne sans pièce reçoit son compte à la main, signalée.

Étapes de code (une PR chacune) :
1. **Codée le 10 novembre 2026** : « Déjà payée » et la puce Rapprocher (`notes-de-frais.md`
   §7 septies), puis « Justifier sans facture » et « Demander le justificatif » (§7 octies).
2. **Codée le 10 novembre 2026** : Bilan en trois onglets **Préparer | Documents | Clôture**
   (`compta/Preparer.jsx`, `GET /finances/seasons/{id}/preparation`,
   `POST /finances/seasons/{id}/confirm-accounts`) : les six étapes avec leur compteur et un ✓ quand
   il ne reste rien ; 1 ouvre la grille des relevés, 2 les soldes de départ, 3 montre les compteurs
   de Rapprocher sur la saison (bouton « Ouvrir Rapprocher les factures ») puis les transactions bancaires sans
   compte : « À confirmer une par une » (aucune proposition : la fiche de l'opération) et « Comptes
   proposés par l'appli » regroupées par compte proposé avec **« Valider le compte 6226 Honoraires :
   48 lignes »** (`Accounting.confirm_many`, une opération déjà classée ou un virement interne est
   ignoré) ; 4 hors banque : texte d'attente ; 5 les contrôles en clair (relevés complets, soldes de
   départ = relevés, un compte sur chaque transaction, FEC juste) ; 6 renvoie à Documents. Documents =
   l'écran des bilans d'avant ; Clôture = la clôture portée par le bilan le plus avancé de la saison
   (Officiel, Validé, dernier), niveau Complet.

   **Pièce et compte (Seb, 20/11, « vas-y »)**, comme les logiciels du métier :
   - Rapprochement : le numéro de la facture (lu sur la pièce, `nf_notes.invoice_number`) ou le
     numéro de pièce de l'appli trouvé dans le libellé de la banque vaut le nom : montant + nom
     **ou numéro** = rattachée toute seule ; le montant seul reste une proposition.
   - **La pièce impose son compte** : rattachée (à la validation pour une pièce À valider), elle
     écrit ses comptes sur la transaction bancaire, pour toutes les natures (avant : ventes et
     salaires seulement), additionnés quand un virement paie plusieurs pièces. Rien n'est écrit si un
     compte y est déjà confirmé, si une ligne de la pièce n'a pas de compte, ou si les pièces ne font
     pas le montant de la banque (acompte, écart) : la proposition reste. Détacher retire ces
     comptes s'ils n'ont pas été changés depuis. Les règles (mots-clés, habitudes) ne servent qu'aux
     transactions sans pièce.
   - Étape 3, bloc **« Pièce et transaction pas dans le même compte (n) »** (et le contrôle de
     l'étape 5) : une transaction au compte confirmé dont la pièce (un seul compte, hors vente et
     salaire) est classée ailleurs ; « Garder 606 (la pièce) » remet la transaction sur le compte
     de la pièce, « Garder 627 (la transaction) » donne ce compte à la pièce (même payée, tant que la
     saison n'est pas clôturée ; un compte de dépenses seulement ; caché si la transaction est
     ventilée).
3. **Codée le 10 novembre 2026** : étape 4 **Hors banque** = la caisse (solde, renvoi à Comptes ›
   Caisse) et les **factures validées pas encore payées** (`AgPorts.unpaid`, désormais avec date,
   nature, compte de charge et nom) : au niveau Complet, une facture datée de la saison entre en
   charge le jour de la facture contre son tiers (401 / 467x), sans lettre, dans `books()` ; au
   niveau Simple elles restent dans « Fournisseurs à payer » de la Synthèse. Étape 6 **Documents et
   comparaison** : compte par compte, la saison et la précédente (montant, écart, %), **« ? »** quand
   l'écart dépasse 30 % ou que le compte apparaît ou disparaît, jusqu'à ce que la trésorière
   l'explique en une ligne (table `fin_season_notes`, `PUT /finances/seasons/{id}/notes/{numéro}` ;
   vide = effacée) ; le Rapport financier reçoit ces explications (`explicationsDuTresorier`).
   Cinquième contrôle : « Écarts avec la saison précédente expliqués ».
4. **Codée le 10 novembre 2026** : étape 4, **écritures à la main** (journal OD, niveau Complet) :
   ce qui n'est ni sur les relevés ni dans la caisse ni porté par une pièce, comme les cotisations
   dues au 31 août (411 contre 756) ou la régularisation du compte d'attente (471). Une ligne par
   question : date (dans la saison), libellé, compte débité, compte crédité, montant positif (le
   sens est donné par les deux comptes) ; la banque et la caisse refusées (elles passent par les
   relevés et Comptes › Caisse), les deux comptes différents, saison clôturée refusée. Table
   `fin_manual_entries` (la seule écriture stockée, avec la clôture et les soldes de départ ;
   `books()` les prend telles quelles au journal OD, le FEC aussi) ; `GET/POST
   /finances/seasons/{id}/manual-entries`, `DELETE /finances/manual-entries/{id}` ; trésorier
   seulement. Pas de modification : supprimer et refaire.
5. **Codée le 10 novembre 2026** : **remise de chèques** (libellé « REM CHQ », « REMISE DE
   CHEQUES »… : `chart.is_cheque_deposit`). La banque ne dit pas ce que payent les chèques :
   une remise n'est jamais « sûre », l'étape 3 la met dans « À confirmer une par une » avec la
   mention « Remise de chèques : à ventiler entre ses comptes », jamais dans un compte à valider en
   bloc. Sa fiche le rappelle et, dès qu'une remise a déjà été ventilée, propose **« Ventiler comme
   les remises précédentes »** : les comptes des remises passées (du plus fréquent au plus rare,
   `splitSuggestion`), le montant total sur le premier, à répartir ; une part à zéro est ignorée à
   l'enregistrement ; le total doit faire le montant de la banque (règle de §8.4). Pas de
   catégorie « Cours / Cotisations / Gala » codée en dur : ce sont les comptes de l'association.
6. **Codée le 10 novembre 2026** (maquette https://claude.ai/artifact/AQ4jHpBWkybxqEXuXXeN3s) :
   **Préparer en sept étapes, plus d'onglets Documents ni Clôture**. Étape 6 = les documents de la
   saison **d'après ceux de l'an dernier** (Seb : chaque association a les siens) : les fichiers de
   Docs › Financier (saison précédente) rangés dans un dossier dont le nom contient « bilan », à
   toute profondeur (`AgPorts.previous_documents`, `finances/season_documents.py`). Chaque fichier
   est **reconnu d'après son contenu** (haut de la première page d'un PDF, premières lignes d'un
   Excel, d'un Word, d'un texte), puis tout le contenu, puis son nom (quelqu'un a pu prendre des
   libertés avec les noms) : Synthèse, Balance, Grand livre, Bilan actif-passif, Honoraires, FEC,
   Rapport financier, sinon « Autre : à faire à la main ». **Chaque document s'affiche « Nom officiel :
   nom du fichier produit »** (Seb, 20/11), par exemple « Compte de résultat : Synthèse bilan 2025-2026.xlsx » :
   la Synthèse Dépenses-Recettes s'appelle **Compte de résultat** à l'écran, son fichier garde le nom de
   l'an dernier (année avancée), ou « Synthèse Dépenses-Recettes <saison>.xlsx » sans modèle. La trésorière coche ce qu'on refait et
   corrige la nature (« reconnu comme », table `fin_document_choices`, `GET/PUT
   /finances/seasons/{id}/documents`) ; « Ajouter un document que l'appli sait faire » complète.
   **Ordre et liste par défaut (Seb, 20/11)** : du plus simple au plus élaboré, Grand livre, Balance,
   Compte de résultat, Bilan actif-passif, Rapport financier, Budget prévisionnel, puis les « Autre ».
   **Honoraires versés aux professeurs (DAS-2)** (ce qui est payé à chaque professeur non salarié,
   pour la déclaration aux impôts au-delà de 1 200 € par an ; pas un document de l'AG) et **FEC** ne
   sont jamais cochés d'office, même reconnus l'an dernier : on les prend avec « Ajouter un document »
   (`season_documents.ON_REQUEST`). Le fichier des honoraires garde son nom « Honoraires par professeur ».
   **Un document, trois touches (Seb, 20/11 ; maquette https://claude.ai/artifact/TwsjGqxgjqZkF9gifoUtk7)** :
   chaque document que l'appli sait faire a sa ligne sous son nom officiel, avec **Comme l'an dernier**
   (le nom du fichier de l'an dernier, année avancée ; grisé sans fichier), **Nouveau** (le nom officiel :
   « Compte de résultat 2025-2026.xlsx ») et **Non** ; dessous, le fichier qu'on obtiendra. « Tout comme
   l'an dernier » et « Tout nouveau » règlent la liste. Stockage inchangé (`fin_document_choices`) : fichier
   de l'an dernier coché = comme l'an dernier, document ajouté coché = nouveau ; la réponse porte `rows`
   (`kind`, `label`, `lastYear`, `choice` same / new / none, `name`). Les fichiers non reconnus sont listés
   « à refaire à la main », avec la nature à corriger. **On produit un document à la fois** : « Produire »,
   puis « Voir » et « Télécharger » (plus de production d'ensemble). **Provisoire** : en Engagement, tant
   que la saison n'est pas clôturée, le nom du fichier et le titre du document portent « (provisoire) »
   (`AgDocuments.provisional`), comme dans les logiciels du métier ; après la clôture, le nom officiel,
   celui qu'on dépose dans Docs. En Trésorerie, pas de clôture, pas de mention. Un document de chiffres ne
   se corrige pas à la main : on corrige l'écriture et on le reproduit.
   **« Comme l'an dernier » reprend la présentation (Seb, 20/11), première étape : le Compte de résultat
   sur un tableur** (.xlsx, .xls, .ods ; `finances/presentation.py`). Un seul bouton « Produire ». Au premier,
   le fichier de l'an dernier est converti en .xlsx s'il le faut (LibreOffice), et le modèle regarde ses cases
   **une fois** : pour chaque case à montant tapé, quels chiffres de l'appli elle additionne (clés :
   `compte.<numéro>`, `honoraires.<professeur>`, `tresorerie.<compte>`, totaux, résultat, événements). Ce
   repérage est gardé (`fin_document_templates`, par école et par fichier de l'an dernier). Ensuite, et aux
   « Produire » suivants sans le modèle, **l'appli seule** recopie le fichier, avance les années des textes
   (« 2024/2025 », « 31/08/25 »), **pose chaque montant** et garde les formules. Une case sans source est
   vidée et listée « à compléter à la main » ; un compte qui a un montant et pas de ligne dans le tableau est
   listé aussi (sinon le total du tableau serait faux sans le dire). « Refaire la présentation » oublie le
   repérage (`DELETE /finances/seasons/{id}/documents/{nature}/layout`). Les autres documents en « Comme l'an
   dernier » gardent pour l'instant la présentation de l'appli, et l'écran le dit ; à venir : Word, puis PDF
   reconstruits.
   Chaque document prend **le nom de celui de l'an dernier, les années avancées d'un an**
   (« Balance 2024-2025.pdf » → « Balance 2025-2026.pdf »), au format que l'appli produit ; sans
   fichier l'an dernier : Synthèse, Balance, Rapport financier. Voir et Télécharger
   (`GET /finances/seasons/{id}/documents/{nature}/file?name=`) ; **rien n'est rangé dans Docs**
   (Seb 10/11) : on dépose soi-même ce qu'on garde. Le Rapport financier se rédige dans le bilan le
   plus avancé de la saison, créé « Officiel » s'il n'y en a pas (`POST
   /finances/seasons/{id}/rapport-report`). Étape 7 = **Clôturer** (§8.7), possible quand les
   étapes 1 à 6 sont vertes (`POST/DELETE /finances/seasons/{id}/close`), avec ce que fait la
   clôture en trois lignes et la trace des clôtures rouvertes. « Repartir à zéro » passe en bas de
   Préparer. La liste des bilans (pour l'AG) reste par ⋯ › Nouveau bilan, avec « ← Étapes du bilan ».
   **Voir sur chaque document** (Seb 13/11) : un PDF dans un nouvel onglet ; un Excel, le Rapport
   (Word) ou le FEC dans OnlyOffice, **en lecture seule et hors de Docs** : le serveur fabrique le
   fichier, le garde une heure dans un dossier temporaire (`APERCUS_DIR`, sinon le dossier temporaire
   du système), OnlyOffice le lit par un lien signé (`GET /bureautique/apercu/{jeton}`), rien ne
   revient. `Bureautique.apercu` est branché sur Financier par `FinancesReceiver(preview=…)`
   (`GET /finances/seasons/{id}/documents/{nature}/preview?name=`,
   `GET /finances/reports/{id}/rapport/preview?name=`) ; sans OnlyOffice : « L'aperçu n'est pas
   configuré sur ce serveur ».
   **« Déposer les documents dans Docs »** (étape 7, une fois la saison clôturée, Seb 13/11) :
   c'est la trésorière qui le touche, l'appli ne range toujours rien d'elle-même. Les documents
   cochés de l'étape 6, tels qu'au jour du dépôt, plus le Rapport financier s'il est rédigé, vont
   dans Docs › <saison> › Financier › le dossier dont le nom contient « bilan » (sinon « BILAN
   FINANCIER », créé) ; un fichier du même nom devient une nouvelle version. L'an prochain, l'étape
   6 repart de ces fichiers. `POST /finances/seasons/{id}/documents/deposit` (`AgDocuments.deposit`,
   port `AgPorts.deposit` = `deposer_bilan_financier`), trésorier seulement, refusé avant la clôture.
7. Comparaison appli / contre-calcul / EBP sur la saison 2025-26 et corrections.

### 8.11 Sources de pièces : kDrive et versements HelloAsso (Seb, 19 novembre 2026)

Le même jour, Seb a généralisé ces sources dans le sous-module **Importation automatique de pièces**
(`import-auto-pieces.md`) : la connexion kDrive devient une ligne « Drives du club » de Connexions
(`core.md` §3, avec Google Drive) et la lecture des dossiers un import réglé dans Pièces › ⋯. Ce qui
suit reste valable pour la paie, HelloAsso, le plan comptable et le dépôt du bilan.

Proposition, **pas codée** (maquette https://claude.ai/artifact/WSnkg4UEoszQxfLDCEctB6). Demande de
Seb : ASC La Ciotat range déjà tout sur un kDrive (Infomaniak : bulletins de salaire du coach, avis
URSSAF, factures) et reçoit chaque mois un virement HelloAsso qui additionne les licences payées.

**Un seul parcours** (Seb : « factoriser ») : Pièces › **Rapprocher** (`notes-de-frais.md`
§7 septies) puis Bilan › Préparer (§8.10). Le kDrive et HelloAsso ne sont que **deux sources de
pièces de plus** à côté de la saisie à la main ; leurs pièces arrivent dans les mêmes
« Suggestions de rattachement », avec le même bouton « Rattacher à cette transaction bancaire »
et le même Annuler. Sous le titre de chaque pièce, en gris, d'où elle vient : « Saisie à la main »,
« kDrive › SALAIRES », « HelloAsso ». Rien d'autre ne change dans Rapprocher ni dans le Bilan.

**Contrainte ferme (Seb) : rien ne change pour Contretemps**, dont la saisie se fait à la main sur
pièces papier. Les deux sources sont **éteintes par défaut** et allumées seulement à ASC La Ciotat ;
éteintes, aucun écran ne bouge (pas de ligne, pas de mention de la source). Tests à chaque PR :
une école sans source garde exactement ses écrans et ses écritures.

**Source kDrive** (sous-module à part, éteint par défaut ; nouveau point de branchement « source
de pièces » à valider par Seb avant le code, CLAUDE.md) :
- **Connexion** : une ligne **kDrive** dans Admin › École › Connexions (`core.md`), mêmes droits
  que les autres. On donne l'e-mail du compte Infomaniak, un **mot de passe d'application** (créé
  dans Infomaniak › Sécurité, pas le mot de passe habituel) et le numéro du kDrive ; l'appli lit
  par WebDAV. Les identifiants sont chiffrés comme ceux de HelloAsso, jamais montrés.
- **Dossiers** : on coche les dossiers à lire (« Que doit lire l'appli ? »). Rien n'est supposé sur
  l'arborescence (Seb, 19/11 : il ne sait pas encore où sont les pièces). Juste après la connexion,
  l'appli parcourt tout le kDrive une fois et écrit à côté de chaque dossier ce qu'elle y a
  reconnu (« 14 bulletins de salaire », « 3 factures », rien si rien) ; les dossiers qui en ont
  sont en haut. Elle ne garde de ce parcours que ces comptes. L'appli **lit
  seulement** : elle n'écrit dans le kDrive que sur le bouton « Déposer » (plus bas).
- **Lecture** : chaque nouveau fichier d'un dossier coché est lu une fois (même lecteur que les
  factures) et reconnu d'après son contenu : bulletin de salaire, avis URSSAF, facture ; un fichier
  non reconnu est ignoré et listé à part. Le fichier reste dans le kDrive : **rien n'est copié dans
  Docs** (règle de Seb du 10/11) ; la pièce garde le chemin et « Voir le fichier » l'ouvre.
- **Où restent les pièces** (question de Seb, 19/11) : **sur le kDrive, rien à copier**. L'appli
  garde le lien (chemin) et ce qu'elle a lu (date, montants, nature), jamais le fichier ; « Voir le
  fichier » l'ouvre depuis le kDrive. Trois cas prévus :
  - fichier **déplacé ou renommé** dans le kDrive : l'appli garde aussi son empreinte (taille et
    somme de contrôle) et le retrouve dans les dossiers cochés ; sinon la pièce affiche « Fichier
    introuvable dans le kDrive », ses écritures restent ;
  - kDrive **déconnecté** (mot de passe d'application révoqué) : les pièces et écritures restent,
    seul « Voir le fichier » ne marche plus, et la ligne de Connexions le dit ;
  - **conservation** : les pièces comptables se gardent 10 ans ; c'est le kDrive qui les archive.
    L'appli ne supprime jamais rien dans le kDrive, et la pièce prévient si son fichier a disparu
    (rappel : ne pas vider SALAIRES, URSSAF, FACTURES des saisons passées).
- **Paie complète, comme EBP** : un bulletin donne brut, cotisations du salarié, net payé,
  cotisations de l'employeur. Écritures : 641 Salaires au débit (brut), 645 Charges sociales au
  débit (part employeur), 421 Salaire à payer au crédit (net), 431 URSSAF à payer au crédit
  (les deux cotisations). Le virement du net solde 421, le prélèvement URSSAF solde 431 (l'avis
  URSSAF tranche le rapprochement, l'appli vérifie qu'il égale les cotisations des bulletins). Un
  bulletin pas encore payé entre quand même en charge à sa date (« Valider : à payer »), comme une
  facture non payée (§8.10 étape 4). Voir plus bas pour les comptes qui manquent. Au niveau Simple : seul le virement compte, comme aujourd'hui.

**Source HelloAsso** (module HelloAsso ; case « Rapprocher les versements dans le Financier »,
éteinte par défaut, voir `helloasso.md` §9) : chaque versement HelloAsso devient une pièce
explicative.

**Plan comptable** (question de Seb : faut-il un plan pour ASC ? Non) : l'école garde son plan
(plan de départ au choix pour une nouvelle association, §8.2 quater). Quand une source est allumée, ou
qu'une pièce de paie ou un versement HelloAsso arrive et qu'un compte manque, l'appli le dit une
fois : « Il manque 4 comptes pour la paie : 641 Salaires, 645 Charges sociales, 421 Salaire à
payer, 431 URSSAF à payer » (pour HelloAsso : 4671 Licences FFST à reverser, et un compte de frais
seulement si la campagne en a) ; **« Ajouter ces comptes »** en un geste, Annuler 10 s. Rien n'est
ajouté sans ce toucher ; Contretemps, sans source allumée, ne voit jamais la question.

**Paie : décision et code (Seb, 19/11, « code ce que tu peux » ; étape 3 ci-dessous)**. Un bulletin
de salaire est une pièce de nature **Paie** (Seb, 21 novembre 2026 : « Paie », plus court que « Bulletin de salaire », à l'écran partout ; `salaire`, journal SA, dossier Docs ›
Financier › SALAIRES › MM.AAAA), à plusieurs lignes comme une vente (§8.12) : 641 Salaires = le brut,
645 Charges sociales = la part de l'employeur, 431 URSSAF à payer = **en moins** les cotisations du
salarié et de l'employeur ; la somme des lignes est le net payé. La fiche demande seulement Salarié,
Date, Salaire brut, Cotisations du salarié, Cotisations de l'employeur, et montre le net, le coût pour
l'association et les écritures. Rattaché au virement du net, le bulletin **ventile** la ligne de
banque (641 et 645 au débit, 431 au crédit) ; le prélèvement de l'URSSAF se classe dans 431 (proposé
par le mot-clé URSSAF), qui revient à zéro. Pas de 421 : le net est payé par la banque le jour du
virement (le bulletin non payé au 31/08 reste dans « Fournisseurs à payer », pas encore en charge au
Complet). **Lecture des bulletins (Seb, 20/11, « fais les 4 et merge »)** : paie allumée, le lecteur
reconnaît un bulletin (photo, PDF, pièce du kDrive) et la pièce arrive en « Paie » avec le
salarié, la date, le brut, les cotisations du salarié (= brut − net à payer, impôt prélevé à la source
compris) et celles de l'employeur pré-remplis, À valider : la trésorière relit et valide. Dans la fiche,
joindre le bulletin remplit les montants encore vides (« Montants lus sur le bulletin : vérifiez-les. »).
Montants incohérents (net plus grand que le brut) ou paie éteinte : rien n'est pré-rempli, la pièce suit
le chemin habituel. **Certificat Urssaf (Seb, 17/12, « oui »)** : le certificat d'enregistrement du
Chèque emploi associatif (période, brut, salarié, rien à payer) est reconnu (`sorte` « attestation_paie »)
et joint comme justificatif (comme un avis de virement, `is_proof`) au bulletin du même mois, de
préférence au nom du salarié ; aucun montant ni écriture, rangé avec le bulletin. Sans bulletin ce
mois-là (ou plusieurs sans nom qui départage) : pas de pièce, le fichier reste dans À traiter.
**Relire le fichier (Seb, 17/12)** : une pièce À valider dont la lecture a échoué (rien de lu) montre
« Le fichier n'a pas été lu : rien n'est rempli. » et « Relire le fichier ». Nouvel échec : sa raison sous
la pièce (plafond mensuel de l'assistant atteint, format illisible…). Lue : la pièce est refaite d'après la
lecture (nature, montant, compte, transaction), l'ancienne défaite ; le fichier d'A TRAITER reste traité.
**Éteint par défaut, rien ne change pour Contretemps** : « L'association a des salariés » (non par
défaut) sur la ligne Financier de Fonctionnalités ; « Oui » ajoute au plan 641, 645 et 431 (le mot
URSSAF passe de 645 à 431), et Pièces montre la puce Paie et la nature Paie ;
« Non » rend 431 inactif. L'état est simplement « 431 actif dans le plan » : pas de réglage stocké.
Routes : `GET|PUT /notes-frais/paie` ({active}), `GET|POST /notes-frais/paie/comptes`, `paie`
({brut, salarie, employeur} en centimes) sur `POST /notes-frais/etablir` et `PATCH /notes-frais/notes/{id}`.

**Dépôt du bilan** : à l'étape 7, « Déposer les documents » demande **où** quand le kDrive est
connecté : kDrive (dossier choisi une fois, par exemple FINANCIER › BILAN <saison>) ou Docs comme
aujourd'hui ; sans kDrive, la question n'apparaît pas. C'est toujours la trésorière qui touche le
bouton.

Étapes de code, une PR chacune, sur le « vas-y » de Seb : 1. versements HelloAsso dans Rapprocher ;
2. connexion kDrive et lecture des dossiers (factures seulement) ; 3. bulletins et avis URSSAF,
paie complète ; 4. dépôt du bilan dans le kDrive.

### 8.12 Ventes dans Pièces (Seb, 19 novembre 2026)

Maquette validée par Seb (« ok, c'est bon ») : https://claude.ai/artifact/6BYVCSzcdbKPEx7rw8TYAD.
Demande de Seb : « il faut déjà que la vente unitaire marche » (il croyait qu'elle existait). Jusqu'ici
la puce Ventes n'affichait qu'un texte d'attente et une recette n'était qu'une ligne de banque dont on
confirme le compte de produits (§8.3 ter). Préalable à la source HelloAsso d'Importation automatique de pièces
(`import-auto-pieces.md` étape 6, `helloasso.md` §9).

**Une vente est une pièce comme les autres**, de nature **Vente** : même « + » que les dépenses
(Photo de la pièce, Choisir un fichier, Choisir dans Docs, Saisir à la main). La lecture propose dépense
ou vente : un bordereau de remise de chèques, un reçu ou une facture émise par le club est proposé en
Vente, la trésorière corrige. « Saisir à la main › Quelle pièce ? » propose Note de frais, Honoraires,
Achat **et Vente**. Elle se voit dans la puce **Ventes** de Pièces (À valider en tête, badge orange
comme les autres puces).

**La fiche d'une vente** :
- **De qui ou quoi** : texte libre (« Gala du 14 juin, billetterie », « Mairie de Sanary », « famille
  Martin ») ;
- **Date** : celle de la pièce ; la saison suit la date, comme toute pièce (§8.3) ;
- **Compte et montant**, une ou plusieurs lignes (« Ajouter une ligne », × pour en retirer) : un compte
  de produits (classe 7) ou un compte de tiers (par exemple 4671 Licences FFST à reverser), et un
  montant ; le total s'affiche dès qu'il y a deux lignes. Une ligne peut être en moins (un remboursement
  HelloAsso repris sur un versement, import-auto-pieces.md §4.2) tant que le total reste positif. Une vente simple a une ligne ; un versement
  HelloAsso en a plusieurs (756 Cotisations, 4671 Licences à reverser) ;
- **Pièce** : la photo ou le fichier, facultatif. Sans fichier, **rien n'est créé dans Docs** (règle du
  10 novembre).

**Rangement dans Docs** (Seb, 19/11, revient sur son croquis du même jour) : Docs › Privé › Saison ›
Financier › **VENTES** › **un sous-dossier par compte**, au nom du compte de la première ligne en
majuscules sans accent (756 Cotisations → VENTES › COTISATIONS), créé à la première vente de ce compte ;
pas par mois (contrairement à ACHATS), et plus de sous-dossiers vides créés à l'avance (ceux déjà créés
chez Contretemps restent). Rien à choisir dans la fiche : la ligne du compte décide. Une vente sans
compte va directement dans VENTES. **Compte renommé** (Seb, 19/11) : les fichiers déjà rangés ne
bougent pas ; les nouvelles ventes vont dans un dossier au nouveau nom. Nom du fichier comme les
achats : « 2026-06-16 Vente Gala billetterie 1240,00.jpg » (le total de la vente).

**Encaissement** (même parcours que le paiement d'un achat) : l'appli cherche sur les comptes **un
crédit** de même montant, à date proche ; la fiche le propose (« Transaction bancaire proposée ») avec
**Rattacher à cette transaction bancaire**, « Autre transaction… », **Pas encore encaissée**,
**Encaissée en espèces** (caisse, §8.5). Rien n'est rattaché sans un toucher ; Annuler 10 s ;
« Détacher » tant que la saison n'est pas clôturée. Un écart entre la pièce et la banque est signalé
(« Écart de 12,00 € avec la pièce : à vérifier »), jamais corrigé. Les ventes et les crédits sans pièce
apparaissent aussi dans Rapprocher, avec les achats (§7 septies de `notes-de-frais.md`).
États : **À valider** → **À encaisser** (pas encore vue sur le compte) → **Encaissée** (rattachée, ou
en espèces). Une vente saisie par la trésorière est validée en même temps : À encaisser, ou Encaissée
si le crédit est trouvé et rattaché.

**Comptabilité** : la vente rattachée donne son compte à la ligne de banque, ventilée s'il y a
plusieurs lignes (même ventilation qu'aujourd'hui, §8.4 : la somme doit faire la banque, sinon l'écart
est montré). Écriture : 512x au débit (le crédit de la banque, ou 530 caisse), chaque ligne de la vente
au crédit. Journal **VE**, numéro de pièce « VE-2025-001 » (§8.7). Une ligne de crédit **sans** vente
garde son compte confirmé dans Comptes, comme aujourd'hui : rien ne change pour les recettes déjà
classées, ni pour une école qui ne saisit pas de ventes.

**Versements HelloAsso** (Seb, 19/11, fil Importation automatique de pièces) : un versement = une vente à plusieurs
lignes, ventilée par formule (la trésorière dit une fois où va chaque formule). Une adhésion payée **en
plusieurs fois** tombe dans plusieurs versements, mêlée à d'autres personnes : on compte **par
paiement** (échéance, `cash_out_date`), chacune répartie au prorata de l'adhésion. Exemple : 300 € dont
72 € de licence, en 3 fois : chaque échéance donne 76 € en 756 et 24 € en 4671 ; les trois versements
additionnés font le total. Codé avec l'étape 6 d'Importation automatique de pièces, pas ici.

**Remise de chèques détaillée chèque par chèque** (Seb, « fais les 4 », 20 novembre 2026 ; codée le
20 novembre) : une vente a **un nom par ligne** quand elle en a plusieurs (« Nom (chèque de…) »,
au-dessus du compte et du montant ; `nf_depenses.description`). Une pièce lue qui liste ses chèques
(bordereau détaillé, page du cahier : la lecture renvoie `cheques`, nom et montant de chacun, dans la
même requête) devient une vente **à une ligne par chèque** quand leur somme fait le total lu : le nom
est rapproché d'une fiche de l'appli (même nom, ou à une lettre près), le compte est celui de la
dernière ligne de vente à ce nom, sinon celui de la dernière vente ; tout se corrige dans la fiche.
Encaissée, la ligne de banque est ventilée **par compte** (les chèques d'un même compte
s'additionnent ; la caisse de même). Pas encore : le paiement sur la fiche de l'élève, « qui n'a pas
payé », le compte déduit de l'inscription (§8.3).

**Données** : pas de table ni de colonne nouvelles. `nf_notes.nature = "vente"`, `supplier` = « De
qui ou quoi » ; une ligne = une `nf_depenses` (compte = `nf_categories` reflet d'un compte de produits
du plan, port `Ports.plan_ventes`, jamais mêlé aux catégories de dépense) ; `bank_operation_id` = le
crédit rattaché (étape 2) ; journal VE (§8.6, `JOURNALS`). Le compte de tiers d'une ligne (4671) viendra avec HelloAsso :
à l'étape 1, seuls les comptes de produits sont proposés.

**Étapes de code**, une PR chacune, sur le « vas-y » de Seb :
1. Saisir une vente : nature Vente dans le « + » et la lecture, fiche à une ou plusieurs lignes,
   comptes de produits, puce Ventes avec badge, rangement dans VENTES › nom du compte.
   **Codée le 19 novembre 2026** (`notes_frais` : `VENTE`, `etablir(lignes=…)`, `PATCH lignes`,
   `categories?ventes=true` ; écran `notes-frais/Vente.jsx`). Une vente validée est À encaisser :
   jamais dans Virements, Rapprocher, « Fournisseurs à payer » ni « Mes notes de frais ».
2. Encaisser : crédit proposé, Rattacher / Pas encore encaissée / Encaissée en espèces, ventes et
   crédits dans Rapprocher, ventilation de la ligne de banque, journal VE au Grand livre et à la Balance.
   **Codée le 19 novembre 2026**, sur le « vas-y » de Seb. Précisions :
   - **Crédit proposé** : même montant, hors virements internes, à partir de 15 jours avant la date de
     la vente, le plus proche en date (au même nom d'abord). Sinon, jusqu'à trois crédits au même nom
     à un autre montant, avec l'écart. « Autre transaction… » : les crédits sans vente des 60 jours
     avant la vente. Jamais rattaché tout seul (pas de « la banque décide » pour une vente).
   - **Rattacher** : la vente passe Encaissée et ses lignes deviennent les comptes confirmés de la
     ligne de banque (Comptes), **seulement si leur somme fait la banque** et si la ligne n'avait pas
     déjà un compte ; sinon la ligne reste à classer et l'écart se voit sur la fiche. La fiche montre
     les écritures : 512x au débit, chaque ligne au crédit, journal VE.
   - **Détacher** : la vente revient À encaisser ; les comptes de la ligne de banque sont retirés
     s'ils sont encore ceux de la vente (changés depuis dans Comptes : on n'y touche pas).
   - **Encaissée en espèces** : une ligne de caisse (§8.5) par ligne de la vente, au jour de la vente,
     libellé « VE-2026-001 De qui ou quoi » ; Détacher ou Annuler la pièce les retirent.
   - **Pas encore encaissée** : la vente reste (ou passe) À encaisser.
   - **Rapprocher** : les ventes rejoignent les suggestions et les pièces sans paiement (« À
     encaisser »), et le badge ; la partie **Crédits sans vente** n'apparaît que dans une école qui
     saisit des ventes (rien ne change pour les autres).
   - **Grand livre, Balance, FEC** : une ligne de banque qui porte une vente est au journal **VE**
     (« Ventes ») au lieu de BQ. Les espèces restent au journal de caisse.
   - Port `Banque` (`notes_frais/ports.py`) : `credits`, `tous_credits`, `ventiler`, `deventiler`,
     `entrer_en_caisse`, `sortir_de_caisse`, faits par `notes_frais_contretemps` sur les tables du
     Financier (`fin_operation_accounts`, `fin_cash_lines`). Pas de table ni de colonne nouvelles.
Puis prévenir le fil Importation automatique de pièces (étape 6, HelloAsso).

### 8.13 Emplacement des pièces manuelles (Seb, 19 novembre 2026)

Maquette : https://claude.ai/artifact/32JWw7Ga3jbpetgCXGbYMQ. Demande de Seb : le rangement des pièces
saisies avec « + » (photo ou fichier), aujourd'hui en dur (§8, `notes_frais/service.py` `DOSSIERS`),
devient réglable par nature, dans Docs ou sur un drive du club (Admin › École › Connexions, « Drives
du club », `core.md` §3). **Codé le 19 novembre 2026** (`notes_frais` : `StoragePlace`, routes
`/notes-frais/emplacements` ; écran `notes-frais/Emplacements.jsx`).

- **Où** : Financier › Pièces › ⋯ › **« Emplacement des pièces manuelles »**, pour qui a l'Accès au
  Financier. Plein écran, croix en haut à droite pour revenir à Pièces.
- **Une saison à la fois** (Seb, 19 novembre : « l'emplacement peut être différent chaque saison ») :
  en haut, le choix de la saison (la saison en cours par défaut ; caché s'il n'y en a qu'une). Chaque
  saison a son réglage ; **une saison sans réglage reprend celui de la saison d'avant** (Seb : « OK »),
  sinon le rangement d'aujourd'hui. Une pièce va à l'emplacement de la saison de sa date.
- **L'écran** : une ligne par nature, **Factures d'achat**, **Honoraires**, **Notes de frais**,
  **Ventes**, avec le chemin où vont les nouveaux fichiers. Toucher une ligne ouvre sa fiche (← revient).
- **La fiche** : **Où** (Docs ou un des drives connectés) et **Dossier**, choisi dans un sélecteur
  de dossiers (descendre, ←, « Nouveau dossier », bouton principal « Choisir ce dossier »). Dessous,
  les sous-dossiers automatiques ne changent pas : HONORAIRES par prof puis par note, Notes de frais
  par personne puis par note, VENTES par compte de recettes (§8.12). **Achats** : case « Un
  sous-dossier par mois (08.2026) », cochée par défaut (comme aujourd'hui) ; décochée, les factures
  vont directement dans le dossier choisi (Seb, 19 novembre).
  Un exemple de chemin complet est affiché. « Revenir à l'emplacement par défaut » quand il a changé.
  Chaque changement : « … : emplacement changé. », Annuler 10 s.
- **Saison** : dans Docs, le dossier se choisit **dans le dossier Financier** de chaque saison (Docs ›
  Privé › 2025-2026 › Financier › …), comme aujourd'hui : Financier est réservé aux trésoriers, une
  pièce n'en sort pas. Sur un drive, l'appli ajoute **un dossier par saison** sous le
  dossier choisi (« COMPTA › ACHATS › 2025-2026 › 08.2026 ») (Seb, 19 novembre : « Oui »).
- **Par défaut** : l'emplacement d'aujourd'hui (FINANCIER › ACHATS, HONORAIRES, Notes de frais,
  VENTES). Tant que personne ne change rien, **rien ne bouge** (Contretemps, Le Beausset) : aucune
  ligne en base, même chemin. Tests à chaque PR.
- **Fichiers déjà rangés** : ils restent où ils sont (la base garde où est chaque fichier) ; seules
  les nouvelles pièces vont dans le nouvel emplacement, comme pour un compte renommé (§8.12).
- **Hors du réglage** : A TRAITER, VIREMENTS SANS FACTURE, RELEVES BANCAIRES et SALAIRES (§8.11) restent
  en dur. Les
  pièces d'Import auto pièces gardent leur propre destination.
- **Données** : une ligne par école, nature et saison changées (`nf_storage_places` : organisation,
  nature, `season_id`, `target_kind` docs | drive, `target_ref` = le drive, `target_path`, `by_month` pour les achats). Le dépôt sur un drive
  réutilise celui d'Import auto pièces (`drives`, plus la création des dossiers manquants) ; le
  fichier déposé est **lié** à la pièce comme pour Import auto pièces (`linked`) : l'appli ne le
  déplace ni ne l'efface plus, et la fiche montre « Drive › … ». Drive injoignable : la pièce est
  rangée à l'emplacement par défaut dans Docs. Une pièce mise de côté (A TRAITER) reste dans Docs.

**Étape de code**, une PR, sur le « vas-y » de Seb : table, écran et rangement par `_chemin`.

### 8.15 Rangement des pièces (Seb, 11 décembre 2026)

Maquette https://claude.ai/artifact/XxjDuMquRHtSRBw2XPy666 (validée : « Ouais, ok. »). Seb, avec le président
et le trésorier d'ASC : des associations auront kDrive, d'autres Google Drive ou l'espace de l'appli ;
certaines ont déjà leur organisation. « Il faut à la fois être rigide, c'est-à-dire proposer des choses, et
être souple. »

- **Où** : Financier › Pièces › ⋯ › **« Rangement des pièces »** (Accès au Financier), plein écran, croix.
  Il remplace l'entrée « Emplacement des pièces manuelles » (§8.13), qui s'ouvre maintenant depuis cet écran.
- **Pour le financier seulement** (Seb) : le rangement de ce qui n'est pas financier (règlement
  intérieur…) se fera plus tard, ailleurs, sur le même principe : « deux mondes séparés », « qui peuvent se
  connaître ».
- **Principe** : l'appli ne lit jamais le nom d'un dossier, seulement sa nature. Le rangement d'une
  association est une donnée (dossier, nature, par mois ou non), pas du code ; les trois voies ci-dessous
  produisent cette même donnée.
- **Par saison** (choix en haut, saison en cours par défaut) : un réglage vaut pour sa saison et les
  suivantes ; les saisons passées gardent le leur, aucun fichier n'est déplacé. Chercher sur plusieurs
  années passe par la base (chaque pièce garde sa date, sa nature, où est son fichier), pas par les dossiers.
  Pour ASC, Seb veut le même moule pour toutes les saisons : « Créer ces dossiers » sert aussi pour une
  saison passée (dossiers vides, remplis ensuite à la main).
- **1. Où sont rangées les pièces** : un drive du club (kDrive, Google Drive ; Admin › École › Connexions) ou
  « Dans l'appli » (Docs). Sur un drive : **dossier de départ**, modifiable ; l'appli y ajoute la saison puis
  FINANCIER. On tape son nom ou on le choisit (« Choisir », les dossiers du drive). **Introuvable** (Seb,
  17 décembre) : l'écran le dit (texte simple, pas en rouge : ce n'est pas une erreur) et le bouton du bas devient « Créer « ASC La Ciotat » puis ces dossiers » (un seul bouton, Seb) ; l'appli ne le
  crée jamais seule, pour ne pas faire un doublon d'un dossier rangé ailleurs. kDrive : créé dans « Mon
  dossier » ; Google Drive : impossible, le dossier doit être partagé avec l'appli.
- **2. Comment** :
  - **« Utiliser le rangement proposé ci-dessous »** : `<départ> › <saison> › FINANCIER ›` RELEVES BANCAIRES,
    ACHATS (› FFST), PAIE, VENTES, BILAN (validé pour ASC le 11 décembre), et **un seul `<départ> › A TRAITER`
    au-dessus des saisons** (Seb, 17 décembre : plus d'A TRAITER par saison ; l'appli range chaque pièce
    dans la saison de sa date). Ce dossier est créé avec les autres ; l'Importation automatique le lit une
    fois choisi dans Pièces › À traiter › « Choisir le dossier » (`import-auto-pieces.md`). L'adresse complète, saison
    comprise, est écrite au-dessus de la liste et sur le bouton : **« Créer ces dossiers dans Drive « kDrive »
    › Private › ASC LA CIOTAT › 2026-2027 › FINANCIER »** (Seb : « le plus clair et explicite possible »).
    Case « Un sous-dossier par mois » sous ACHATS, décochée par défaut.
    **Toutes les natures suivent le rangement** (Seb, 17 décembre, après un bulletin parti dans Docs ›
    SALAIRES) : paie › PAIE (sans sous-dossier par mois), honoraires › HONORAIRES › prof (ou ACHATS, voir plus bas), notes de frais ›
    NOTES DE FRAIS › personne, à côté de ACHATS. HONORAIRES est optionnel (Seb) : une case « Créer ce dossier » sous
    HONORAIRES, décochée par défaut ; décochée, les honoraires vont dans ACHATS (› prof). Un rangement créé avant (seuls ACHATS et VENTES réglés) :
    une nature sans emplacement à elle prend son dossier voisin de ACHATS dans le même FINANCIER, sans
    rien enregistrer ; un réglage fait à la main passe devant. La paie apparaît dans « Emplacement des
    pièces manuelles » quand l'association a des salariés, avec sa case « Un sous-dossier par mois ».
  - **« Garder mon rangement »** : les dossiers existants restent, on dit la nature de chacun.
  - **« Décrire mon rangement »** : on l'écrit en français, une requête au modèle propose une arborescence,
    on corrige en lui répondant ; le résultat est enregistré comme une donnée (comme le Prévisionnel).
- **Étapes de code**, une PR chacune :
  1. **Codée le 11 décembre** : l'écran, et le rangement proposé **sur un drive**. « Créer ces dossiers »
     crée les dossiers (vides) et règle l'emplacement (§8.13) des **factures d'achat** et des **ventes**
     saisies avec « + » sur `<départ>/{saison}/FINANCIER/ACHATS` et `…/VENTES` : « {saison} » dans le chemin
     d'un emplacement dit où va le dossier de la saison (celle de la date de la pièce), au lieu de
     l'ajouter au bout. Drive muet : rien n'est réglé. « Dans l'appli » : rien à créer, les dossiers du
     Financier existent déjà. « Garder mon rangement » ouvre l'écran des emplacements par nature (§8.13).
     « Décrire mon rangement » est grisé (« Bientôt »). `POST /notes-frais/rangement` ; port
     `creer_dossiers` ; pas de table nouvelle.
  2. Garder mon rangement : une nature par dossier existant, y compris relevés, paie et bilan, et les
     dossiers lus par l'Importation automatique de pièces réglés au même endroit.
  3. Décrire mon rangement.
  4. Relevés, paie, honoraires, notes de frais et documents du bilan rangés dans ces dossiers ; case
     « par mois » pour les autres dossiers.

### 8.14 Écritures de fin d'année (Seb, 20 novembre 2026)

Maquette validée : https://claude.ai/artifact/ABJ3SmKcdvpPNFucQ1QcLr. Niveau Engagement (partie double)
seulement. Bilan › Préparer, **étape 4**, premier bloc « Écritures de fin d'année <saison> » : l'appli
repère ce qui ne tombe pas sur la bonne saison, la trésorière choisit ligne par ligne, puis valide.
**Règle** : une dépense ou une recette va dans la saison qu'elle concerne, pas dans celle où l'argent
est passé.

**Ce que l'appli propose** (règles fixes, pas de modèle ; `finances/year_end.py`), depuis les
transactions bancaires classées dans un seul compte :

| Nature | Repérée quand | Montant | Écriture au dernier jour |
|---|---|---|---|
| Charge payée d'avance | une dépense payée une seule fois dans la saison, et déjà une fois un an plus tôt (330 à 400 jours) : elle est annuelle ; une partie de ses douze mois tombe après la fin de la saison | le prix × mois d'après / 12 | Débit 486 Charges constatées d'avance, Crédit le compte de la charge |
| Produit reçu d'avance | les recettes des comptes 756 (cotisations) encaissées les deux derniers mois de la saison, une ligne par compte | leur total | Débit le compte 756, Crédit 487 Produits constatés d'avance |
| Facture pas encore reçue | une dépense payée chaque mois de la saison sauf le dernier | la médiane des paiements | Débit le compte de la charge, Crédit 408 Fournisseurs, factures non parvenues |
| Amortissement | un achat de 500 € ou plus classé dans un compte 606 | la dotation de la saison | Débit 2154 Matériel, Crédit le compte 606 (le prix, au jour de l'achat) ; Débit 6811 Dotations aux amortissements, Crédit 28154 Amortissements du matériel |

Une charge annuelle payée pour la première fois n'est pas repérée (rien ne dit qu'elle est annuelle) :
elle se saisit par « Ajouter une écriture », plus bas dans la même étape.

**Les touches nomment la saison** (Seb : « passer l'écriture » n'est pas clair) : d'avance, « Compter en
<saison suivante> » / « Laisser en <saison> » ; facture pas encore reçue, « Compter en <saison> » /
« Laisser en <saison suivante> » ; amortissement, « Étaler sur N ans » / « Tout en <saison> », avec la
durée 3, 5 (par défaut) ou 10 ans. **Le choix conseillé est déjà fait**, avec sa raison en une ligne
(« Conseillé : Compter en 2026-2027. Concerne sept. 2026 à juin 2027. ») : compter, sauf en dessous de
100 € (« cela ne change presque rien au résultat ») ; étaler un achat de 500 € ou plus. « Voir
l'écriture » montre le débit et le crédit. En bas : résultat avant ces écritures, effet des choix,
résultat de la saison ; un seul bouton, **« Valider mes choix »**, puis « Annuler » tant que la saison
n'est pas clôturée.

**Amortissement** : linéaire, par mois entiers à partir du mois de l'achat ; la somme des dotations fait
exactement le prix. Les saisons suivantes reçoivent leur dotation toutes seules jusqu'à la fin de la durée.

**Saison suivante** : les charges et produits d'avance et les factures pas encore reçues sont repris au
premier jour (écriture inverse), une fois la saison clôturée, donc ses soldes reportés : l'assurance
payée d'avance devient la charge de la nouvelle saison.

**Données** : table `fin_year_end_entries` (un choix validé par ligne proposée : nature, libellé, texte,
raison, date, montant, compte, gardé ou non, durée). Comme le reste du grand livre (§8.7), les écritures
ne sont pas stockées : `books()` les recalcule depuis ces choix (journal OD). Valider crée dans le plan
les comptes mouvementés qui manquent (486, 487, 408, 2154, 28154, 6811). « Repartir à zéro » efface
aussi ces choix. Bilan actif-passif : un bloc « Immobilisations » (comptes de classe 2, l'amortissement
en négatif) quand il y en a. Routes : `GET`, `POST`, `DELETE /finances/seasons/{id}/year-end`.

## 9. Reste à faire

- Connexion bancaire (§3.5) : relevés PDF du CIC.
- Améliorations notées : tableau plus lisible sur téléphone, catégories modifiables, « reste à
  recevoir » HelloAsso, textes ≥ 17 px (l'écran est repris tel quel).
