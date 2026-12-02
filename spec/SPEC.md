# Spécification — Application Contretemps

Application de gestion pour écoles de danse, multi-écoles dès la conception, avec
**EcoleTest** et **Contretemps** (Le Beausset, France) comme premières écoles gérées.
Web + mobile Android (et iOS si possible), destinée aux admins, professeurs et élèves/familles.

---

## 1. Stack technique

- **Frontend** : React (web), empaqueté en app mobile via **Capacitor** (Android en priorité, iOS envisagé plus tard)
- **Backend** : Python avec **FastAPI**
- **Base de données** : PostgreSQL
- **Envoi d'emails** : depuis l'adresse `dansecontretemps@gmail.com` (SMTP Gmail avec mot de passe d'application, ou service tiers si le volume augmente)
- **Paiements / inscriptions** : envisagé via **HelloAsso** (gratuit pour les associations) plutôt que Stripe — pour l'instant on ne fait rien de ce côté
- Pas de Mac disponible → build iOS prévu via un service cloud (ex. Codemagic) le cas échéant

---

## 2. Rôles, comptes, écoles et authentification

### 2.1 Philosophie multi-écoles

L'application gère plusieurs écoles, dont les données sont **totalement indépendantes et
étanches** les unes des autres. Dans un premier temps, deux écoles : **EcoleTest** et
**Contretemps**.

Quatre rôles au sein d'une école : **Élève**, **Professeur**, **Admin**, et **Owner** (un
admin qui administre en plus la liste des admins, voir §2.4). Au-dessus des écoles, un
cinquième rôle, **Superuser**, réservé au propriétaire de l'application (§2.5). **Un compte peut cumuler
plusieurs rôles** (décision du 2026-09-21), par exemple Professeur ET Admin. Les rôles sont
stockés dans une table de liaison compte ↔ rôle (§6.3bis), et le code ne les lit qu'à travers
des fonctions centrales (`isAdmin`, `isProf`..., voir §6.3bis). Deux règles de cumul :
- **Owner implique Admin** : un Owner a toujours aussi le rôle Admin ;
- ~~**Élève ne se cumule jamais avec Professeur**~~ *(remplacé le 2026-10-18 : une personne =
  une fiche, tous les rôles se cumulent, voir `spec/core.md` §4)*. Un élève peut en revanche
  être promu Admin, voire Owner, mais ses droits d'admin ne sont actifs qu'avec le code
  d'accès Admin de l'école (§2.4, « Élève-admin »).

Il n'y a pas de rôle "Parent" séparé — un élève est lui-même un compte, avec ses propres
champs (voir §6), qu'il soit mineur ou majeur.

**Profils familiaux façon Netflix** : au sein d'une même école, les comptes (admin, professeur,
élève) qui partagent un même email sont automatiquement regroupés en une même **famille**.
Toute personne connectée peut, via un menu déroulant, **basculer sans reconnexion** vers un
autre profil rattaché à **l'email avec lequel elle s'est connectée** — ex. un parent-admin qui
bascule vers le profil de son fils élève, ou entre deux enfants d'une même fratrie. Une famille
peut mélanger les rôles (ex. un parent Admin + ses deux enfants Élèves).

**Plusieurs emails par fiche** *(décision utilisateur du 2026-10-16, pas encore implémenté)* :
une fiche peut porter **plusieurs emails**, tous équivalents (aucun ordre, pas d'email
« principal »). Cas réel : Margot Béraud et sa sœur Lison ont été saisies avec l'email de leur
père (qui n'a pas de fiche), puis Margot a donné le sien. Résultat :

| Fiche | Emails |
|---|---|
| Margot | email du père, email de Margot |
| Lison | email du père (et le sien si elle en donne un) |

- **Famille** : toutes les fiches reliées par au moins un email commun, de proche en proche
  (ici Margot et Lison, grâce à l'email du père). C'est ce que voit l'admin ;
- **Connexion** : chaque email garde son propre mot de passe (§2.2). Margot se connecte avec
  son email et son mot de passe ; le père avec les siens ;
- **Sélecteur de profil** : il montre les fiches rattachées à **l'email connecté**, pas toute la
  famille. Connectée avec son email, Margot ne voit que sa fiche ; connecté avec l'email du
  père, on voit Margot et Lison et on bascule de l'une à l'autre. Ainsi deux sœurs n'entrent
  pas dans la fiche de l'autre avec leur propre mot de passe ;
- **Mails envoyés par l'appli** (relances de messagerie, etc.) : à **toutes** les adresses de
  la fiche. Les invitations restent une par adresse (§2.2).

*À reprendre dans AppBase* : cette notion (personne, emails de connexion, famille, bascule de
profil) est générique ; elle est spécifiée ici parce qu'AppBase n'existe pas encore.

### 2.2 Connexion par mot de passe *(spécifié le 2026-10-01, serveur implémenté le 2026-10-01)*

**Décision utilisateur du 2026-10-01** : les codes d'accès partagés par rôle et par école
(`ADMIN2026`, `ELEVE2026`...) sont **abandonnés**, jugés trop simples par le client. Chaque
personne a désormais un **vrai mot de passe**, qu'elle définit elle-même à partir d'une
invitation reçue par email. Pas de double authentification dans Contretemps : elle viendra
avec AppBase, quand AppBase généralisera Contretemps (option dans Profil).

Choix confirmés par l'utilisateur le 2026-10-01 : mot de passe **par email**, invitation **par
bouton**, coupure des codes **en une fois**, mot de passe **redemandé** en cas de montée en
privilège, session de **30 jours** prolongée à chaque usage.

#### Serveur injoignable (Seb, 20/11/2026)

Constat : parfois « 0 élève », ou l'appli semble ne plus joindre le serveur, et il faut la relancer.
Cause : chaque liste n'était demandée qu'une fois à l'ouverture, sans nouvel essai, et une
ouverture sans réseau (téléphone qui se réveille, mise en ligne en cours) effaçait la session.
- Une lecture qui échoue (élèves, profs, cours, groupes, admins, reprise de session) est refaite
  toute seule, de plus en plus espacée, pendant un peu plus de 3 minutes (`utils/reessayer.js`) : une
  mise en ligne coupe le serveur plus longtemps que les 17 s du début (« Élèves (0) » le 21/11 à
  1 h 10, pendant la mise en ligne de la #436). Aucun écran ne change.
- Les adhérents HelloAsso (saison imposée, ils font le nombre « Élèves (n) ») sont relus de la même
  façon ; un serveur injoignable n'est plus confondu avec « module éteint ».
- Retour dans l'appli après plus de 30 s, ou réseau revenu : tout est relu, comme à l'ouverture.
- La session mémorisée n'est effacée que sur un refus du serveur (401, 403, 404), jamais sur une
  panne ou une absence de réponse.
- **Mise en ligne en cours** (Seb, 21/11/2026) : une demande sans réponse ou en erreur serveur fait
  vérifier `/health` ; s'il ne répond pas non plus, un bandeau en haut dit « Mise à jour en cours, ça
  revient dans une minute » (au lieu d'écrans vides), `/health` est relu toutes les 3 s, et au retour
  l'appli se recharge seule (sans recharger si une saisie est en cours : les listes sont relues).
  Téléphone hors réseau : pas de bandeau.
- **Ligne d'attente** (Seb, 2/12/2026, maquette https://claude.ai/artifact/L54MbtQLvznGT7TUcSWNVc) :
  une lecture du serveur qui tarde fait apparaître sous le bandeau du haut, après 1 s, « Chargement… »
  (petite roue) ; une lecture restée sans réponse et toujours rien au bout de 5 s : « Pas de réseau,
  nouvel essai… » (les relances tournent en fond). Rien la première seconde. Admin : « Élèves » sans
  nombre (un petit gris) tant que la liste n'est pas arrivée, jamais « 0 ».
- **Mise en ligne sans coupure** (Seb, 21/11/2026) : le Caddy du conteneur frontend fait attendre les
  demandes `/api` jusqu'à 90 s pendant que le backend redémarre (`lb_try_duration`), au lieu de
  répondre en erreur. Le bandeau ci-dessus ne reste que pour une coupure plus longue.
- **Journal de l'appli** : chaque demande sans réponse, en erreur serveur (5xx) ou refusée (401),
  et une liste de 0 élève reçue, sont notées sur le téléphone (50 au plus), puis envoyées au serveur
  dès qu'une demande repasse (`POST /journal/appli`, fichier `journal-appli.log` à côté de la
  base). Lecture : action « Maintenance du VPS » › « Lire le journal de l'appli » (DEPLOY.md §6).

#### Écran de connexion

Même écran qu'avant, une seule page pour **toutes les écoles** :
- **« Nom Prénom ou Email »** : inchangé ;
- **« Mot de passe »** (remplace « Code d'accès ») : vide par défaut, œil pour l'afficher ;
- bouton **Se connecter** ;
- lien **« Mot de passe oublié ? »** (remplace « Code oublié ? »), voir plus bas ;
- lien **« Nouvelle école ? »** : conservé (§2.3).

**Recherche dans toutes les écoles** : le nom prénom (ou l'email) saisi est cherché sans tenir
compte des majuscules ni des accents, **dans toutes les écoles** (et non plus dans la seule
première école du serveur). Le serveur ne garde que les comptes dont le mot de passe est bon.
- un seul compte trouvé : connexion directe ;
- plusieurs écoles possibles (cas rare, ex. la même personne inscrite dans deux écoles) : une
  petite fenêtre **« Choisissez votre école »** s'ouvre. Elle n'apparaît que dans ce cas ;
- plusieurs profils d'une même école à cet email (une famille connectée par son email) :
  on arrive sur le profil de **plus haut rang**, puis le plus ancien (décision utilisateur du
  2026-10-01). Par son nom et son prénom, chacun arrive sur sa propre fiche.

Les autres règles restent : seuls les comptes de la **saison courante** peuvent se connecter
(§2.6), plusieurs appareils peuvent être connectés en même temps, déconnexion depuis
l'onglet **Profil**. Le Superuser utilise le même écran (§2.5).

#### Où vit le mot de passe : un par adresse email

Le mot de passe appartient à une **adresse email** (table `acces_emails`, §6.3ter), pas à un
compte :
- avec une connexion par nom prénom, le serveur trouve le compte, puis ses emails, puis vérifie
  le mot de passe saisi contre **chacun** de ses emails : celui qui correspond devient l'email
  connecté (et fixe les profils du sélecteur, §2.1) ;
- les profils qui partagent un email (§2.1) partagent donc le mot de passe de cet email. Une
  fiche à plusieurs emails a un mot de passe par email ;
- le mot de passe survit à la recopie des comptes à chaque saison (§2.6), sans rien recopier ;
- un compte **sans email** ne peut pas se connecter. Pour un enfant, l'email d'un parent suffit
  (il rejoint alors la famille) ;
- stocké **haché** (scrypt, `securite/mots_de_passe.py`, comme le Superuser), jamais en clair ;
  au moins 8 caractères, sans autre règle ;
- **essais limités** : après 5 mots de passe faux, cet email est bloqué 15 minutes
  (`securite/limiteur.py`), avec un message qui ne révèle pas si le compte existe.

#### Vraie session : un jeton signé

Jusqu'ici, le serveur croyait sur parole l'en-tête `X-Compte-Id` envoyé par l'appli (§2.4,
§8) : un mot de passe ne protégerait rien. Désormais :
- à la connexion, le serveur délivre un **jeton signé** (`securite/jetons.py`, portée
  « standard ») qui désigne l'adresse email connectée ;
- l'appli le garde sur l'appareil (`frontend/src/api/session.js`) et l'envoie à chaque requête ;
- le serveur vérifie à chaque requête le jeton, **et** que le profil actif (`X-Compte-Id`)
  appartient bien à cet email. Un `X-Compte-Id` seul ne donne plus aucun droit ;
- durée : **30 jours, prolongés à chaque usage**, pour ne pas se reconnecter sans cesse sur
  mobile. Le Superuser garde ses 12 heures (§2.5) ;
- changer son mot de passe ou se déconnecter efface le jeton de l'appareil. **Changer de mot
  de passe déconnecte aussi tous les autres appareils** (décision utilisateur du 2026-10-01) :
  le jeton porte une empreinte du mot de passe, qui ne correspond plus ; l'appareil qui fait
  le changement reçoit un jeton neuf ;
- le jeton porte le **rang** du profil avec lequel la session a été ouverte : c'est ce qui
  permet au serveur d'exiger le mot de passe pour une montée en privilège (voir « Familles,
  rôles et bascule de profil ») ;
- **toutes les routes exigent une session**, sauf une courte liste publique
  (`comptes/rbac.py` : `ROUTES_PUBLIQUES`) : connexion, liens reçus par mail, « Mot de passe
  oublié ? », parcours public d'inscription d'un élève, liste des écoles (nom et code postal)
  et des cours qu'il utilise. Un test parcourt toutes les routes pour le garantir ;
- le flux temps réel de la messagerie reçoit le jeton dans son adresse (un `EventSource` ne
  sait pas envoyer d'en-tête) ; les fichiers vidéo restent lisibles par leur adresse, qui
  contient un nom impossible à deviner.

#### Invitation

1. **L'école saisit la personne** avec son email (à la main, ou par l'import Excel §6.4bis).
2. **Un admin l'invite**, par un bouton, jamais automatiquement (pour ne pas envoyer des
   dizaines de mails par accident pendant un import) : colonne **« Inviter »** dans Admin >
   Élèves (§5.1.2), à côté d'une colonne **Statut** qui suit chaque étape (voir « Suivi de
   l'invitation » ci-dessous). Même bouton pour les professeurs et les administrateurs.
3. **Un seul mail par adresse**, même si elle porte plusieurs profils : « L'école Contretemps
   vous invite sur l'application. Profils : Léa, Tom. [Créer mon mot de passe] ».
4. **Le lien** : `https://<adresse-de-l-ecole>.contretemps.silvaplana.cloud/activer?jeton=…`
   (adresse web propre à chaque école, §2.7 ; avant cette décision du 2026-10-15 :
   `https://silvaplana.cloud/contretemps/activer?jeton=…`), à usage unique,
   valable **15 jours** (décision du 2026-10-02), personnel et à usage unique, stocké haché en base (§6.3ter). Un admin peut le renvoyer, ce qui
   annule le précédent.
5. **Le clic** ouvre directement l'appli Android si elle est installée (lien profond, voir
   plus bas). Sinon, la même page s'ouvre dans le navigateur (c'est la même appli web), et
   propose ensuite d'installer l'appli (écran d'installation existant).
6. **Écran « Créer mon mot de passe »** : email affiché (non modifiable), prénoms des profils,
   mot de passe saisi deux fois, œil pour l'afficher.
7. À la validation, la personne est **connectée directement**, sans retaper son mot de passe,
   avec la proposition de notifications habituelle.

#### Suivi de l'invitation *(demande utilisateur du 2026-10-01)*

La colonne **Statut** d'Admin > Élèves affiche la dernière étape atteinte, avec sa date :

| Statut | Quand l'appli l'enregistre |
|---|---|
| *Pas d'email* | le compte n'a pas d'email : bouton « Inviter » grisé |
| *Pas invité* | email présent, aucune invitation envoyée |
| *Invité le 02/10* | l'admin a cliqué sur « Inviter » et le mail est parti |
| *Invitation consultée le 03/10* | la personne a **cliqué sur le lien** du mail : la page « Créer mon mot de passe » le signale au serveur à son ouverture |
| *Profil finalisé le 03/10* | la personne a créé son mot de passe |
| *Appli installée le 04/10* | l'installation passe par le parcours de l'appli elle-même (`frontend/src/api/installation.js`, écran d'installation après connexion), donc la personne est déjà connectée et l'appli prévient le serveur, voir ci-dessous |

Toutes les étapes sont déclarées au serveur par l'appli elle-même : l'admin n'a rien à
saisir. Le statut appartient à l'**adresse email** (§6.3ter) : tous les profils qui partagent
une adresse affichent le même statut pour elle. Une fiche à plusieurs emails affiche **une
ligne de statut par adresse**, chacune avec son bouton « Inviter » (§2.1, 2026-10-16). Le bouton « Inviter » reste disponible à chaque étape
pour renvoyer un lien (un nouveau lien annule le précédent).

**Comment l'appli sait qu'elle est installée** (le premier signal reçu fixe la date, les
suivants sont ignorés) :
- **Android avec Chrome, Chrome et Edge sur ordinateur** : le navigateur déclenche l'événement
  `appinstalled` à la fin de l'installation, que celle-ci parte de notre bouton
  (`installer()`, réponse `accepted`) ou du menu du navigateur. `ecouterInstallation()`
  l'écoute déjà : il suffit d'y ajouter l'envoi au serveur. C'est le cas le plus courant ;
- **iPhone, Safari sur Mac, Samsung Internet** : aucun événement d'installation n'existe.
  L'appli le signale à sa **première ouverture depuis l'icône** (`estInstallee()`, mode
  « standalone »), ce qui arrive juste après l'installation ;
- **appli Android native (Capacitor)**, si elle est un jour distribuée : signalé à la première
  ouverture.

**« Consultée » veut dire « lien cliqué », pas « mail ouvert ».** Savoir qu'un mail a été
ouvert demande une image espion, qui n'est pas fiable : Gmail et Apple Mail chargent les
images à l'avance (faux « ouvert »), et beaucoup de messageries les bloquent (faux « pas
ouvert »). Le clic sur le lien est, lui, toujours exact.

Envoi : par le relais SMTP de **Brevo** depuis le 2026-10-02 (`inscriptions/email_envoi.py`,
variables `SMTP_*`), avec l'adresse d'expédition `contretemps@silvaplana.cloud` (domaine
authentifié chez Brevo : lignes DKIM et DMARC dans le DNS) et les réponses dirigées vers
l'adresse de l'administrateur (`SMTP_REPLY_TO`). Avant, les mails partaient d'une adresse Gmail
personnelle et les invitations arrivaient en spam. Le mail existe en version texte et en version
mise en forme (bouton), avec un titre neutre (« Votre accès à l'application … ») et
« Bonjour Prénom Nom, ».

#### Mot de passe oublié

« Mot de passe oublié ? » demande le nom prénom ou l'email, puis affiche toujours le même
message (« Si ce compte existe, un lien vient d'être envoyé à son adresse ») pour ne pas
révéler qui est inscrit. **Toute personne dont l'email figure dans une école reçoit ce lien,
même si elle n'a jamais été invitée** (décision utilisateur du 2026-10-01) : elle prouve
qu'elle contrôle l'adresse, comme avec une invitation. C'est aussi ce qui permet aux admins
de créer leur mot de passe le jour de la coupure. Le lien est valable **1 heure**, à usage unique, et mène à l'écran
« Nouveau mot de passe », identique à « Créer mon mot de passe ». Demandes limitées dans le
temps, comme les essais de connexion. Un mot de passe peut aussi être changé depuis
**Profil** (ancien mot de passe redemandé).

Les routes `/auth/recuperation/*`, la question de récupération et le champ
`code_recuperation` disparaissent.

#### Lien profond Android (Capacitor)

- **App Links en https** (et non un schéma `contretemps://`, que les clients mail ne rendent
  pas cliquable) : `intent-filter` avec `autoVerify="true"` dans `AndroidManifest.xml` sur
  `https://silvaplana.cloud/contretemps/activer` et `/reinitialiser` ;
- fichier `https://silvaplana.cloud/.well-known/assetlinks.json`, servi par Caddy, avec
  l'empreinte de la clé de signature de l'APK. Il faut donc une **clé de signature stable**
  (pas la clé de debug). Sans vérification, le lien s'ouvre dans le navigateur, ce qui reste
  fonctionnel ;
- plugin `@capacitor/app` et son écouteur `appUrlOpen`, qui ouvre l'écran voulu ;
- iOS (Universal Links) se fera de la même façon le jour venu.

#### Familles, rôles et bascule de profil

- Une fois connectée, une personne a **tous les rôles** de son compte. Le cas particulier de
  l'élève-admin (droits d'admin seulement avec le code Admin, §2.4) disparaît.
- **Dernier écran retenu** (décision du 2026-10-02) : à la réouverture, l'appli revient sur le dernier onglet du bas affiché, et dans Admin sur le dernier sous-onglet. C'est retenu sur l'appareil, à côté du jeton de session (pas dedans : le jeton est signé par le serveur), et conservé même après une déconnexion ou une session expirée : à la reconnexion, l'appli rouvre sur ce même écran s'il est permis au profil, sinon sur les messages.
- La bascule de profil famille reste sans reconnexion, avec une seule règle : **une montée en
  privilège redemande le mot de passe**, selon la hiérarchie Élève < Professeur < Admin (un
  Owner compte comme Admin ; pour un compte à plusieurs rôles, son rôle le plus élevé compte).
  Exemple : un enfant sur le téléphone d'un parent admin. Limite connue : un membre de la
  famille qui connaît le mot de passe commun peut basculer. Un admin ou un professeur qui veut
  s'en protéger utilise son propre email.
- La bascule ne propose que les profils rattachés à l'**email connecté** (§2.1 « Plusieurs
  emails par fiche »). Le jeton désigne déjà cet email, et le serveur vérifie déjà que le profil
  actif lui appartient : la règle découle de là.

#### Transition

Coupure en une fois : au déploiement, un admin invite tout le monde depuis la colonne
« Inviter » d'Admin > Élèves (un bouton « Inviter tous les non-invités » en tête de colonne
évite de cliquer ligne par ligne), et les codes d'accès cessent de fonctionner. Les 3 colonnes
`code_acces_*` de la table des écoles (§6.1) sont supprimées.

