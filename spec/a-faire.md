# Ce qui reste à faire (état au 27 octobre 2026)

Tout ce qui est dans `main` est en ligne. Liste courte ; le détail est dans la spec de chaque
module. Rayer ce qui est fait.

## Sur le « vas-y » de Seb

- Financier : pièces et comptabilité pour les documents de l'AG (`modules/financier.md` §8),
  quatre étapes ; AG de Contretemps en novembre 2026, la première étape suffit à la Synthèse.
- Financier : le bilan en parcours Préparer | Documents | Clôture (`modules/financier.md` §8.10),
  étape 6 (comparaison appli / contre-calcul / EBP) ; les étapes 1 à 5 sont codées le 10 novembre.
- Financier : Grand livre et Balance au format du logiciel de la trésorière (but fixé par Seb le
  10 novembre) : cadenas, numéro de pièce, mise en page et « Repartir à zéro sur cette saison » (pour
  s'exercer) faits le 10 novembre (§8.6, §8.7) ; reste la comparaison appli / contre-calcul / EBP sur les
  documents 2025-26 produits par l'appli.
- Socle par saison (`core.md` §13) : groupes, droits, cours = groupes, champs des membres, famille
  par l'email du payeur, création de saison en un écran, tarifs, HelloAsso (`modules/helloasso.md`),
  formulaire d'inscription de l'appli (à concevoir : celui de Contretemps est à rendre propre à chaque
  association, étude à part). HelloAsso par saison : « HelloAsso fait tout » ou « L'appli fait tout,
  HelloAsso encaisse », paiement par carte avec les clés de l'école (`modules/helloasso.md` §8).
- Reprise de Sambo Admin dans Assofight pour ASC La Ciotat (Seb, 18 novembre) : adhérents entièrement
  imposés par HelloAsso, tableau, impayés, contact, résiliation (`modules/helloasso.md` §7) et module
  FFST (`modules/ffst.md`). Module Essai (`modules/essai.md`, 18 novembre) : étapes 1 à 3 codées ; reste à
  lancer la reprise des inscrits de Sambo Admin sur le VPS. Inscription à la séance (§4 bis) et Mail d'invitation
  (§4 ter) codés le 4 décembre ; reste à saisir le lien pour s'inscrire d'ASC dans ⋮ › Mail d'invitation. Client mail de la Messagerie : sous-module Mail (`modules/mail.md`), à coder en trois
  étapes.
- Importation automatique de pièces (`modules/import-auto-pieces.md`, Seb 19 novembre) : drives du club dans
  Connexions, puis l'écran Pièces › ⋯ › Importation automatique de pièces ; six étapes.
- Saisons en module optionnel (fil du 24 octobre).
- Signature de documents : retours de Seb après ses tests (`modules/signature-documents.md`).
- `SPEC.md` à réduire à ce qui est propre à Contretemps.
- Actualités (`modules/actualites.md` §10) : deux étapes, actus en texte puis médias (Seb, 6 novembre).
- Publications (`modules/actualites.md` §12) : Actualités devient Publications, plusieurs blogs
  (Actus, Techniques) et catégories, codé en une PR (#233), en attente de mise en ligne (Seb,
  12 novembre). Reste : supprimer un blog avec Annuler 10 s, ordre des onglets, recherche.

## En cours

- Alertes (`modules/alertes.md`, Seb 10 décembre) : étape 1 (écran et réglages) en PR ; étape 2
  envoi des alertes ajoutées à leur jour et leur heure ; étape 3 thèmes HelloAsso branchés.
- Connexion bancaire du Financier (`modules/financier.md` §3.5) : codée le 28 octobre, à essayer
  avec BoursoBank (école de test) puis le CIC de l'école ; lecture automatique et rappel avant
  l'expiration codés le 10 novembre. Ensuite : relevés PDF du CIC.
- Création d'école avec son premier administrateur (prénom, nom, email ; administrateur principal
  et invitation), puis ouverture d'Admin › École pour les premières informations (Seb, 28 octobre).
  Aujourd'hui personne ne peut ajouter le premier administrateur d'une école neuve.

## En attente d'une décision de Seb

- Mot pour « membre + compte de connexion ».
- SMS : prestataire (Brevo proposé). Certificat médical : jamais enregistré.
- Conversations de l'assistant en base (aujourd'hui en mémoire du serveur).

## Rappels pour qui reprend

- Migrations en production : `deploy.sh` les applique ; toujours après une sauvegarde.
- L'assistant ne voit jamais la santé des membres ; il n'écrit jamais un chiffre.
- Tests : `cd backend && pytest` ; les tests de PDF échouent sans Chromium, c'est connu.