![Écran de connexion](images/login.png)
*(capture à reprendre par Claude Code une fois l'écran adapté)*

### 2.3 Création d'une nouvelle école

Sur la page de connexion, un bouton **"Nouvelle école ?"** ouvre un formulaire de création :

- Nom de l'école
- Code postal — **obligatoire** : sert à distinguer deux écoles portant le même nom (ex. deux
  "Contretemps" dans des villes différentes), voir §6.1
- Nom, prénom et email du premier administrateur

**Réservé au Super User** (décision utilisateur du 2026-10-01) : le lien « Nouvelle école ? »
disparaît de l'écran de connexion public, la création se fait depuis l'écran « Choisir une
école » du Super User (§2.5), qui saisit le premier administrateur puis l'invite.

Plus de codes d'accès ni de code de récupération (décision du 2026-10-01, §2.2). La validation
du formulaire crée l'école **et** le compte du premier administrateur en une seule opération,
puis lui envoie une **invitation** par email pour créer son mot de passe (§2.2). Branché le
28 octobre 2026 (Seb) : le formulaire enchaîne la création de l'école, celle de l'administrateur
principal et l'invitation, puis ouvre l'école sur **Admin › École**, avec un mot d'accueil qui
dit où en est l'invitation et invite à renseigner les premières informations (coordonnées…),
fermé par « Compris ». Si l'administrateur ou l'invitation échoue, l'école existe déjà et le mot
d'accueil dit quoi refaire. Le Super User voit aussi « Ajouter un administrateur » dans
Admin › École (avant, seul un Owner le voyait : personne ne pouvait compléter une école neuve).
**Ce premier administrateur est aussi l'Owner de l'école** (voir §2.4).

### 2.4 Gestion multi-admin — Owners et professeurs-admins *(spécifié le 2026-09-21, pas encore implémenté)*

Jusqu'ici, tous les admins d'une école étaient égaux en droits (§2.3 : "tout admin peut
modifier [les codes d'accès] par la suite, pas seulement le créateur") et rien ne permettait
de gérer la LISTE des administrateurs depuis l'appli (§8 : "absence de gestion multi-admin").
Cette section introduit deux notions : l'**Owner**, seul habilité à administrer cette liste, et
le **professeur-admin**, un professeur qui a aussi les droits admin.

#### Owner

**À l'écran, un Owner s'appelle « Administrateur principal »** (décision utilisateur du
2026-09-21) : Profil, tableau des administrateurs, modale, messages d'erreur. « Owner » reste
le nom technique (rôle `owner` dans le code et la base) utilisé dans cette spec. Le Super User
(§2.5), lui, est au-dessus de toutes les écoles.

- **Le premier administrateur créé pour une école en devient automatiquement Owner.** Pour
  les écoles qui existent déjà, la migration désigne Owner le plus ancien admin de chaque école.
- **Plusieurs Owners par école sont possibles.** Un Owner peut donner ou retirer la qualité
  d'Owner à n'importe quel autre administrateur de l'école, admin "pur" comme professeur-admin.
- **Il reste toujours au moins un Owner par école** : le serveur refuse toute opération qui
  laisserait l'école sans Owner (retrait du statut, suppression, retrait des droits admin).
- **Un Owner n'agit jamais sur sa propre ligne** : il ne peut ni se retirer le statut d'Owner,
  ni se retirer les droits admin, ni se supprimer. Un autre Owner peut le faire. Ça évite qu'un
  Owner se verrouille dehors par accident.
- Owner est un rôle qui s'ajoute toujours au rôle Admin (§2.1, §6.3bis). Il ne donne que la
  gestion des administrateurs : pour tout le reste de l'appli (§3), un Owner est un admin
  ordinaire.

#### Professeur-admin

**Un professeur peut être admin sans perdre son rôle de professeur.** Plutôt que de créer un
compte séparé, un Owner accorde les droits admin à un compte Professeur existant. Ce compte
reste un professeur partout ailleurs (assignable à un cours, visible dans Admin > Profs,
comptage d'heures §5.7...) ; il gagne en plus l'accès à l'onglet Admin et les droits qui vont
avec. Techniquement, son compte a **deux rôles** : `professeur` et `admin` (§6.3bis). Le
promouvoir ajoute le rôle `admin`, sans toucher au rôle `professeur`. Un élève peut aussi
être promu, avec une règle de connexion plus stricte (voir « Élève-admin » ci-dessous).

**Connexion d'un professeur-admin** (mise à jour du 2026-10-01) : avec son email et son mot
de passe, comme tout le monde (§2.2). Il voit directement l'onglet Admin. La limite des codes
partagés (quiconque connaissait le code professeur obtenait ses droits) disparaît avec eux.

#### Élève-admin

**Un Owner peut aussi promouvoir un élève** administrateur, Owner compris (décision utilisateur
du 2026-09-21). Comme pour un professeur, son compte garde le rôle `eleve` et gagne `admin`
(et `owner` s'il est principal) ; son nom, son prénom et son email restent gérés depuis
Admin > Élèves.

**Ses droits d'admin** (mise à jour du 2026-10-01) : avec les codes d'accès, ils n'étaient
actifs qu'avec le code Admin, car le code Élève était connu de toutes les familles (jeton signé
de portée "admin"). Avec un mot de passe personnel (§2.2), cette règle disparaît : connecté, il
a tous ses rôles, comme les autres comptes. Seule la bascule vers son profil depuis un profil
de rang inférieur redemande le mot de passe (§2.2).
- le retirer des administrateurs lui laisse son compte d'élève ; le supprimer depuis Admin >
  Élèves est refusé s'il est le dernier Owner de l'école.

#### Tableau des administrateurs

Dans Admin > École, **au-dessus** du bouton "Usage vidéo". Visible par **tous les admins** de
l'école, Owners ou non, professeurs-admins compris. Une ligne par administrateur, admins "purs"
et professeurs-admins confondus. Colonnes : **Nom, Prénom, Email, Owner** (oui/non). L'
état de son accès (même statut qu'Admin > Élèves, §2.2) est affiché, avec le bouton « Inviter » (§2.2).

#### Droits réservés aux Owners

- **"Créer nouvel administrateur"** dans le menu ⋮ d'Admin > École (même menu que "Programmer
  sauvegarde École", voir `frontend/src/screens/admin/SauvegardeEcoleMenu.jsx`). La modale
  propose deux façons de créer un admin :
  1. **Nouveau compte admin** : nom, prénom, email. Crée un compte avec le seul rôle `admin`,
     comme le tout premier admin de l'école (§2.3), et lui envoie une invitation (§2.2).
  2. **Professeur existant promu admin** : choix d'un professeur de l'école dans une liste. Nom,
     prénom et email sont déjà ceux du professeur, rien à ressaisir. Ajoute seulement le rôle
     `admin` à son compte.

  Dans les deux cas, une case "Owner" permet de créer directement un Owner (ajoute aussi le
  rôle `owner`).
- **Crayon (modifier)** sur chaque ligne sauf la sienne :
  - admin "pur" : nom, prénom et email modifiables ;
  - professeur-admin : nom, prénom et email se modifient depuis Admin > Profs (même compte, pas
    de duplication) ;
  - dans les deux cas : case "Owner" pour ajouter ou retirer le rôle `owner` (retrait refusé
    si c'est le dernier Owner de l'école).
- **Poubelle (supprimer)** sur chaque ligne sauf la sienne, **avec confirmation** :
  - **admin "pur"** (compte dont le seul rôle est `admin`, plus éventuellement `owner`) :
    supprime le compte, ses rôles et tout ce qui n'a de sens que pour lui (accès,
    appartenance aux conversations, abonnements aux notifications). **L'historique est
    conservé** (décision utilisateur du 2026-09-21, même règle que pour les élèves) : ses
    messages restent dans les conversations, affichés comme venant d'un "Compte supprimé"
    (et non "Ancien administrateur" : une fois le compte supprimé, plus rien ne dit que
    c'était un admin, et un élève supprimé laisse lui aussi ses messages), et les vidéos
    qu'il a mises en ligne restent disponibles ;
  - **professeur-admin** : ne supprime **ni le compte ni le professeur**. Retire seulement ses
    rôles `admin` et `owner` : le compte ne garde que le rôle `professeur` et redevient un
    professeur ordinaire, toujours assigné à ses cours ;
  - refusé dans les deux cas s'il s'agit du dernier Owner de l'école.
- Un admin non-Owner ne voit pas "Créer nouvel administrateur" dans le menu ⋮. Sur le tableau,
  il voit les mêmes lignes, sans crayon ni poubelle.

#### RBAC centralisé : `requireAdmin` / `requireOwner`

Les droits sont vérifiés **côté serveur**, par deux méthodes centralisées. Il n'y a qu'une
seule implémentation de "qui a le droit de faire quoi", pas une lecture des rôles recopiée
dans chaque route. Elles s'appuient sur les fonctions `isAdmin` / `isOwner` (§6.3bis) :

- **`requireAdmin`** : l'appelant a le rôle `admin` dans l'école concernée (`isAdmin`), qu'il
  soit admin "pur" ou professeur-admin. Appliqué à **toutes les routes de l'onglet Admin**
  (décision utilisateur du 2026-09-21), existantes comprises : élèves, professeurs, cours,
  conversations, paramètres de l'école, import Excel, sauvegarde, usage vidéo.
- **`requireOwner`** : l'appelant a le rôle `owner` dans l'école concernée (`isOwner`). Appliqué à
  la gestion des administrateurs : créer, modifier (dont le statut d'Owner), supprimer.
- La **lecture** du tableau des administrateurs relève de `requireAdmin`.
- Les règles "au moins un Owner" et "jamais sur sa propre ligne" sont appliquées par le
  serveur, pas seulement masquées dans l'IHM.

Chaque appel concerné transmet l'identifiant du compte appelant (le profil actif, voir
`frontend/src/api/session.js`), que ces méthodes vérifient. **Limite assumée** : ce backend n'a
toujours aucune notion de session ni de token (§8). *Elle sera levée par le jeton de session
spécifié au §2.2 (2026-10-01).* Ces vérifications empêchent les
erreurs et les contournements de l'IHM, par exemple un profil non-admin qui appellerait
directement une route Admin. Elles n'empêchent pas une attaque délibérée avec un accès direct à
l'API. C'est cohérent avec le modèle de confiance actuel de l'appli, pas un renforcement de
sécurité au sens strict.


### 2.5 Superuser — propriétaire de l'application *(spécifié et implémenté le 2026-09-21)*

Le **Superuser** est le propriétaire de l'application. Contrairement aux quatre autres rôles, qui
valent à l'intérieur d'une école, il est **au-dessus des écoles** et peut intervenir dans
toutes.

**Nature du compte**
- Un compte **sans école** (`ecole_id` vide, pas de famille) avec le seul rôle `superuser`
  (§6.3bis). Ce rôle ne se cumule avec aucun autre.
- **Création uniquement par une commande lancée sur le serveur**, jamais depuis l'appli :
  personne ne peut s'attribuer ce rôle par l'interface, pas même un Owner. Même chose pour le
  modifier (mot de passe) ou le supprimer.
- **Invisible pour les écoles** : absent du tableau des administrateurs (§2.4), des listes
  d'élèves et de professeurs, de la messagerie (il n'y écrit pas, n'y apparaît pas comme
  membre). Il n'est jamais compté comme "le dernier
  Owner" d'une école.

**Droits**
- **Tous les droits, dans toutes les écoles** : `requireAdmin` et `requireOwner` (§2.4) le
  laissent toujours passer, quelle que soit l'école concernée.
- **Seul à pouvoir créer ou supprimer une école** depuis cet accès, et à pouvoir **dépanner une
  école** : nommer un Owner, en retirer un, y compris le dernier (il reste alors lui-même la
  seule personne capable d'en renommer un).
- Après connexion, un **sélecteur d'école** lui permet de choisir l'école où il intervient ;
  il y voit l'appli comme un Owner de cette école.
- **Pas de journal** de ses actions pour l'instant (décision utilisateur du 2026-09-21) : il
  est seul à avoir ce rôle. À ajouter si d'autres personnes l'obtiennent un jour.

**Connexion : une vraie authentification, pour lui seul** (décision utilisateur du 2026-09-21)

Avec le modèle de confiance actuel (§2.4, §8), c'est le navigateur qui annonce au serveur "je
suis le compte n° X", et le serveur le croit. Acceptable pour un admin d'école, **pas pour un
compte qui a tous les droits sur toutes les écoles** : n'importe qui pourrait envoyer le
numéro de ce compte à l'API. Le Superuser a donc sa propre connexion, sécurisée :
- **même écran et mêmes champs que tout le monde** (décision utilisateur du 2026-09-21) : son
  identifiant dans "Nom Prénom ou Email", et son **mot de passe personnel** dans le champ "Mot
  de passe" (avec §2.2, tout le monde a désormais un mot de passe personnel). Aucun lien ni mention ne signale qu'un accès propriétaire
  existe ;
- il se connecte **comme tout le monde** (§2.2) : son identifiant et le mot de passe de son
  adresse email. S'il est seul à porter ce nom ou cet email, il arrive directement sur le
  sélecteur d'école. **Si son email sert aussi à un compte d'école**, il n'y a qu'un seul mot
  de passe pour cet email (mise à jour du 2026-10-01, à la place des deux mots de passe
  d'avant) : la fenêtre « Choisissez votre école » propose alors l'école **et** l'accès
  Super User (« Toutes les écoles ») ;
- mot de passe **stocké haché** dans `acces_emails` (§6.3ter), sur la ligne de son email,
  jamais en clair ;
- **essais limités** : après 5 mots de passe faux, les tentatives de connexion Superuser sont
  bloquées 15 minutes. Ce mot de passe est la seule barrière devant tous les droits, il ne doit
  pas pouvoir être deviné en boucle ;
- à la connexion, le serveur délivre un **jeton signé valable 12 heures** (décision
  utilisateur du 2026-09-21), que le navigateur renvoie à chaque requête. Passé ce délai, le
  mot de passe est redemandé ;
- **les droits de Superuser ne sont accordés que sur présentation d'un jeton valide**, vérifié
  par le serveur à chaque requête. Un `compte_id` de Superuser envoyé par le navigateur sans
  jeton valide ne donne **aucun** droit.

Le même mécanisme de jeton est étendu à tous les comptes par le §2.2 (2026-10-01), avec une
durée de 30 jours au lieu de 12 heures.

**Mise en œuvre**
- Création du compte, sur le serveur uniquement :
  `docker compose exec backend python -m app.creer_superuser`. Prénom, nom et email sont
  demandés ; le mot de passe est saisi au clavier, sans écho, deux fois (au moins 10
  caractères), jamais en paramètre de commande. Relancer la commande avec le même email change
  le mot de passe.
- Mot de passe haché avec scrypt (`backend/src/securite/mots_de_passe.py`), jeton signé
  HMAC-SHA256 (`securite/jetons.py`), essais limités en mémoire du processus
  (`securite/limiteur.py` : un redémarrage du backend remet les compteurs à zéro).
- Secret de signature des jetons : variable d'environnement `SECRET_JETONS` si elle existe,
  sinon un fichier `secret_jetons` généré au premier usage à côté de la base (en production :
  `/app/data`, volume persistant). Jamais dans le dépôt. Le changer déconnecte le Superuser.
- Un échec n'est compté contre le Superuser que si la connexion d'école avec le même
  identifiant échoue AUSSI : sinon, chaque connexion d'école avec son email compterait comme
  un mot de passe faux. Pendant un blocage, la connexion d'école reste possible ; le message
  d'erreur est le même dans tous les cas (rien ne révèle l'existence du compte).
- Après connexion : écran "Choisir une école" (avec "Créer une école"), puis l'appli comme un
  Owner de l'école choisie. L'école est retenue sur l'appareil ; "Changer d'école" dans
  Profil. Dans une école toute neuve, le premier administrateur créé en devient l'Owner.
- Le Superuser peut retirer le dernier Owner d'une école (dépannage), interdit à tous les
  autres. `GET /comptes/{id}` ne renvoie son compte qu'à lui-même, avec son jeton.

**Pas encore fait** : supprimer une école (aucune route, action destructrice à spécifier
avant) ; déconnexion automatique pendant l'utilisation quand le jeton expire (aujourd'hui,
les actions échouent jusqu'au prochain rechargement, qui ramène à l'écran de connexion).

### 2.6 Saisons *(spécifié le 2026-09-23, pas encore implémenté)*

Une **saison** est une année d'activité d'une école : un **nom** (ex. `2026-2027`), une **date
de début** et une **date de fin**. Chaque école a ses propres saisons.

**Tout est par saison, sauf l'école** (décisions utilisateur du 2026-09-23). Seule l'école
est permanente : nom, code postal (et, hors école, les mots de passe : `acces_emails`,
§6.3ter, valables toutes saisons). Tout le reste appartient à une saison :
- les **comptes** (élèves, professeurs, **admins compris**) : une personne présente sur deux
  saisons a **une fiche par saison**, avec ses rôles (cumulables, §2.1) propres à chaque
  saison. Il y a beaucoup de rotation d'une année à l'autre, et une fiche peut changer
  (adresse, cours, paiement) sans toucher à l'historique ;
- les **cours**, et tout ce qui en dépend : présences, chorégraphies, vidéos ;
- la **messagerie** : conversations et messages, **messages privés compris**. Tout repart à
  zéro à chaque saison ;
- les **inscriptions** (formulaire d'inscription) et les correspondances de colonnes de
  l'import Excel (§6.4bis), qui pointent vers des cours.

**Saison courante = celle qui commence le plus tard** (décision du 2026-10-28 ; avant : la
dernière créée, ce qui empêchait de créer une saison passée). Elle n'est **pas stockée** en
base. Les dates de chaque saison sont obligatoires et **deux saisons ne se chevauchent pas**.
Conséquences :
- créer une saison qui commence après la courante la rend **immédiatement courante** et fait
  passer la précédente en lecture seule. On ne prépare pas une saison à l'avance ;
- créer une saison qui commence **avant** la courante crée une **saison passée** (ex. remplir
  2025-2026 pour en faire le bilan) : la courante ne change pas, rien n'est recopié sauf la
  structure (fiche des élèves, groupes, tarifs), et elle est créée **ouverte aux
  modifications** ;
- **seule la saison courante est modifiable**, plus une ancienne saison **ouverte aux
  modifications** : l'**administrateur principal** ou le **Super User** l'ouvre et la referme
  (Admin > École, « Ouvrir aux modifications » / « Refermer la saison »). Tant qu'elle est
  ouverte, les admins y travaillent comme dans la courante (élèves, cours, notes de frais…),
  son nom et ses dates se modifient, et **aucun mail ni notification ne part** (on saisit le
  passé, personne n'est prévenu). Ses fiches ne se connectent toujours pas. Les tarifs d'une
  ancienne saison restent en lecture seule. Une phrase sous le bouton dit ce qu'il fait
  (Seb, 19 novembre 2026) : refermer = lecture seule, rien n'est effacé, ce n'est pas la
  clôture des comptes du Financier ;
- toutes les autres saisons sont en **lecture seule, partout** (aucun ajout, modification ou
  suppression, aucun message envoyé). **C'est le serveur qui l'impose** sur chaque écriture,
  sans faire confiance au navigateur.

**Saison affichée**
- C'est le **navigateur** qui sait quelle saison il affiche, et l'envoie au serveur avec ses
  requêtes. Par défaut : la saison courante.
- **Seuls les admins peuvent consulter une ancienne saison**, en la choisissant dans Admin >
  École (§5.1.1). Tous les autres voient **toujours la saison courante**, partout.
- **Une fois la saison affichée choisie, tous les affichages en tiennent compte, partout**
  (Admin, Présence, Chorégraphie, Vidéo, Messagerie, Profil) : on ne s'intéresse qu'à elle.
  Seule exception : le total toutes saisons de l'usage vidéo (§5.1.1). Une ancienne saison
  est en lecture seule, avec un rappel visible de la saison consultée (« ouverte aux
  modifications, aucun mail n'est envoyé » si elle est ouverte).

**Connexion** : seules les personnes **inscrites dans la saison courante** peuvent se
connecter (§2.2). La fiche d'une ancienne saison ne permet plus d'entrer dans l'appli. Le
Superuser (§2.5), sans école, n'est rattaché à aucune saison.

**Créer une nouvelle saison** (Admin > École, §5.1.1) : nom, date de début, date de fin, puis
des cases à cocher pour **dupliquer** des données de la saison courante vers la nouvelle :
- **admins et administrateur principal (Owner) : toujours recopiés automatiquement**, sans
  case à cocher, avec leurs rôles d'admin. Sans eux, plus personne ne pourrait administrer
  l'école. Un admin qui était aussi professeur ou élève n'est recopié qu'en admin si la case
  correspondante n'est pas cochée : il devient un admin pur, rien à signaler ;
- cases, **dans cet ordre** : **Professeurs**, puis **Cours**, puis **Élèves**. Chaque case
  n'est possible que si la précédente est cochée : on ne recopie pas des cours sans leurs
  professeurs, ni des élèves sans leurs cours ;
- les élèves dupliqués **gardent les mêmes cours** (les cours recopiés) ;
- case indépendante **Dossiers et fichiers de la saison (onglet Docs)** *(2026-10-15)* :
  recopie le contenu du dossier de la saison courante (Docs > Privé) dans celui de la
  nouvelle saison, sans la corbeille. Les copies repartent en Brouillon. « Accès restreint »
  et les partages suivent ; un partage avec un cours passe au cours recopié, et il est
  abandonné si le cours n'est pas recopié. Sans la case, le dossier de la nouvelle saison
  part vide. Dans Docs, les dossiers des saisons passées restent lisibles (lecture seule),
  regroupés sous « Saisons précédentes » (voir `spec/modules/documents.md` §4.7) ;
- ce qui est propre à une saison **repart à zéro** : paiement (statut, montants, commentaire),
  présences, chorégraphies, vidéos, conversations et messages. Recopier les conversations
  n'est pas prévu ;
- la saison peut ensuite se remplir comme d'habitude : ajout d'élèves à la main, import
  Excel, formulaire d'inscription.

**Éditer la saison courante** : **nom et dates seulement** (pas de duplication). Les
anciennes saisons ne sont pas modifiables.

**Supprimer une saison** (demande utilisateur du 2026-09-24) : **n'importe laquelle**, tant
qu'il en reste au moins une. Tout ce qui lui appartient disparaît, fichiers vidéo compris.
Supprimer la saison courante refait de la précédente la saison courante, de nouveau
modifiable, et seules ses fiches peuvent alors se connecter. La suppression n'est possible
qu'**après confirmation** : on choisit la saison, on lit ce qui sera supprimé, puis on retape
son nom. Une sauvegarde technique complète de l'école est écrite sur le serveur juste avant.

**Notifications** : aucun traitement particulier. La permission de notifier est un choix du
navigateur, indépendant des saisons, et l'appli réabonne déjà l'appareil en silence à chaque
connexion (`reabonnerSiAutorise`) : après la première connexion à la nouvelle saison, les
notifications arrivent sur la nouvelle fiche.

**Performance** : pas de ralentissement attendu. Les données sont filtrées par saison (champ
indexé), et les volumes restent petits (une école, quelques centaines de fiches par saison).
Les vidéos, seules données lourdes, ne sont jamais dupliquées.

**Migration des données existantes** : tout ce qui existe aujourd'hui devient la saison
**`2026-2027`** (du 2026-09-01 au 2027-08-31), renommable ensuite.

---

### 2.7 Adresse web par école *(décision utilisateur du 2026-10-15, pas encore implémenté)*

**Pourquoi.** Le nom et l'icône d'une appli installée (PWA) sont lus par le téléphone au moment
de l'installation, dans le *manifest* de l'adresse visitée, avant toute connexion. Tant que
toutes les écoles partagent l'adresse `silvaplana.cloud/contretemps/`, elles installent toutes
la même appli « Contretemps » avec le même logo. Pour que chaque école ait **son nom et son
logo sur l'écran d'accueil du téléphone**, il faut **une adresse par école**.

**Choix : un sous-domaine par école**, sous le nom de l'appli, lui-même sous le domaine déjà
possédé :

> `https://<adresse>.contretemps.silvaplana.cloud`   ex. `https://le-beausset.contretemps.silvaplana.cloud`

Options écartées : un chemin par école (`silvaplana.cloud/contretemps/e/<adresse>/`, plus
simple côté serveur mais toutes les écoles restent la même « origine » pour le navigateur, donc
sessions, abonnements push et installation mélangés) ; `<entreprise>.silvaplana.cloud` sans le
nom de l'appli (collisions de noms entre les applis hébergées sur silvaplana.cloud, et le
serveur ne saurait pas vers quelle appli aiguiller) ; un domaine dédié type `contretemps.app`
(le plus « pro », à envisager plus tard : la bascule ne change que la racine, rien d'autre).

**Attention au nom** : le produit s'appelle Contretemps **et** la première école aussi
(Le Beausset). L'adresse `contretemps.contretemps.silvaplana.cloud` est volontairement interdite
(nom réservé) ; pour cette école, l'adresse proposée est la ville : `le-beausset`.

#### L'adresse

- Champ **« Adresse web de l'appli »** de la section Personnalisation (§5.1.1), affiché
  `https://` **[à choisir]** `.contretemps.silvaplana.cloud`. Colonne `sous_domaine` de la
  table écoles (§6.1), **unique**, 3 à 40 caractères, lettres minuscules sans accent, chiffres
  et tirets (ni au début ni à la fin). La saisie est normalisée en direct (accents retirés,
  espaces → tirets, minuscules) et le serveur vérifie la disponibilité pendant la frappe :
  « Disponible » / « Déjà prise par une autre école » / « Ce nom est réservé », avec une
  proposition cliquable (`<adresse>-2`, ou la ville).
- **Noms réservés** : `www`, `api`, `admin`, `app`, `mail`, `contretemps`, et tout nom de
  moins de 3 caractères.
- **Proposée automatiquement** à la création de l'école (§2.3) à partir de son nom
  (`Danse Lyon 3e` → `danse-lyon-3e`). Si le nom normalisé est réservé ou déjà pris, on
  propose la ville (code postal → ville, ou saisie) puis `nom-ville`. L'école peut la changer
  dans le formulaire de création et plus tard dans Personnalisation.
- **Changer l'adresse est réservé aux Owners** (§2.4) : c'est la seule action de la section
  qui oblige les élèves à réinstaller l'appli. Un avertissement le dit avant d'enregistrer.
  L'ancienne adresse **redirige vers la nouvelle pendant 6 mois** (colonnes
  `ancien_sous_domaine`, `ancien_sous_domaine_jusqu_au`, §6.1) puis redevient libre. Les liens
  d'invitation et de mot de passe oublié encore valides continuent donc de marcher.
- **Migration** : l'école Contretemps existante reçoit `le-beausset` ; EcoleTest reçoit
  `ecoletest`. Toute école doit avoir une adresse (colonne obligatoire après migration).

#### Côté serveur : rien à relancer quand une école est créée

- **DNS** : une seule ligne `*.contretemps.silvaplana.cloud` (enregistrement A ou CNAME) vers
  le VPS. Tous les sous-domaines, y compris ceux qui n'existent pas encore, arrivent au
  serveur.
- **Caddy « gateway »** (hors de ce repo, voir DEPLOY.md) : un seul bloc
  `*.contretemps.silvaplana.cloud` qui route vers le conteneur frontend de Contretemps **sans
  retirer de préfixe** (l'appli est à la racine sur ces adresses), avec le **TLS à la demande**
  (`on_demand_tls` + `ask`) : à la première visite d'un sous-domaine, Caddy interroge
  `GET /api/ecoles/sous-domaine/<adresse>/existe` ; si le backend répond 200, Caddy obtient un
  certificat Let's Encrypt en quelques secondes et le garde ; sinon (404) il refuse la
  connexion, ce qui empêche la fabrication de certificats pour des adresses inventées. Pas de
  certificat wildcard (qui exigerait un accès API au DNS), pas de redémarrage.
- **L'ancienne adresse `silvaplana.cloud/contretemps/`** reste servie, comme **page générique**
  du produit : connexion « dans toutes les écoles » (§2.2), « Nouvelle école ? » (§2.3),
  Superuser (§2.5), et l'appli Android Capacitor qui la vise. Une personne qui s'y connecte
  est **renvoyée vers l'adresse de son école** après connexion (ou après le choix de l'école),
  avec son jeton, pour que la session vive sur la bonne origine. Le manifest de l'adresse
  générique garde le nom et le logo Contretemps par défaut.
- **Frontend** : Vite est construit **une seule fois** avec `base: '/'` pour les sous-domaines ;
  le build actuel en `/contretemps/` ne sert plus qu'à l'adresse générique (soit deux builds,
  soit, plus simple, l'adresse générique redirige vers `app.contretemps.silvaplana.cloud`, qui
  porte la page générique : **à trancher par Claude Code selon ce qui est le moins fragile** ;
  dans ce second cas `app` reste réservé pour cet usage). Le service worker (`sw.js`) est
  enregistré à la racine de chaque sous-domaine : une installation, un cache et des abonnements
  push **par école**, ce qui est voulu.

#### Réalisation (2026-10-15)

- Routes du serveur (préfixe `/api` vu du navigateur) : `GET /sous-domaines/existe?domain=…`
  (Caddy), `GET /sous-domaines/{adresse}/disponible`, `GET /par-host/personnalisation`,
  `/par-host/entete.html`, `/par-host/site.webmanifest`, `/par-host/icons/…`,
  `/par-host/favicon.png`, `/par-host/apple-touch-icon.png` ; admin :
  `GET|PATCH /ecoles/{id}/personnalisation`, `POST …/personnalisation/defaut`, images
  `POST …/personnalisation/images/{logo|nom}` puis `…/detourage`, `…/valider`, ou `DELETE`
  (brouillon) ; Owner : `PATCH /ecoles/{id}/sous-domaine`.
- Les liens des mails et la redirection après connexion vers l'adresse de l'école sont activés
  par la variable `ADRESSE_PAR_ECOLE=1`, posée seulement une fois les adresses d'école en
  service en HTTPS.
- Sans logo ni couleur de fond personnalisés, l'appli installée garde les icônes d'aujourd'hui.

#### Ce qui dépend de l'adresse de l'école

Sur un sous-domaine d'école, le backend identifie l'école par l'en-tête `Host` (ou le
sous-domaine passé par le frontend) **pour les routes publiques seulement** ; les routes
authentifiées continuent de déduire l'école du compte (§6.3). Routes publiques dépendantes :

- `GET /site.webmanifest` → **manifest généré** : `name` et `short_name` = **nom sous l'icône**
  (§5.1.1, par défaut le nom de l'école), `description` = slogan, `theme_color` et
  `background_color` = couleur de fond de l'école, `id`/`start_url`/`scope` = `/`, `icons` =
  les tailles générées depuis le logo de l'école (§5.1.1 : logo posé sur la couleur de fond,
  192 et 512 px + versions « maskable »). Servi avec `Cache-Control: no-cache`.
- `GET /icons/…`, `GET /favicon.png`, `GET /apple-touch-icon.png` → les images de l'école.
- `index.html` : `<title>`, `<meta name="apple-mobile-web-app-title">` et
  `<meta name="theme-color">` injectés par le serveur avec les valeurs de l'école (l'iPhone lit
  le nom dans cette balise, pas dans le manifest).
- **Connexion** sur un sous-domaine : la recherche du compte se fait **d'abord dans cette
  école** ; si le nom prénom n'y est pas, on cherche dans toutes les écoles (§2.2) et, si on le
  trouve ailleurs, on envoie la personne vers l'adresse de son école.
- **Mails** (invitation, mot de passe oublié) : les liens pointent vers l'adresse de l'école.
- `GET /api/ecoles/sous-domaine/<adresse>/existe` (pour Caddy) et
  `GET /api/ecoles/sous-domaine/<adresse>/disponible` (pour le formulaire).

**Limites connues, à écrire dans l'aide de la section** : sur iPhone, nom et icône sont figés
à l'installation (changer de logo demande de réinstaller l'appli) ; Android les met à jour
tout seul au bout de quelques jours. Les appareils où l'appli est déjà installée depuis
l'adresse générique gardent « Contretemps » jusqu'à une réinstallation depuis la nouvelle
adresse (le statut « appli installée » de §2.2 permet de voir qui est concerné).

---

## 3. Droits par rôle

Un compte qui cumule plusieurs rôles (§2.1) a **l'union de leurs droits** : un
professeur-admin a tout ce qu'a un professeur ET tout ce qu'a un admin.

| Fonctionnalité                                    | Admin | Professeur | Élève                              |
| ------------------------------------------------- | ----- | ---------- | ----------------------------------- |
| Onglet Admin (gestion élèves/profs/cours/conversations) | ✅ | ❌ (✅ si promu admin, voir §2.4) | ❌ |
| Gérer la liste des administrateurs (créer/modifier/supprimer un admin) | ✅ si Owner uniquement (§2.4) | ❌ (✅ si professeur-admin ET Owner, voir §2.4) | ❌ |
| Onglet Présence                                   | ✅     | ✅          | ❌                                   |
| Onglet Chorégraphie (consultation)                | ✅     | ✅          | ✅                                   |
| Ajout/suppression/modification Chorégraphie       | ✅     | ✅ (professeur du cours de la chorégraphie) | ❌     |
| Ajouter une vidéo dans une chorégraphie           | ✅     | ✅          | ✅                                   |
| Modifier / supprimer une vidéo                    | ✅     | ✅ (professeur du cours de la chorégraphie) | ❌ (✅ supprimer la sienne) |
| Messagerie (conversations, envoi mail)            | ✅     | ✅          | ✅                                   |
| Onglet Profil                                     | ✅     | ✅          | ✅                                   |
| Comptage d'heures (voir §5.7)                     | ✅ (tous les profs) | ✅ (soi-même uniquement) | ❌                       |
| Export du relevé d'heures (PDF/Excel/Drive)       | ✅     | ❌          | ❌                                   |

*Le détail fin des droits (ex. un prof peut-il agir sur un cours qui n'est pas le sien) reste
à préciser lors du développement.*

---

## 4. Navigation par rôle

- **Admin** : Admin · Présence · Chorégraphie · Messagerie · Profil. Accès à tous les cours de son école. Messagerie : toutes les conversations.
- **Professeur** : Présence · Chorégraphie · Messagerie · Profil. Accès aux cours où il est inscrit (sélecteur de cours). Messagerie : toutes les conversations où il est membre.
- **Élève** : Chorégraphie · Messagerie · Profil. Accès aux cours où il est inscrit (sauf Chorégraphie : toute l'école, voir §5.3). Messagerie : toutes les conversations où il est membre.

L'en-tête de chaque écran (hors Admin) affiche :

- **Zone gauche** : logo de l'école, et généralement le **sélecteur de cours** (cours actif + chevron, menu déroulant listant les cours accessibles)
- **Zone droite** : **sélecteur de profil famille**, affiché **uniquement si l'email connecté porte plus d'un profil** (avatar + chevron, menu déroulant permanent listant ces profils, §2.1) — invisible/absent sinon
- **Menu 3 points verticaux** : propose l'accès au **Profil** et la **Déconnexion**

---

## 5. Écrans

*Ordre suivant la navigation du rôle Admin (le plus complet) : Admin · Présence · Chorégraphie · Messagerie · Profil. L'onglet Vidéo a disparu le 2026-10-03 : les vidéos se gèrent dans les chorégraphies (§5.3).*

**⚠️ Toutes les captures d'écran ci-dessous datent de l'ancienne logique de rôles
(Admin/Professeur/Parent, mono-école) et sont à reprendre par Claude Code une fois l'IHM
adaptée.**

### 5.1 Admin *(Admin uniquement)*

Sous-onglets (sélecteur segmenté) : École, Élèves, Professeurs, Cours (Conversations retiré le
2026-10-19, voir §5.1.5). Si les
sous-onglets ne tiennent pas sur une seule ligne (écran étroit), **retour à la ligne
automatique** plutôt que défilement horizontal — tous les onglets restent visibles sans
interaction supplémentaire.

#### 5.1.1 École

Nom de l'école, code postal, **adresse**, **ville** et **numéro SIRET** (ajoutés le
2026-10-15, §6.1), modifiables par tout admin (plus de codes d'accès depuis le 2026-10-01,
§2.2). Ordre des champs : Nom de l'école, Adresse, Code postal, Ville, SIRET. Onglet le plus à
gauche du sélecteur segmenté.

**Bouton "Usage vidéo"** : ouvre un panneau d'information sur les vidéos de l'école (tous cours
confondus) — espace utilisé (Mo tant que ça reste sous 1 Go, Go au-delà) et durée totale
(secondes tant que ça reste sous la minute, minutes au-delà), puis les 10 vidéos les plus
lourdes par taille décroissante (titre, cours, chorégraphie liée si elle existe, taille, durée).
Icône poubelle par ligne pour supprimer une vidéo directement depuis ce panneau (confirmation
demandée) — supprime aussi le fichier et sa vignette, pas seulement l'entrée.
*Avec les saisons (§2.6)* : espace et durée affichés pour la **saison affichée** et pour le
**total toutes saisons** (seul chiffre qui sort de la saison affichée) ; la liste des 10 plus
lourdes porte sur la saison affichée.

**Section « Usage ressources et IA de la saison <nom> »** *(demande du 2026-10-15, remplace
« Usage vidéo »)* : même place, repliable. Trois rubriques :
- **Mémoire** : place occupée sur le disque par l'école (vidéos, documents d'inscription, et
  plus tard les images de personnalisation), et le total ;
- **IA** : coût cumulé, pour la saison affichée, des opérations d'IA, **par poste** (lecture des
  fiches d'inscription, détourage du logo…), avec le nombre d'opérations, le total de la saison
  et le total toutes saisons. Chaque opération est relevée dans la table `consommations_ia`
  (école, saison, poste, coût en dollars, date) ; une opération gratuite (détourage sur notre
  serveur) est relevée à 0 $ ;
- **Vidéos** : les chiffres et la liste des 10 plus lourdes, comme avant.

**Section "Saison 2026-2027"** *(spécifié le 2026-09-23, voir §2.6)* : repliable comme
"Usage vidéo", placée **après le code postal et avant "Administrateurs"**. Son titre
est « Saison » suivi du nom de la saison affichée, sans parenthèses (demande utilisateur du
2026-09-24). Elle contient :
- un **menu déroulant "Saison affichée"**, de la plus récente à la plus ancienne, pour
  consulter une ancienne saison (lecture seule dans toute l'appli, §2.6) ou revenir à la
  courante ;
- un bouton **"Créer nouvelle saison"** : ouvre un panneau avec nom, date de début, date de
  fin, et les cases de duplication **Professeurs → Cours → Élèves** (chacune possible
  seulement si la précédente est cochée). Un rappel indique que les admins sont toujours
  recopiés, et que la saison actuelle passera en lecture seule. Bouton **"Valider"** en bas ;
- un bouton **"Éditer saison courante"** : même panneau, avec seulement nom et dates, et
  **"Valider"** ;
- un bouton **"Supprimer une saison"** (seulement s'il y en a au moins deux) : panneau avec
  la saison à supprimer, ce qui sera supprimé, puis le nom de la saison à retaper avant que
  **"Supprimer définitivement"** ne soit utilisable.

**Section "Personnalisation de l'application"** *(demande utilisateur du 2026-10-15,
implémentée le même jour ; **depuis le 24 octobre 2026 (Seb), juste avant « Usage des ressources & IA »**,
qui devient le dernier volet d'Admin > École) ; **maquette validée par l'utilisateur le 2026-10-15 :
`spec/maquettes/personnalisation-ecole.html`**, à ouvrir dans un navigateur, tout y est
cliquable)* : repliable comme "Saison", placée **juste après "Saison"**. *Depuis le 24 octobre
2026 (Seb), elle a trois sous-parties repliables, dans cet ordre : « Apparence visuelle », tout ce qui suit ;
« Fonctionnalités », une case par module (`core.md` §9 bis.3) ; et en dernier « Vocabulaire »,
les mots que l'école affiche à la place de « École », « Élèves », « Profs » et « Cours »
(pour l'instant les noms des sous-onglets d'Admin ; sous chaque champ, où le mot s'affiche ;
vide = le mot par défaut ; « Revenir à l'apparence par défaut » n'y touche pas ; modifiable par
tout admin, comme l'apparence).* Tout admin de l'école
peut la modifier, sauf l'adresse web (Owners, §2.7). **Par défaut, tous les champs sont remplis
avec le logo, le nom, les couleurs et la police actuels de Contretemps** : une école qui ne
touche à rien garde l'apparence d'aujourd'hui. Deux aperçus en direct, légendés, sont affichés
au-dessus des champs :
1. **« Aperçu de la page de connexion »** : logo, nom, slogan, sur les couleurs et la police
   choisies ;
2. **« Aperçu de l'écran d'accueil du téléphone »** : une rangée d'icônes dont celle de
   l'appli, avec le logo de l'école posé sur sa couleur de fond et, dessous, le nom sous
   l'icône. Il montre à l'admin ce que donne l'installation de la PWA (§2.7).

Elle contient, dans cet ordre :
- **Adresse web de l'appli** : `https://` **[à choisir]** `.contretemps.silvaplana.cloud`, avec
  la vérification en direct, les propositions et l'avertissement de réinstallation décrits en
  §2.7. Aide : « Lettres minuscules, chiffres et tirets. C'est l'adresse mise dans les mails
  d'invitation. » ;
- **Nom sous l'icône du téléphone** (texte, 30 caractères au plus) : pré-rempli avec le nom de
  l'école ; c'est le `name`/`short_name` du manifest (§2.7). Un compteur prévient au-delà de
  12 caractères (« risque d'être coupé sur le téléphone »), sans bloquer ;
- **Logo** (image) : affiché en grand sur la page de connexion, en petit dans l'en-tête de
  l'appli, et sert d'icône de l'appli installée (§2.7). Par défaut, le logo actuel de
  Contretemps ;
- **Nom de l'école**, au choix :
  - *Texte* : le nom de l'école (§6.1), écrit dans la police de l'appli ;
  - *Image* : le nom dessiné, avec sa propre graphie ;
  - en *Texte*, une **police du nom** à part (demande du 2026-10-15) : « Comme l'appli » par
    défaut, ou une des polices de la liste, ou **Great Vibes**, l'écriture manuscrite du site et des
    documents de l'école (vérifié dans son PDF : Great Vibes pour le titre, Poppins pour le reste),
    réservée au nom car illisible pour des textes courants ;
- **Slogan** (texte, une ligne, 80 caractères au plus), à la place de « Gestion d'école de
  danse du cours au gala » , avec sa **police du slogan** (même liste que la police du nom, demande du 2026-10-15) ;
- **Couleurs** : *fond*, *texte* et *accent* (boutons, bandeaux, onglet actif : l'orange
  actuel). Un message prévient si le texte est peu lisible sur le fond (contraste trop
  faible), sans bloquer ;
  **fond sombre** *(12/11/2026, Alliance Sambo)* : si le fond choisi est foncé, cartes, tableaux,
  bordures, titres et textes discrets sont tirés du fond et du texte au lieu de la charte claire
  de Contretemps ; un accent clair (jaune, violet pâle) écrit ses boutons en foncé. Rien à cocher ;
  un fond clair garde la charte d'aujourd'hui à l'identique ;
- **Polices** *(précisé le 2026-10-15)* : en **listes déroulantes**, chacune suivie d'un exemple écrit dans la police choisie : **textes de l'appli**, **titres de l'appli** (par défaut comme les textes), **nom de l'école** et **slogan** (ces deux derniers peuvent aussi prendre Great Vibes). Par défaut, la police système, celle de l'appli depuis sa création. Choix parmi une **courte liste de polices hébergées sur le serveur** (pas de
  fichier libre, pour garder licences et lisibilité sous contrôle), présentées chacune par le
  nom de l'école écrit dans la police : *Système* (celle d'aujourd'hui, par défaut),
  Montserrat, Poppins, Prompt (celle des textes du site de l'école, ajoutée le 2026-10-15), Nunito, Josefin Sans, Playfair Display (fichiers woff2 dans
  `frontend/public/fonts/`, licence SIL OFL). La police choisie s'applique à toute l'appli
  (`--sans` dans `index.css`) ;
- un bouton **"Revenir à l'apparence par défaut"** (avec confirmation) : remet logo, nom en
  texte, slogan, couleurs et police par défaut ; **ne touche pas à l'adresse web**.

**Envoi d'une image** (logo ou nom en image) : PNG, JPG, WebP ou SVG, 5 Mo au plus. Le
serveur recadre les marges vides et redimensionne (512 px de côté au plus pour le logo). Le
**détourage est optionnel** (décision utilisateur du 2026-10-15), au choix dans une liste
**"Détourage : Aucun / Simple / Par IA"**, avec un **aperçu avant/après** sur damier avant de
valider :
- *Aucun* : l'image est gardée telle quelle. Choix par défaut quand l'image a déjà de la
  transparence (PNG détouré, SVG) ;
- *Simple* : le serveur retire le fond uni autour du dessin (couleur lue dans les coins, pixels
  proches de cette couleur et reliés au bord), avec Pillow, sans IA. Instantané, idéal pour un
  logo sur fond blanc ou uni ; ne convient pas à une photo. Choix par défaut sinon ;
- *Par IA* : modèle de détourage exécuté sur le serveur (`rembg`, environ 170 Mo, aucun
  service extérieur). Détoure n'importe quelle image, photo comprise, en quelques secondes,
  mais peut effacer une partie claire à l'intérieur du dessin : d'où l'aperçu.

L'original est conservé, pour pouvoir changer de détourage sans renvoyer l'image. **Les images validées sont gardées** (demande du 2026-10-15) : sous le logo et sous le nom en image, les précédentes s'affichent en vignettes ; un clic en remet une en place, une poubelle supprime celles dont on ne veut plus (jamais celle en place). « Revenir à l'apparence par défaut » ne les efface pas, et remet le logo Contretemps, **toujours proposé en dernière vignette** des logos (jamais supprimable). Ordre du volet *(2026-10-15)* : … slogan, **polices** (titres, puis textes), **couleurs** en dernier. Pour
l'**icône de l'appli installée**, le serveur pose le logo sur la couleur de fond (Android et
iPhone affichent mal une icône transparente) et génère les tailles demandées (192 et 512 px,
plus une version « maskable » avec marge).

#### 5.1.2 Élèves

Tableau en **lecture seule** *(depuis le 2026-10-15 ; il était modifiable case par case)* — voir
la liste complète des champs en §6.4, plus une colonne **Âge** juste après **Date de naissance**
(calculée à la volée). Un clic sur une ligne ouvre la **fiche de l'élève**, en lecture ; le bouton
**Modifier** rend ses champs modifiables (prénom et nom séparés, date de naissance, coordonnées,
cours, paiement, contacts, santé, commentaire) ; **Valider** enregistre tout d'un coup,
**Annuler** revient à la fiche sans rien changer. L'appui long sur une case garde sa bulle
(voir en entier, copier, marquer en rouge). Bouton **+**
flottant pour ajouter, icône poubelle par ligne pour supprimer. Bouton **"Importer depuis
Excel"** — mécanisme détaillé en §6.4bis (mapping des colonnes de cours, alerte sur colonne
inconnue).

**Accès à l'appli** *(2026-10-01, §2.2)* : deux colonnes à droite du tableau, **« Inviter »**
(bouton qui envoie le mail d'invitation) et **Statut** (*Pas d'email*, *Pas invité*, *Invité
le…*, *Invitation consultée le…*, *Profil finalisé le…*, *Appli installée le…*, voir §2.2
« Suivi de l'invitation »). Une fiche à plusieurs emails y a une ligne par adresse.

**Emails de la fiche** *(2026-10-16, §2.1)* : en mode **Modifier**, le champ Email devient une
petite liste (une adresse par ligne, bouton **+ Ajouter un email**, croix pour en retirer une).
L'ordre n'a pas d'importance. Même liste pour les professeurs et les administrateurs.

![Admin — gestion des élèves](images/admin-eleves.png)

#### 5.1.3 Professeurs

Nom, Prénom, Email, Téléphone, cours enseignés (badges, plusieurs cours possibles).

![Admin — gestion des professeurs](images/admin-profs.png)

#### 5.1.4 Cours

Nom, horaire, salle, descriptif, professeur(s) (badges, plusieurs profs possibles par cours),
élèves inscrits (badges, "+X" si liste longue).

**Menu 3 points** (en-tête de l'écran, discret, même langage que les autres menus 3 points de
l'app) : propose **"Planning hebdomadaire"**, qui ouvre une vue dédiée — grille des jours de
la semaine (colonnes) et créneaux horaires (lignes), avec chaque cours positionné selon son
horaire. Case à cocher "Afficher le nom du prof" (prénom uniquement). Sur les créneaux courts,
les informations les moins prioritaires (salle, puis prénom du prof) se masquent
automatiquement si la place manque, plutôt que d'être coupées à moitié.

Dans le même menu 3 points de cette vue planning : **"Exporter en PDF"** et **"Exporter en PDF
sans professeur"**.

![Admin — gestion des cours](images/admin-cours.png)
![Admin — planning hebdomadaire (proposition)](images/planning-hebdo.png)

#### 5.1.5 Conversations *(gestion admin des conversations de groupe)*

> **Retiré d'Admin le 2026-10-19 (Seb)** : tout ce qui concerne les messages se fait dans
> l'onglet Messages du bas. Dans le fil d'un groupe, un admin a deux boutons dans l'en-tête :
> **Modifier le groupe** (même modale qu'avant : nom, membres compte/cours, WhatsApp lié) et
> **Supprimer le groupe** (confirmation, messages compris). Un admin ne voit dans Messages que
> les groupes dont il est membre ; l'Assistant peut aussi changer les membres de n'importe quel
> groupe, y compris celui d'un cours. Le texte ci-dessous décrit l'ancien écran.

Colonnes : Nom, Membres. Contient à la fois les conversations automatiques (une par cours,
créées dès la création du cours) et celles créées manuellement par l'admin. Les deux sont
éditables ici : composition modifiable à partir de deux types de blocs :

- **Compte individuel** (admin, professeur, ou élève) — sert notamment à ajouter des
  "membres spéciaux" à la conversation automatique d'un cours, en plus de sa composition de base
- **Cours** (résout automatiquement en tous les élèves inscrits **et** le(s) professeur(s) du cours)

![Admin — gestion des conversations](images/admin-groupes.png)


### 5.2 Présence *(Admin, Professeur)*

Une **séance de présence** par cours et par date. Tableau avec les dates en colonnes
(défilement horizontal, colonne fixe à gauche), et en lignes :

- **Chaque élève du cours** : statut par case, présent (vert) / absent (rouge) / retard (orange)
- **Pour chaque professeur du cours** : 3 lignes — "Heure début cours", "Heure fin cours"
  (saisie d'heure, pas de statut à cocher ; la présence du prof est déduite automatiquement
  de ces heures, voir §6.6) et **"Dépassement (min)"** (déclaration libre d'un dépassement
  d'horaire en minutes pour cette séance)

![Écran de présence](images/presence.png)

### 5.3 Chorégraphie *(Admin, Professeur, Élève)* — refonte du 2026-10-03

**Droits**
- Tous les utilisateurs ont le même accès en lecture à **toutes** les chorégraphies de l'école (pas seulement celles de leurs cours).
- Tous les utilisateurs peuvent **ajouter une vidéo** dans une chorégraphie.
- Seuls un admin ou un **professeur de l'un des cours de la chorégraphie** peuvent créer, modifier, supprimer une chorégraphie, et modifier, réordonner ou supprimer une vidéo. Exception : celui qui a ajouté une vidéo peut supprimer la sienne.
- Le serveur applique ces règles lui-même (`choregraphies/receiver.py`) ; l'écran ne fait que masquer les boutons.

**Écran liste**
- En haut, un sélecteur à 2 niveaux, **discipline** puis **niveau** (champs des cours, §6.5), avec « Toutes les disciplines » / « Tous les niveaux ». Il remplace, sur cet onglet, le sélecteur de cours de l'en-tête.
- En dessous, les chorégraphies retenues par le sélecteur : nom, cours, nombre d'élèves et de vidéos.
- Bouton **+** pour qui peut gérer au moins un cours. À la création, la chorégraphie est **associée à un ou plusieurs cours**, cochés parmi ceux que l'on peut gérer (Seb, 1er novembre 2026 : certaines chorégraphies sont dansées par plusieurs cours ; avant, il fallait la créer une fois par cours). On peut ensuite cocher ou décocher des cours, seulement ceux que l'on gère ; il en reste toujours au moins un.
- La liste affiche tous les cours d'une chorégraphie (« Contempo Inter avancé, Contempo Adulte ») ; le sélecteur la retient dès que l'un de ses cours correspond.

**Écran détail** (au clic) : cours (un ou plusieurs), **élèves participants**, **musique** (auteur, titre, durée « 3:45 », tous facultatifs — Seb, 6 novembre 2026), **costume** (un seul texte), **horaire de répétition**, **vidéos** (dans l'ordre choisi).
- **Choix des élèves** : parmi **tous les élèves de l'école**, dans un panneau qui s'ouvre, filtrable par cours (ouvert sur le premier cours de la chorégraphie) et par nom.
- **Vidéos** : ajout par « Filmer » ou « Choisir une vidéo » (envoi par blocs, §8) ; modification du titre et de la description ; suppression ; ordre modifiable en mode édition.
- Supprimer une chorégraphie supprime ses vidéos et leurs fichiers.

![Écran chorégraphie](images/choregraphie.png)

### 5.4 Vidéo — onglet supprimé le 2026-10-03

Il n'y a plus d'écran Vidéo : les vidéos se gèrent dans les chorégraphies (§5.3). Le module vidéo, lui, subsiste comme brique générique (§6.8).

### 5.5 Messagerie *(Admin, Professeur, Élève)*

Un seul concept : **conversations** (individuelles ou de groupe), pas de distinction de
vocabulaire entre l'admin et l'utilisateur (voir §6.8).

- Liste des conversations, aperçu du dernier message, indicateur mail
- Fil de la conversation : bulles de message, coches de statut **envoyé / reçu / vu** (façon WhatsApp), bouton "Envoyer par mail" par message
- **Dans une conversation à plusieurs membres**, le canal (app/email) et le statut de lecture sont **par destinataire**, pas par message global — icône agrégée sur le message (ex. "✉️ 2"), détail par personne accessible au tap (façon accusés de lecture WhatsApp en groupe)
- **Relance automatique par email** : message non lu après un délai (proposition : 15 min) → email automatique, couvre le cas d'un compte qui n'a jamais ouvert l'app
- **Envoi volontaire par email** : case à cocher pour un envoi immédiat — **réservé aux rôles Admin et Professeur** (un élève ne peut pas déclencher d'envoi email volontaire, seulement la relance automatique standard).
- **Troisième canal, WhatsApp — pas encore un vrai envoi, voir §6.9** : chaque conversation peut être **liée à un groupe WhatsApp miroir**, créé (avec confirmation) depuis Admin > Conversations, à la création d'une conversation ou depuis sa modale d'édition. Une icône WhatsApp s'affiche dans la liste Admin > Conversations quand un groupe est lié (rien sinon). L'envoi réel des messages vers ce groupe (Baileys, plus tard) n'est pas encore câblé — seul le "tuyau" (statut stocké, id du groupe) existe pour l'instant.

![Écran de messagerie](images/messagerie.png)
![Écran de messagerie — détail coches/mail](images/messagerie2.png)

### 5.6 Profil *(tous les rôles)*

⚠️ **Proposition non validée.** Identité de la personne connectée, autres profils de la
famille, paramètres (notifications, **changer mon mot de passe**, §2.2), bouton **Se déconnecter**. Pour un
compte Professeur, lien **"Mes heures"** vers l'écran Comptage d'heures (§5.7).
Pour tous les rôles, ligne **"Mes notes de frais"** (décision de Seb, 16 octobre) : module
[`modules/notes-de-frais.md`](modules/notes-de-frais.md), traité par les trésoriers dans l'onglet Financier.

![Écran profil (proposition)](images/profil.png)

### 5.7 Comptage d'heures — relevé d'heures *(nouveau — Admin et Professeur)*

Pas un onglet de navigation principal — accessible depuis deux points d'entrée qui mènent au
**même écran** :
- **Admin** : depuis Admin → Professeurs, clic sur un professeur → bouton/onglet "Heures"
  (l'admin peut consulter les heures de n'importe quel prof)
- **Professeur** : depuis Profil → lien "Mes heures" (uniquement ses propres heures)

**En-tête** : nom du professeur, **sélecteur de période** (liste des mois disponibles +
option **"Toute la période"** pour un cumul sans limite de temps), **sélecteur d'export**
(PDF / Excel / Google Drive — voir note technique ci-dessous).

**Tableau chronologique** : une ligne par séance passée du professeur, **tous cours
confondus** (colonne "Cours" pour les distinguer) — Date, Cours, Heure début, Heure fin,
Heures sup, Heures normales (calculée). Ligne de total en pied de tableau : total Heures
normales et total Heures sup pour la période sélectionnée.

**Formule** (corrigée) : `heures normales = (heure_fin_reelle - heure_debut_reelle) -
depassement_minutes` — le dépassement est **inclus** dans l'intervalle début/fin, pas ajouté
en plus.

**Exports** *(réservé à l'Admin — un professeur consulte ses heures mais ne peut pas exporter)* :
- **PDF** et **Excel** : génération du tableau de la période affichée (mois sélectionné, ou
  cumul complet si "Toute la période")
- **Google Drive** : dépôt direct du fichier généré (PDF ou Excel) dans le Drive de
  l'utilisateur — réutilise l'intégration OAuth2 Google déjà envisagée (scope d'écriture
  `drive.file`)

**⚠️ Ce n'est pas une fiche de salaire.** Ce tableau est un **relevé d'heures** (justificatif
d'heures travaillées), pas un bulletin de paie légal — un vrai bulletin de paie nécessite des
mentions obligatoires (SIRET, convention collective, cotisations sociales détaillées, cumuls
annuels) qui relèvent d'un logiciel de paie dédié ou d'un comptable. Ce relevé sert d'**entrée**
à ce calcul, pas de substitut.

Toutes les heures affichées sont **calculées à la volée**, jamais stockées — dérivées de
`presence_profs` (§6.6).

![Écran comptage d'heures (proposition)](images/heures.png)

---

## 6. Base de données

Convention utilisée pour chaque table : **Obl.** = obligatoire, **Opt.** = optionnel,
**Éditable** = saisi/modifié par un utilisateur, **Calculé** = jamais stocké, dérivé d'une
requête sur une autre table (relation inverse) — précisé pour répondre à la question sur les
champs techniques.

### 6.1 Écoles

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| nom | texte | Obl. |
| code_postal | texte | Obl. |
| adresse | texte (numéro et rue, une ou deux lignes) | Opt. |
| ville | texte | Opt. |
| siret | texte (14 chiffres) | Opt. |
| iban | texte (IBAN, sans espaces, clé vérifiée) | Opt. *(demande du 2026-10-15)* |
| logo | fichier image (original + version traitée) | Opt. (vide = logo par défaut) |
| nom_mode | `texte` ou `image` | Obl. (défaut `texte`) |
| nom_image | fichier image (original + version traitée) | Opt. |
| slogan | texte (80 car. max) | Opt. (vide = slogan par défaut) |
| couleur_fond | couleur `#RRGGBB` | Opt. (vide = `#FDECD8`) |
| couleur_texte | couleur `#RRGGBB` | Opt. (vide = `#3A2410`) |
| couleur_accent | couleur `#RRGGBB` | Opt. (vide = `#D8722A`) |
| police | texte (clé de la liste §5.1.1, ex. `montserrat`) | Opt. (vide = police système) |
| sous_domaine | texte (3-40 car., `[a-z0-9-]`), **UNIQUE** | Obl. (§2.7 ; migration : `le-beausset`, `ecoletest`) |
| nom_appli | texte (30 car. max) | Opt. (vide = `nom`) — nom sous l'icône, §2.7 |
| ancien_sous_domaine | texte, UNIQUE | Opt. — redirige vers `sous_domaine` (§2.7) |
| ancien_sous_domaine_jusqu_au | date | Opt. — fin de la redirection (6 mois) |
| created_at | datetime | Obl. (auto) |

**Le nom seul n'est pas unique** : deux écoles différentes peuvent porter le même nom (ex. deux
associations "Contretemps" dans des villes différentes) — c'est le couple **(nom, code_postal)**
qui doit être unique, pas le nom seul. D'où le code postal obligatoire dès la création.

**Adresse, ville et SIRET** *(demande utilisateur du 2026-10-15)* : optionnels, pour ne pas
bloquer une école qui ne les a pas encore, et modifiables dans Admin > École (§5.1.1).
- **SIRET** : 14 chiffres. La saisie accepte les espaces (« 123 456 789 00012 ») et le serveur
  les retire avant d'enregistrer. Un SIRET qui n'a pas 14 chiffres est refusé avec un message
  clair. Affiché groupé 3-3-3-5.
- **Usage** : la facture et le dossier d'inscription (`backend/src/inscriptions/facture_html.py`,
  `dossier_html.py`) prennent l'adresse et le SIRET **de l'école** au lieu des valeurs écrites
  en dur dans `inscriptions/coordonnees_association.py` (dont le SIRET actuel est provisoire).
  Un champ vide côté école reprend la valeur de ce fichier, pour ne jamais produire une facture
  sans adresse.
- **IBAN** *(demande du 2026-10-15)* : saisi avec ou sans espaces, rangé sans espaces en
  majuscules ; la clé de contrôle est vérifiée (un IBAN mal recopié est refusé). Affiché par
  groupes de 4. Il active le moyen de paiement **« Virement »** du formulaire d'inscription
  (décision du 2026-10-15) : proposé seulement si l'école a un IBAN, mêmes échéances que le
  chèque (1 ou 3 fois), IBAN et libellé « Inscription Prénom Nom » affichés à l'étape de
  paiement, sur la confirmation et sur la facture ; l'inscription est finalisée tout de suite.

Modifiable par tout admin de l'école après création. Les 3 colonnes `code_acces_admin`,
`code_acces_prof` et `code_acces_eleve` sont supprimées (décision du 2026-10-01, §2.2).

### 6.1bis Saisons *(spécifié le 2026-09-23, voir §2.6)*

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| ecole_id | FK → écoles | Obl. |
| nom | texte (ex. `2026-2027`) | Obl. |
| date_debut | date | Obl. |
| date_fin | date | Obl. |
| created_at | datetime | Obl. (auto) |

Le couple (ecole_id, nom) est unique. **Aucun champ "saison courante"** : c'est la saison la
plus récemment créée de l'école (plus grand `id`).

**Rattachement à une saison** : un champ `saison_id` (FK → saisons, obligatoire, indexé) est
ajouté aux tables "racines" qui portaient jusqu'ici `ecole_id` :
- `familles` et `comptes` (§6.2, §6.3) : une fiche par personne et par saison. Le
  regroupement familial par email se fait à l'intérieur d'une même saison. Le Superuser
  reste sans école ni saison ;
- `cours` (§6.5) ;
- `conversations` (§6.9) ;
- `inscriptions` : le texte `saison` actuel est remplacé par `saison_id`. Le calcul des
  échéances (tarifs, trimestres) utilise les dates de la saison au lieu de découper son nom ;
- `mappings_colonnes_import` (§6.4bis).

Toutes les autres tables (rôles, profils élèves, contacts, horaires, liens cours-professeurs
et cours-élèves, présences, chorégraphies, vidéos, membres de conversation, messages,
abonnements aux notifications) héritent de la saison **à travers** leur compte, leur cours ou
leur conversation : pas de `saison_id` en double.

**Côté serveur** : chaque requête précise la saison affichée ; une lecture d'une ancienne
saison n'est permise qu'à un admin ; toute écriture sur une autre saison que la courante est
refusée. Un compte d'une ancienne saison ne peut pas se connecter (§2.2, §2.6).

### 6.2 Familles

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| ecole_id | FK → écoles | Obl. |

Calculée automatiquement : à la création d'un compte, si l'email saisi existe déjà pour un
autre compte de la même école, le nouveau compte rejoint la même famille ; sinon une nouvelle
famille est créée. Un compte sans email reste seul dans sa propre famille.

Avec plusieurs emails par compte (§2.1, 2026-10-16) : une famille regroupe les comptes de la
même école reliés **de proche en proche** par un email commun. Elle est recalculée à chaque
ajout ou retrait d'un email : un ajout peut fusionner deux familles, un retrait peut en
séparer une en deux.

> Depuis le 27 octobre 2026 (core.md §4.4, étape 5) : famille = les fiches qui ont le même **email
> du payeur** (`comptes.payer_email`, vide = le premier email de la fiche), plus le lien de proche
> en proche.

### 6.3 Comptes (partie commune Admin/Professeur/Élève)

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| ecole_id | FK → écoles | Obl. (vide uniquement pour le Superuser, §2.5) |
| famille_id | FK → familles | Obl. (calculé ; vide uniquement pour le Superuser) |
| nom | texte | Obl. |
| prenom | texte | Obl. |
| telephone | texte | Opt. |
| created_at | datetime | Obl. (auto) |

Le champ unique `email` est remplacé *(décision du 2026-10-16, §2.1)* par la table
**`emails_compte`**, zéro, une ou plusieurs lignes par compte :

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| compte_id | FK → comptes | Obl. |
| email | texte (minuscules) | Obl. |
| created_at | datetime | Obl. (auto) |

Unique sur (compte_id, email) ; index sur email (recherche de la famille et des profils de
l'email connecté). Pas de colonne d'ordre : les emails sont équivalents. Migration : chaque
`comptes.email` non vide devient une ligne (`e5c7a9b1d3f4`). La colonne reste en base mais
n'est plus lue ni écrite, pour pouvoir revenir en arrière sans perte. Les emails sont recopiés
avec le compte à chaque nouvelle saison (§2.6), et figurent dans la sauvegarde technique (onglet
« EmailsComptes » ; une ancienne sauvegarde avec une colonne « email » se relit toujours).
*Implémenté le 2026-10-16.*

*Admin* : aucun champ supplémentaire. `code_recuperation` (question de récupération) et
`hashed_password_ou_code` disparaissent avec le §2.2 (2026-10-01) : le mot de passe vit dans
`acces_emails` (§6.3ter), rattaché au compte par son email.
*Professeur* : aucun champ supplémentaire propre pour l'instant (ses cours sont une relation, voir §6.5 — pas un champ stocké ici).

Les rôles ne sont **pas** un champ de cette table : un compte peut en avoir plusieurs, ils
sont dans `roles_compte` (§6.3bis).

### 6.3bis Rôles d'un compte *(nouveau, voir §2.1 et §2.4)*

Un compte peut cumuler plusieurs rôles. Ils sont stockés dans une table de liaison, une ligne
par rôle détenu (modèle RBAC classique).

**Table `roles_compte`**

| Champ | Type | Obl./Opt. |
| --- | --- | --- |
| compte_id | FK → Comptes | Obl. |
| role | enum (eleve / professeur / admin / owner / superuser) | Obl. |
| created_at | datetime | Obl. (auto) |

Clé primaire : (`compte_id`, `role`), donc un même rôle n'est jamais en double sur un compte.
L'école se déduit du compte (`Comptes.ecole_id`).

| Personne | Ses rôles |
| --- | --- |
| Élève | `eleve` |
| Professeur | `professeur` |
| Professeur qui est aussi admin | `professeur` + `admin` |
| Admin qui ne donne pas de cours | `admin` |
| Owner (qu'il soit prof ou non) | ses rôles + `admin` + `owner` |

**Règles garanties par le serveur** (jamais seulement masquées dans l'IHM) :
- tout compte a **au moins un rôle** ;
- **`owner` implique `admin`** : retirer `admin` retire aussi `owner` ;
- **`eleve` ne se cumule jamais avec `professeur`** ; il peut recevoir `admin`/`owner`
  (élève-admin, §2.4) ;
- chaque école a toujours **au moins un compte `owner`** (seul le Superuser peut passer outre,
  pour dépanner une école, §2.5) ;
- **`superuser` ne se cumule avec aucun autre rôle**, et seul un compte sans école peut
  l'avoir. Ce rôle n'est jamais attribué ni retiré depuis l'appli (§2.5).

**Fonctions centrales, seul accès aux rôles.** Le code ne lit jamais `roles_compte`
directement : il passe par `isEleve`, `isProf`, `isAdmin`, `isOwner`, `isSuperuser` (pour
savoir) et par
`requireAdmin`, `requireOwner` (pour bloquer une route, voir §2.4). Si un jour la façon de
stocker les rôles change, seules ces fonctions changent.

**Code existant à migrer** : le champ `role` est lu directement une trentaine de fois
(backend + frontend, 14 fichiers), notamment pour la connexion et le choix du code d'accès
(`backend/src/auth/auth.py`), "Code oublié ?" qui ne reconnaît aujourd'hui que
`role == "admin"` (`auth.py`, `auth/receiver.py`), le contact affiché aux non-admins
(`auth.py:premier_admin`, `ecoles/receiver.py`), le rang pour la bascule de profil
(`auth.py:RANG_ROLE`, `frontend/src/data/roles.js`) et l'affichage des onglets côté frontend.
Chacune de ces lectures passe par les fonctions ci-dessus.

### 6.3ter Accès par email et liens d'invitation *(spécifié le 2026-10-01, voir §2.2)*

**`acces_emails`** : une ligne par adresse email, toutes écoles et saisons confondues.
Ce n'est **pas** la table des personnes : celles-ci sont les fiches de `comptes` (§6.3). Deux
membres d'une famille qui partagent un email ont deux fiches dans `comptes`, mais une seule
ligne ici, donc **un seul mot de passe**. La table porte à la fois le mot de passe et le suivi
de l'accès (invité, lien consulté, mot de passe créé, appli installée), d'où son nom (choisi
avec l'utilisateur le 2026-10-01, à la place de `utilisateurs`).

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| email | texte, unique (minuscules) | Obl. |
| mot_de_passe_hache | texte (scrypt) | Opt. (vide tant que l'accès n'est pas activé) |
| invite_le | datetime | Opt. (dernière invitation envoyée) |
| invitation_consultee_le | datetime | Opt. (premier clic sur le lien) |
| profil_finalise_le | datetime | Opt. (mot de passe créé) |
| appli_installee_le | datetime | Opt. (signalée par l'appli, voir §2.2 « Suivi de l'invitation ») |
| created_at | datetime | Obl. (auto) |

Les comptes s'y rattachent par leurs emails (`emails_compte`, §6.3, comparés en minuscules) :
un compte à plusieurs emails est rattaché à plusieurs lignes. Ajouter ou changer un email
rattache le compte à une autre ligne, qu'il faudra inviter. Le Superuser y a aussi sa ligne.

**`liens_invitation_reinit`** : liens d'invitation et de réinitialisation.

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| acces_email_id | FK → acces_emails | Obl. |
| type | `invitation` ou `reinitialisation` | Obl. |
| jeton_hache | texte (seul le haché est stocké) | Obl. |
| expire_le | datetime (15 jours / 1 heure) | Obl. |
| utilise_le | datetime | Opt. |
| ecole_id | FK → écoles (école qui invite) | Opt. |
| created_at | datetime | Obl. (auto) |

Un nouveau lien du même type annule les précédents de cet utilisateur. L'état affiché aux
admins (§2.2, « Suivi de l'invitation ») se lit dans `acces_emails`.

### 6.4 Profil Élève (champs spécifiques)

> Depuis le 27 octobre 2026 (core.md §4.3, étape 4c), date de naissance, adresse, allergies,
> traitement médical et informations importantes sont des champs de la fiche de l'école
> (`member_fields`, marqués d'une clé cachée), plus des colonnes de `profils_eleves` (gardées en
> base, plus lues).

| Champ | Type | Obl./Opt. | Éditable/Calculé |
|---|---|---|---|
| compte_id | PK, FK → comptes | — | — |
| date_naissance | date | Obl. | Éditable |
| *(Âge)* | — | — | **Calculé**, affiché juste après la date de naissance |
| adresse | texte | Opt. | Éditable |
| allergies | texte | Opt. | Éditable |
| traitement_medical | texte | Opt. | Éditable |
| informations_importantes | texte | Opt. | Éditable |
| statut_paiement | enum (en_cours/paye) | Obl. | Éditable |
| montant_total_annee | décimal | Opt. | Éditable |
| montant_paye | décimal | Opt. (défaut 0) | Éditable |
| commentaire_admin | texte | Opt. | Éditable |

Cours suivis : relation, voir §6.5 (pas un champ stocké ici).

**✅ Changé — contacts multiples par élève** (remplace les anciens champs uniques
`urgence_nom`/`urgence_prenom`/`urgence_lien`). Le fichier réel d'adhérents de Contretemps
montre régulièrement **2 parents séparés** avec chacun leur propre téléphone/email — un champ
de contact unique ne peut pas représenter ça :

```
contacts_eleve : id (PK), eleve_id (FK -> comptes), nom (Opt.), prenom (Opt.),
                  lien (texte, ex. "Mère"/"Père"/"Grand-mère", Opt.),
                  telephone (texte libre, Opt.), email (Opt.)
                  -- PLUSIEURS lignes possibles par élève (0, 1, 2 ou plus)
                  -- telephone reste un texte libre SANS validation de format ni
                  -- contrainte de contenu — peut contenir plusieurs numéros, des
                  -- annotations ("06 XX XX XX XX mère"), etc. Le fichier réel
                  -- contient ce genre de cas ; pas de parsing strict à ce stade
```

### 6.4bis Import Excel des élèves *(nouveau)*

Accessible depuis Admin → Élèves (bouton "Importer depuis Excel"). Le fichier réel utilisé par
Contretemps a cette structure : Nom, Prénom, Nom-Prénom parent (souvent vide si l'élève est
majeur), Email, Adresse, Téléphone, une colonne combinant date de naissance et âge calculé
(l'école calcule actuellement cet âge à la main ; à l'import, **extraire uniquement la date de
naissance** — la partie avant le " = " — dans `date_naissance`, et ignorer l'âge écrit dans le
fichier), puis **une colonne par cours** (format "large", "X" si l'élève y est inscrit).
Les en-têtes sont cherchés dans les 20 premières lignes : la ligne où « Nom » est suivi de
« Prénom » ; ce qui est au-dessus (titre) et à gauche (colonne vide) est ignoré (fichier
2025-2026, Seb, 9 novembre 2026). Une ligne sans nom ni prénom (2e téléphone d'un parent) est
sautée.

**Mapping des colonnes de cours** : le code compare chaque en-tête de colonne à une **table de
correspondance** (mapping) entre le libellé du fichier Excel et le `cours` correspondant en
base (ex. `"Eveil"` → *Éveil*, l'en-tête Excel réel n'ayant pas l'accent). Une correspondance en base de données
Python simple suffit ici — **pas besoin d'appel IA** : l'ensemble des cours est fini et connu
à l'avance, une IA introduirait un risque de correspondance approximative silencieuse sur une
donnée sensible (élève associé au mauvais cours), alors qu'une table déterministe est
prévisible et sans ambiguïté.
- **Colonne reconnue** → import direct des élèves marqués "X" vers ce cours
- **Colonne non reconnue** → alerte affichée à l'admin : *"Colonne 'XYZ' non reconnue —
  associer à un cours existant, ou créer un nouveau cours ?"*, décision humaine une seule
  fois, **mémorisée en base pour les imports suivants** :

```
mappings_colonnes_import : id (PK), ecole_id (FK), en_tete_excel (texte),
                            cours_id (FK -> cours)
                            -- une ligne par en-tête de colonne déjà résolue par l'admin,
                            -- par école (le même en-tête peut désigner un cours différent
                            -- d'une école à l'autre) ; UNIQUE(ecole_id, en_tete_excel)
                            -- consultée avant d'afficher l'alerte "colonne non reconnue" :
                            -- si l'en-tête a déjà été résolu une fois, plus besoin de
                            -- redemander à l'admin lors des imports suivants
```

**Gestion des élèves déjà existants (réimport)** : avant d'importer, chaque ligne du fichier
est comparée aux élèves déjà en base **par correspondance (nom, prénom, date de naissance)**
— une correspondance sur ces 3 champs indique le même élève. **L'email n'est volontairement
pas utilisé pour cette détection** : plusieurs élèves d'une même famille (frères et sœurs)
partagent souvent le même email (voir §6.2) — matcher là-dessus ferait passer un deuxième
enfant du fichier pour le même élève que son frère/sa sœur déjà importé(e), ce qui serait faux.

Le **regroupement en famille reste inchangé pendant l'import** : chaque élève (nouveau ou mis
à jour) crée/conserve son propre compte, et le mécanisme automatique de regroupement par email
(§6.2) s'applique normalement — deux frères/sœurs du fichier avec le même email rejoignent
naturellement la même famille, sans logique spéciale à ajouter pour l'import.

**Plusieurs emails dans la cellule** *(2026-10-16, §2.1)* : la colonne Email peut contenir
plusieurs adresses séparées par `;`, `,` ou un espace ; chacune devient un email de la fiche.
À la mise à jour d'un élève existant, les adresses du fichier sont **ajoutées** à celles de la
fiche, jamais retirées (un email ajouté dans l'appli ne disparaît pas au réimport).

Pour les lignes correspondant à un élève existant, l'écran de relecture pré-import propose :
- Un **choix global par défaut** en haut de l'écran, ex. *"Pour tous les élèves déjà
  existants : ○ Mettre à jour la fiche ○ Ignorer (garder tel quel) ○ Créer un doublon quand
  même"*
- **Modifiable ligne par ligne** : chaque élève détecté comme doublon reste ajustable
  individuellement avant validation finale, pour les cas particuliers (ex. mettre à jour la
  plupart, mais ignorer une ligne où le fichier semble avoir une erreur de saisie)

Rien n'est écrit en base tant que l'admin n'a pas validé l'écran de relecture dans son
ensemble.

**Notes libres dans le fichier source** (ex. texte collé au nom comme "Arrêt en janvier",
"Pointes") : à reporter manuellement dans `commentaire_admin` lors de la relecture de
l'import, pas de détection automatique prévue pour l'instant.

**⚠️ Point de vigilance repéré dans le fichier réel** : au moins un numéro de téléphone y
apparaît en notation scientifique (ex. `7.86135821E8`) — Excel a interprété le numéro comme un
nombre plutôt qu'un texte, ce qui fait perdre le zéro initial et peut faire perdre en précision
au-delà d'un certain nombre de chiffres. À l'import, **importer les téléphones comme texte
brut** (pas de conversion numérique), et **signaler à l'admin** toute valeur qui ressemble à de
la notation scientifique (contient "E+" ou "E") pour vérification/correction manuelle — le
numéro d'origine n'est pas garanti récupérable automatiquement depuis cette forme.

### 6.5 Cours

| Champ | Type | Obl./Opt. | Éditable/Calculé |
|---|---|---|---|
| id | PK | — | — |
| ecole_id | FK → écoles | Obl. | — |
| nom | texte libre | Obl. | Éditable |
| jour | texte/enum | Obl. | Éditable |
| heure_debut / heure_fin | heure | Obl. | Éditable |
| salle | texte | Opt. | Éditable |
| descriptif | texte | Opt. | Éditable |
| discipline | texte libre (Classique, Jazz…) | Opt. | Éditable, pré-rempli d'après le nom |
| niveau | texte libre (Initiation, Moyen…) | Opt. | Éditable, pré-rempli d'après le nom |

`discipline` et `niveau` (2026-10-03) alimentent le sélecteur de l'écran Chorégraphie (§5.3). Ils sont déduits du nom à la création (« Class Ini » : Classique, Initiation — voir `cours/classement.py`) et modifiables dans Admin > Cours.

**Relations (tables de jointure, pas de listes stockées sur `cours`)** :
```
cours_professeurs : cours_id (FK), professeur_id (FK -> comptes)   -- plusieurs profs possibles
eleves_cours      : eleve_id (FK -> comptes), cours_id (FK)
```
Séances de présence et chorégraphies : reliées par leur propre `cours_id`, jamais listées sur `cours`
(champs **calculés**, obtenus par requête — voir réponse à ta question sur les champs
techniques).

**✅ Liste de cours (saison 2026-2027, validée par l'école — remplace une liste précédente qui
avait retiré "Street" par erreur : ces cours existent bien réellement)**. `nom` reste un texte
libre modifiable, pas un enum fermé, pour permettre d'ajouter un nouveau cours plus tard sans
migration — 17 cours, dans cet ordre :
Éveil, Class Ini, Jazz Ini, Class Moy, Jazz Moy, Street Moyen, Jazz Junior, Street Junior Inter,
Class Inter, Jazz Inter, Pointes inter, Pointes AV, Class AV, Jazz AV, Contempo Junior, Contempo
Inter avance, Contempo Adulte.

**Palier tarifaire par cours** (voir `spec/SPEC-inscription.md` — sert au calcul du tarif
d'inscription) : Éveil a son propre tarif fixe ; Class/Jazz/Street "Ini"/"Moy" → palier
"Initiation/Moyen" ; tous les autres (Junior/Inter/AV/Adulte/Pointes) → palier "à partir du
niveau Junior" (le plus élevé — "Contempo Adulte" n'a pas de palier propre, faute de tarif
adulte distinct pour l'instant, donc rattaché à celui-ci par défaut).

### 6.6 Présence

Modélisée en tables séparées plutôt qu'en "listes de couples", pour rester interrogeable
facilement (ex. statistiques, alerte sur les absences répétées) — **et séparées entre élèves
et professeurs**, car leurs données de présence sont de nature différente (statut vs. heures
réelles) :

```
seances_presence   : id (PK), cours_id (FK), date (Obl.)
                      -- création MANUELLE par le prof/admin (bouton "+ nouvelle séance"),
                      -- pas de séance créée automatiquement à l'ouverture de l'onglet

presence_eleves    : id (PK), seance_id (FK -> seances_presence), eleve_id (FK -> comptes),
                      statut (enum: present/absent/retard, Obl.)
                      -- une ligne par élève présent à la séance, statut saisi manuellement

presence_profs     : id (PK), seance_id (FK -> seances_presence), professeur_id (FK -> comptes),
                      heure_debut_reelle (heure, Opt.), heure_fin_reelle (heure, Opt.),
                      depassement_minutes (entier, Opt., défaut 0)
                      -- une ligne PAR PROFESSEUR (utile si plusieurs profs co-enseignent le
                      -- cours, chacun peut avoir ses propres horaires réels)
                      -- PAS de statut stocké séparément : la présence du prof se DÉDUIT des
                      -- heures — heures renseignées = présent, heures vides = absent, et
                      -- "retard" se calcule en comparant heure_debut_reelle à l'heure de
                      -- début théorique du cours (cours.heure_debut)
                      -- depassement_minutes : déclaré librement par le prof pour cette
                      -- séance (ex. rangement, débordement non capturé par heure_fin_reelle),
                      -- INCLUS dans l'intervalle heure_debut_reelle/heure_fin_reelle (pas
                      -- ajouté en plus) : heures normales = (fin - début) - depassement_minutes
```

**Valeurs par défaut à la création d'une date** (demande utilisateur du 2026-09-25) : chaque
professeur du cours reçoit aussitôt une ligne pré-remplie avec l'horaire du cours (le créneau
supplémentaire du même jour de la semaine s'il y en a un, sinon le créneau principal) et
0 minute de dépassement. C'est le cas le plus courant, il n'a plus qu'à corriger si besoin.
Ces valeurs sont enregistrées, donc comptées dans le comptage d'heures (§5.7) ; un prof absent
vide ses heures.

**Droit d'édition** : un professeur ne peut modifier **que sa propre ligne** d'heures
(`professeur_id = son compte`), même si plusieurs profs partagent le même cours et voient
tous la feuille de présence — il voit les heures des autres profs mais ne peut pas les
éditer. L'admin, lui, peut modifier les heures de n'importe quel professeur.

**Affichage par défaut** : tant qu'aucune heure n'a été saisie (`heure_debut_reelle`/
`heure_fin_reelle` vides), afficher **"–"** dans la case plutôt qu'un champ vide ou 0:00 —
signale clairement "pas encore renseigné" sans ambiguïté avec une heure réelle.

Dans l'IHM du tableau de présence, la ligne "présence" d'un professeur (auparavant un simple
statut à cocher comme pour un élève) est donc remplacée par **3 lignes** : "Heure début cours",
"Heure fin cours" et "Dépassement (min)", saisies par professeur.

### 6.7 Chorégraphies

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| cours_id | FK → cours : le **premier** de ses cours (range la chorégraphie dans sa saison, §2.6, et dans les sauvegardes) | Obl. |
| nom | texte | Obl. |
| horaire_repetition | texte/datetime | Opt. |
| costume | texte (un seul, pour toute la chorégraphie) | Opt. |
| music_author | texte : auteur de la musique (2026-11-06) | Opt. |
| music_title | texte : titre de la musique (2026-11-06) | Opt. |
| music_duration_seconds | entier : durée de la musique en secondes, saisie et affichée « M:SS » (2026-11-06) | Opt. |

```
choregraphies_courses : choregraphie_id (FK), cours_id (FK -> cours)
                        -- TOUS les cours de la chorégraphie, cours_id compris
                        -- (2026-11-01) ; ils désignent les professeurs qui la gèrent.
                        -- Même école et même saison que cours_id.
choregraphies_eleves : choregraphie_id (FK), eleve_id (FK -> comptes)
                        -- élèves participants, choisis dans TOUTE l'école (2026-10-03)
choregraphies_videos : choregraphie_id (FK), video_id (FK -> videos, unique), ordre
                        -- les vidéos de la chorégraphie, dans l'ordre choisi
```

C'est la chorégraphie qui référence ses vidéos : le module vidéo ne la connaît pas (§6.8). Une vidéo n'appartient qu'à une chorégraphie.

### 6.8 Vidéos — module générique (2026-10-03)

Le module vidéo est une brique **réutilisable**, destinée au futur socle commun à plusieurs applis : il sait recevoir un fichier par blocs, le stocker, le mesurer, le compresser, le servir, le supprimer, et compter la place occupée. Il ne connaît **ni les cours ni les chorégraphies**. C'est le métier qui rattache des vidéos à ses objets (ici `choregraphies_videos`) et qui décide des droits propres au métier.

| Champ | Type | Obl./Opt. |
|---|---|---|
| id | PK | — |
| ecole_id | FK → écoles | Obl. |
| saison_id | FK → saisons (rempli automatiquement, §2.6) | Obl. |
| nom | texte | Obl. |
| description | texte | Opt. |
| lien_fichier | texte (chemin/URL) | Obl. |
| poster | texte (chemin/URL) | Opt. |
| date_publication | datetime | Obl. (auto) |
| uploaded_by | FK → comptes (l'appelant, jamais une valeur envoyée) | Obl. |
| duree_secondes | entier | Opt. |
| statut | `en_cours` / `complete` | Obl. |
| compresse | booléen | Obl. |

- Routes du module : ouvrir un envoi dans une école, écrire des blocs, annuler ; lire une vidéo (membres de l'école) ; la modifier ou la supprimer par son seul numéro (admins : panneau « Usage vidéo ») ; usage par école.
- Créer une vidéo à partir d'un envoi se fait par le métier (`POST /choregraphies/{id}/videos`).
- Quand une vidéo est supprimée, le module prévient le métier, qui défait ses liens (`Videos.quand_supprimee`).
- Les vidéos portent leur saison : elles sont filtrées et verrouillées comme les autres données d'une saison (§2.6), et supprimées avec elle.

**L'envoi (Seb, 23/11/2026 : « il faut que ce module soit béton de chez béton »)** — une seule
règle pour tout ce qui envoie une vidéo (Chorégraphies, Fights › Timer, Publications, Labo) :

- **Par morceaux** de 2 Mo, avec le pourcentage à l'écran, reprise sur le vrai décalage du serveur
  (409) et jamais d'abandon de lui-même (`frontend/src/utils/videoUploads.js`).
- **Avancement, le même partout** (Seb, 23/11 : « une brique vidéo sympa »,
  `frontend/src/components/Avancement.jsx`) : barre jaune (couleur de l'école) pendant l'envoi ;
  quand un morceau ne passe pas (10 s sans rien de neuf dans l'appli Android), un rond tourne,
  « Attend le réseau », et la barre garde son niveau avec des rayures qui défilent ; bleue pendant
  la préparation au serveur ; verte quand c'est prêt. Chorégraphies s'en sert sur l'aperçu de
  « Ajouter une vidéo » et sur la vignette ; Fights en fait un bandeau en bas de l'écran (Timer et
  Combats, `spec/modules/video-combats.md`).
- **Gardée sur le téléphone** jusqu'à son arrivée (`envoisGardes.js`, IndexedDB) : l'envoi reprend
  à la prochaine ouverture si l'appli est fermée ou rechargée. Une vidéo jamais rattachée (le
  formulaire n'a pas été validé) est oubliée à l'ouverture suivante, comme « Annuler ».
- **Qualité** : 1080p partout — filmé en 1080p (Timer, Tournage), ou compressé sur le téléphone
  s'il sait le faire (`videoCompression.js`, puce vidéo du téléphone, 5 à 15× plus léger), sinon
  compressé par le serveur après coup (`videos/compression.py`). Une seule compression.
- **Dans l'appli Android « Tournage »**, l'envoi passe par la file native : la page écrit la vidéo
  sur le téléphone (plugin `EnvoisVideo`), une tâche WorkManager en premier plan l'envoie par blocs
  de 4 Mo, et ça finit appli fermée, au retour du réseau, même après un redémarrage du téléphone
  (`ANDROID.md`, `frontend/android/.../uploads/`). Si le plugin manque (vieille version de
  l'appli) ou si le téléphone n'a plus de place, la page envoie elle-même. Hors de l'appli (Chrome,
  iPhone), l'envoi reprend à la réouverture.

### 6.9 Conversations (messagerie WhatsApp-like)

Chaque message peut être envoyé **par messagerie interne (in-app, façon WhatsApp)** ou
**par mail** — les deux canaux sont possibles, au choix (relance automatique après délai, ou
envoi volontaire immédiat, voir §5.5). **Quand un message a été envoyé par mail à un
destinataire, un petit icône mail s'affiche à côté**, pour distinguer visuellement ce mode
d'envoi du message in-app classique (détail exact du placement de l'icône à définir en IHM).

Un seul concept "conversation" pour l'admin comme pour l'utilisateur (le mot "canal"/"groupe"
a été abandonné au profit de "conversation" partout, individuelle ou à plusieurs membres) :

```
conversations         : id (PK), ecole_id (FK), nom (Opt., pour les conversations à
                         plusieurs membres), type (enum: individuelle/groupe)
                         -- une conversation individuelle est unique par paire de comptes
                         -- (compte_a, compte_b), peu importe d'où elle a été initiée —
                         -- un seul DM par paire de personnes dans toute l'école

conversation_membres  : id (PK), conversation_id (FK), membre_type (enum: compte/cours),
                         membre_id
                         -- "compte" = un admin, un professeur, OU UN ÉLÈVE individuel
                         -- "cours" se résout dynamiquement en tous ses élèves ET son/ses
                         -- professeur(s) — pas de liste figée à maintenir : si un élève
                         -- rejoint/quitte le cours, il apparaît/disparaît automatiquement
                         -- de la conversation (composition simple, sans historique de
                         -- participation pour l'instant — tout le monde voit tout
                         -- l'historique de la conversation)
```

**Usage** : depuis l'écran d'une conversation de groupe, taper sur un membre de la liste des
participants ouvre (ou crée s'il n'existe pas encore) **le** DM avec cette personne — le même
DM que n'importe où ailleurs dans l'app, jamais un DM distinct selon le contexte d'où on l'a
ouvert.

**✅ Confirmé — chaque cours a sa propre conversation de groupe automatique**, composée de
tous ses élèves et professeur(s) (`membre_type = cours` pointant sur lui-même) à sa création.
Elle reste éditable ensuite depuis l'onglet Admin → Conversations : possibilité d'y ajouter ou
retirer des **membres spéciaux** (comptes individuels en plus du cours), en plus de sa
composition automatique de base. Elle n'est donc pas figée : elle démarre avec la composition
du cours, mais peut être enrichie manuellement — c'est la même conversation qui accueille
d'éventuels membres externes, pas une conversation "personnalisée" distincte créée en parallèle.

```
messages             : id (PK), conversation_id (FK), expediteur_id (FK -> comptes),
                        contenu (texte), created_at

message_deliveries   : id (PK), message_id (FK), destinataire_id (FK -> comptes),
                        canal (enum: app/email — quel mode d'envoi pour CE destinataire),
                        statut (enum: envoye/recu/lu),
                        envoi_volontaire (bool), horodatages associés
                        -- UNE LIGNE PAR (message, destinataire) : reproduit la logique
                        -- WhatsApp (coches envoyé/reçu/vu) *par personne*, essentiel dans
                        -- une conversation à plusieurs membres où chacun peut être à un
                        -- statut différent (ex. Julie a lu dans l'app, Marc a reçu par mail)
                        -- canal = 'email' → afficher l'icône mail à côté du message
```

**⚠️ Point d'attention conservé** : le champ polymorphe (`membre_type` + `membre_id`) n'est
pas une vraie clé étrangère SQL classique — l'intégrité référentielle doit être vérifiée côté
application (backend).

**Troisième canal — groupe WhatsApp miroir (le "tuyau", envoi réel pas encore fait)** :

```
conversations (suite) : whatsapp_statut (enum: aucun/cree, défaut 'aucun'),
                         whatsapp_groupe_id (texte, Opt.)
                         -- id du groupe WhatsApp une fois créé (ex.
                         -- "1234567890-1234567890@g.us") — NULL tant que
                         -- whatsapp_statut = 'aucun'
```

Chaque conversation (individuelle ou groupe) peut être liée à un groupe WhatsApp miroir —
préparé maintenant car un vrai envoi WhatsApp est prévu **en plus** de la messagerie interne
et du mail (voir §5.5), sachant que **tout n'est pas possible côté WhatsApp, surtout pour une
conversation à plusieurs membres** (créer un vrai groupe WhatsApp demande un client WhatsApp
authentifié — [Baileys](https://github.com/WhiskeySockets/Baileys) envisagé — qui n'est pas
encore branché).

- **Admin > Conversations** : une icône WhatsApp s'affiche sur la ligne d'une conversation
  **uniquement si un groupe est déjà lié** (rien sinon, pas d'icône "grisée"). Une case à
  cocher "Créer un groupe WhatsApp lié" est proposée à la fois **à la création** d'une
  conversation et **dans sa modale d'édition** — dans les deux cas, une confirmation
  utilisateur est demandée avant la création réelle (pas d'annulation possible depuis cet
  écran une fois fait).
- **Stub côté backend** (`Conversations.creer_groupe_whatsapp`, voir
  `messagerie/conversations.py`) : marque `whatsapp_statut = 'cree'` avec un id fictif — ne
  crée **aucun vrai groupe WhatsApp** pour l'instant. À remplacer par le vrai appel Baileys
  (créer un groupe avec les numéros de téléphone des membres résolus de la conversation) sans
  changer la forme des données ni l'écran Admin.
- **Pas encore fait** : l'envoi réel d'un message vers WhatsApp (canal `whatsapp` sur
  `message_deliveries`, à ajouter le jour où Baileys est branché — pour l'instant seuls
  `app`/`email` existent), et la synchronisation retour (messages envoyés *depuis* WhatsApp
  vers la conversation).

---

## 7. Charte visuelle

- **Fond** : orange clair (`#FDECD8`)
- **Texte principal** : noir / brun foncé (`#000`, `#3A2410`)
- **Accent** : orange soutenu (`#D8722A`)
- **Logo** : monogramme "Ct" (pour Contretemps) — un grand C en arc entourant un "t" italique, sur fond circulaire orange.
- **Police** : système (`system-ui`, Segoe UI, Roboto…)
- Ces valeurs sont celles **par défaut** : chaque école peut choisir son logo, son nom en image,
  son slogan, ses trois couleurs (fond, texte, accent) et sa police dans Admin > École >
  Personnalisation de l'application (§5.1.1, 2026-10-15), et le nom et l'icône de l'appli
  installée suivent, grâce à l'adresse web propre à chaque école (§2.7).
- Icônes : style Tabler Icons (traits fins, cohérents)
- Barre de navigation basse fixe, en fond orange clair légèrement plus soutenu que le fond général

---

## 8. Points restant à trancher

- **Création d'une séance de présence** : confirmé — manuelle, via un bouton "+ nouvelle séance" (pas de création automatique à l'ouverture de l'onglet). (voir §6.6)
- Détail fin des droits par rôle (ex. un prof peut-il agir sur un cours qui n'est pas le sien ?)
- Upload vidéo : **fait** — stockage direct sur le VPS (un dossier par école, voir §6.8), durée et vignette mesurées/générées côté serveur à la réception (ffmpeg). *Reste ouvert : compression à l'upload, pas encore faite (fichier stocké tel quel).*
- Notifications push : **fait** (côté PWA web) — Web Push (norme W3C, pas Capacitor/Firebase :
  pas encore d'appli Android native, voir §1) via `backend/src/notifications/` (clés VAPID,
  voir .env.example ; `pywebpush` pour chiffrer/signer chaque envoi) et `public/sw.js`
  (`push`/`notificationclick`). Déclenché par un nouveau message (messagerie/receiver.py :
  `_publier_message`) à chaque membre SAUF l'expéditeur — but explicite : joindre un appareil
  dont l'appli/l'onglet est fermé, ce qu'aucun mécanisme précédent (SSE compris, voir §5.5) ne
  permettait. Bouton "Notifications" (Profil > Paramètres) : reflète l'abonnement RÉEL de cet
  appareil (pas juste une préférence locale), demande la permission navigateur sur un vrai clic
  (jamais au chargement de la page). *Reste ouvert* : appli Android native (Capacitor + Firebase
  Cloud Messaging), si un jour elle existe — Web Push ne couvre que les navigateurs/PWA.
- Intégration HelloAsso : synchronisation ponctuelle ou temps réel via webhook ?
- Politique de confidentialité (obligatoire, données concernant des mineurs, notamment les champs santé/urgence en §6.4)
- Captures d'écran de la section 5 à reprendre entièrement une fois l'IHM adaptée (Claude Code, qui a accès à l'app réelle)
- Logo/charte : **spécifié le 2026-10-15** (Admin > École > Personnalisation de l'application,
  §5.1.1). Nom et icône de l'appli installée propres à chaque école : **spécifié le
  2026-10-15** (adresse web par école, §2.7). Reste ouvert : un domaine dédié (ex.
  `contretemps.app`) à la place de `contretemps.silvaplana.cloud`, quand le budget le permettra.
- Messagerie : le "tuyau" du groupe WhatsApp miroir est en place (statut stocké, écran Admin
  > Conversations, voir §6.9) mais **pas le vrai envoi** — reste à faire : intégrer Baileys
  (ou équivalent), créer réellement le groupe (numéros de téléphone des membres), envoyer les
  messages, gérer la synchronisation retour. *Tentative en cours* : un microservice Node.js
  (Baileys) a été développé (`whatsapp-service/`, non commité) mais la liaison par QR code n'a
  pas pu être testée (pas de téléphone dédié disponible) — repris plus tard. Écran Messagerie
  (fil de conversation, §5.5) : **fait** — migré sur le vrai backend (conversations/messages
  filtrés par appartenance réelle, statuts reçu/lu, relance mail automatique après délai, voir
  `app/relance_worker.py`) ET réception en temps réel via SSE (Server-Sent Events) : **fait** —
  un seul flux par compte connecté (`GET /comptes/{id}/messagerie/evenements`, voir
  `messagerie/evenements.py`), ouvert dès le login (voir App.jsx), pas un flux par conversation
  ouverte (sinon la LISTE des conversations elle-même ne se mettrait à jour que pour le fil
  actuellement affiché). Pub/sub en mémoire (pas de Redis, un seul worker uvicorn) — à revoir
  si jamais plusieurs process backend tournent un jour. *Reste ouvert* : rien ne prévient un
  appareil dont l'appli/l'onglet est fermé (aucun mécanisme, SSE compris, n'y survit) — ça
  demanderait de vraies notifications push (Web Push + service worker), hors scope ici.
- **Écart connu spec/implémentation** : "chaque cours a sa propre conversation de groupe
  automatique à sa création" (§6.9, ✅ confirmé) n'est pour l'instant câblé que dans le seed de
  démo (`app/seed.py`), pas dans `CoursService.create()` lui-même — une école réelle qui crée
  un cours n'obtient pas encore sa conversation automatiquement.
- **Vraie authentification (§2.2, §6.3ter)** : **spécifiée le 2026-10-01**, pas encore
  implémentée. Mot de passe par email, invitation, mot de passe oublié par mail, jeton de
  session de 30 jours, recherche du compte dans toutes les écoles, suppression des codes
  d'accès, lien profond Android. Remplace les deux points ci-dessous (« Code oublié ? » et
  limite du RBAC sans session).
- **"Code oublié ?"** (écran de connexion) : **remplacé le 2026-09-21 par un simple message**,
  puis par « Mot de passe oublié ? » le 2026-10-01 (voir §2.2). Historique : identifiant → si admin, question de
  récupération (`code_recuperation`, §6.3) et connexion directe si la réponse est bonne ; si
  professeur/élève, pas de libre-service — juste le contact du (premier) admin de l'école à
  qui demander directement. *Reste ouvert* : pas d'écran pour qu'un admin change son propre
  `code_recuperation` après coup en libre-service (en revanche, un Owner peut désormais le
  modifier POUR un autre admin, voir §2.4 — gestion multi-admin, spécifiée mais pas encore
  implémentée).
- **Gestion multi-admin / Owner (§2.4)** : spécifiée le 2026-09-21, livrée en 4 étapes.
  - **Étape 1, faite** : rôles cumulables (§6.3bis) — table `roles_compte`, migration des
    comptes existants (Owner = plus ancien admin de chaque école), fonctions centrales
    `isEleve`/`isProf`/`isAdmin`/`isOwner` côté serveur et côté écran.
  - **Étape 2, faite** : RBAC serveur (`backend/src/comptes/rbac.py`). `require_admin` sur
    toutes les routes de l'onglet Admin (élèves, contacts, import, profs, cours, école,
    exports, sauvegardes, usage vidéo, export des inscriptions, groupes de messagerie,
    modification d'un compte), `require_owner` prêt pour l'étape 3. L'appelant est
    identifié par l'en-tête `X-Compte-Id`, ajouté à chaque requête vers l'API par
    `frontend/src/api/identite.js`. **Deux fuites corrigées au passage** : la liste
    publique des écoles (`GET /ecoles`, lue avant la connexion) renvoyait les 3 codes
    d'accès, code admin compris ; les routes de comptes renvoyaient le code de récupération
    des admins (qui suffit à se connecter en admin via "Code oublié ?"). Désormais : nom et
    code postal seulement pour la liste publique, codes réservés aux admins
    (`GET /ecoles/{id}`), code de récupération jamais renvoyé (seulement s'il est défini).
    **Hors périmètre de l'étape 2** (routes partagées avec les profs/élèves, inchangées) :
    Présence, messages, lectures de listes. Chorégraphies et vidéos sont protégées depuis
    le 2026-10-03 (§5.3). `POST /ecoles` (création
    d'école) et `POST /messagerie/relancer` (toutes écoles) restent ouvertes : elles
    relèvent du Superuser (étape 4).
  - **Étape 3, faite** : tableau des administrateurs et ses modales (module
    `backend/src/administrateurs/`, `frontend/src/screens/admin/AdministrateursTableau.jsx`).
    Règles des rôles appliquées par le serveur (`Comptes.ajouter_role`/`retirer_role`) :
    owner ⇒ admin, élève jamais professeur, au moins un Owner par école — y compris quand un
    professeur-admin Owner est supprimé depuis Admin > Profs (refusé s'il est le dernier).
  - **Élève-admin (§2.4), fait** : promotion d'un élève depuis le tableau des
    administrateurs ; droits d'admin actifs seulement avec le code Admin (jeton signé de
    portée "admin", `securite/jetons.py`, vérifié par `comptes/rbac.py`).
- **Superuser (§2.5)** : **fait** (étape 4 de la gestion multi-admin) — rôle `superuser`,
  `isSuperuser`, `require_superuser` (création d'école, relance des messages de toutes les
  écoles), commande serveur de création, mot de passe haché, jeton signé de 12 h vérifié à
  chaque requête, connexion par le formulaire habituel, sélecteur d'école. Migration
  `b787f0a65803` : `comptes.ecole_id` et `famille_id` optionnels (Superuser sans école).
- **Saisons (§2.6, §5.1.1, §6.1bis)** : spécifiées le 2026-09-23, livrées en 4 étapes.
  - **Étape 1, faite** : table `saisons`, `saison_id` sur les tables racines, migration
    (données actuelles → saison `2026-2027`), rattachement automatique des nouvelles lignes
    (`backend/src/saisons/automatique.py`).
  - **Étape 2, faite** (serveur seulement, `backend/src/saisons/portee.py`) :
    - filtre central : toute lecture ne voit que la saison courante de chaque école, ou la
      saison demandée dans l'en-tête `X-Saison-Id` (réservé aux admins de l'école, contrôlé
      par `compte_appelant`) ;
    - verrou central : toute écriture hors de la saison courante est refusée (403 « saison
      en lecture seule »), y compris sur les tables enfants (présences, vidéos, messages...)
      et les tables de liaison ;
    - connexion limitée à la saison courante. Une fiche d'une ancienne saison reçoit un 409
      `{"code": "nouvelle_saison", "compte_id": ...}` si la personne a été reprise
      (`comptes.compte_precedent_id`), sinon un 401 `{"code": "hors_saison"}`.
      `GET /comptes/{id}/fiche-courante` donne la fiche à reprendre ;
    - sauvegarde et restauration technique de toutes les saisons (onglet « Saisons ») ;
    - usage vidéo : saison affichée + `total_toutes_saisons_*`.
  - **Étape 3, faite** (serveur, `backend/src/saisons/gestion.py` et `receiver.py`) :
    `GET /ecoles/{id}/saisons` (de la plus récente à la plus ancienne, `courante`),
    `POST /ecoles/{id}/saisons` (nom, dates, `dupliquer_profs/cours/eleves`, chacune
    exigeant la précédente ; renvoie la nouvelle fiche de l'admin qui crée) et
    `PUT /ecoles/{id}/saisons/courante` (nom et dates), réservées aux admins. Recopie :
    admins toujours (rôles admin/owner seulement si leurs autres cases ne sont pas cochées),
    familles, fiche élève sans le paiement, contacts, cours avec horaires, profs et élèves.
    Jamais : présences, chorégraphies, vidéos, conversations, correspondances d'import,
    inscriptions. Le libellé « AAAA-AAAA » des inscriptions (échéances, PDF, fichier des
    nouvelles inscriptions) vient des dates de la saison courante, plus de la date du
    jour. *Reste* : le formulaire public (`frontend-inscription/src/saison.js`) affiche
    encore un libellé calculé sur la date du jour.
  - **Étape 4, faite** (écran) :
    - section Saison d'Admin > École (`SaisonsSection.jsx`) et son panneau ;
    - saison affichée gardée en mémoire par l'appli (`api/saison.js`), donc un
      rechargement ramène toujours à la saison courante. Elle est envoyée dans l'en-tête
      `X-Saison-Id` (`api/identite.js`) ;
    - consultation d'une ancienne saison : bandeau « lecture seule » avec « Revenir à la
      saison courante ». Toutes les données sont rechargées. Les boutons « + », les
      poubelles, les crayons et la zone de saisie des messages sont masqués (CSS
      `.app--lecture-seule`) ; une écriture refusée par le serveur affiche un message et
      recharge les données ;
    - bascule automatique vers la nouvelle fiche : à la création de la saison, sur un
      409 du serveur, à la reprise de session et au retour dans l'appli. Les
      notifications de l'appareil suivent. Une personne non reprise est déconnectée ;
    - usage vidéo : saison affichée + toutes saisons.
    - suppression d'une saison (`DELETE /ecoles/{id}/saisons/{saison_id}`, admins) :
      sauvegarde technique préalable, fiches de la saison suivante reliées à la saison
      d'avant (`compte_precedent_id`), l'admin qui supprime la courante bascule sur sa fiche
      de la saison précédente.
    *Reste* : en consultation, une conversation privée d'une ancienne saison s'affiche
    sous le nom d'un seul de ses deux membres (l'admin n'en fait pas partie).
- **Retrait progressif du mode maquette (demande)** : le bouton "Voir une maquette" a été
  retiré de l'écran de connexion (devenu inutile maintenant que le mode réel fonctionne) — mais
  `api/mode.js` et les branches maquette de chaque `api/<domaine>.js` existent toujours.
  Objectif à terme : les supprimer entièrement une fois tous les domaines validés en réel
  (il ne reste que l'écran Messagerie, voir plus haut).
