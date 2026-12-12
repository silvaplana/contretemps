# AppBase — Module `alerts` (Alertes)

Version 0.1 du 10 décembre 2026. Décisions de Seb des 8 et 10 décembre 2026 (fil « Maquette : module
Alertes »). Maquette validée : https://claude.ai/artifact/DYCRiLH4qrjN1NrzNPEDaV ; l'écran la suit
exactement.

## 1. Ce que fait le module

Prévenir les administrateurs de l'école quand quelque chose arrive (un impayé, un nouvel adhérent…)
ou à une date et une heure choisies. Pour chaque **thème** et chaque **administrateur**, on choisit
**comment** il est prévenu : **Mail**, **Bandeau appli** (un bandeau dans l'appli ouverte), **Notification** (la
notification du téléphone, même appli fermée). « Appli » et « Externe » jusqu'au 12 décembre 2026 (Seb).

**Toujours là**, dans toutes les écoles, sans case dans Fonctionnalités (Seb, 10 décembre 2026 :
c'est une partie d'Admin, pas un onglet du bas ; module technique, `technical=True`). Il ne dépend
d'aucun autre module ; ses thèmes viennent des modules allumés (§3).

## 2. Écran : Admin › École › Alertes

Une section de plus dans Admin › École, **juste sous Administrateurs**, dépliable et fermée par défaut
comme les autres. Visible de tous les administrateurs de l'école.

- Une ligne « Touchez une case pour choisir : mail, bandeau appli, notification. »
- Un **tableau** : un thème par ligne, un administrateur par colonne. Colonne = prénom ; quand deux
  administrateurs ont le même prénom : « Prénom N. » (initiale du nom).
- Chaque case montre une pastille grise par alerte allumée (« Mail », « Bandeau appli », « Notification »), ou
  « Choisir… » quand rien n'est allumé : les mêmes pastilles que la colonne Groupes d'Administrateurs
  (Seb, 10 décembre 2026 : pas de cases encadrées). La toucher ouvre en bas de l'écran « Thème · Prénom Nom », la phrase du thème,
  et trois **coches** **Mail / Bandeau appli / Notification** (Seb, 12 décembre : de simples coches, pas
  de grosses touches ; pas de SMS, qui serait payant). Toucher à côté
  referme. Chaque changement est enregistré tout de suite, avec **Annuler** pendant 10 s.
- La coche **Notification** est grisée, avec « pas activée sur son téléphone » dessous, quand la personne
  n'a activé les notifications sur aucun de ses appareils.
- Qui règle quoi : chaque administrateur règle **sa colonne** ; l'**administrateur principal** (et le
  Super User) règle **toutes les colonnes**. Les autres cases s'ouvrent en lecture seule.
- Un nouvel administrateur n'a rien d'allumé.

### 2.1 Une seule fois, à un jour et une heure

« + Ajouter une alerte » ouvre d'abord la description (§2.2) ; le lien **« Ou une seule fois, à un jour
et une heure »** ouvre la feuille « Nouvelle alerte » : « Tous les administrateurs la voient ; chacun choisit
comment être prévenu. » ; **Quoi** (texte), **Jour**, **Heure** (heure de Paris, 9 h 00 par défaut,
jour = demain), le **niveau** **Info** (jaune, par défaut) ou **Alerte** (rouge) en deux ronds à cocher, les trois coches
(Bandeau appli et Notification allumées par défaut), bouton **Ajouter**.

L'alerte devient une **ligne du tableau**, publique pour tous les administrateurs (Seb, 8 décembre),
avec « 15 déc. 9 h » sous son nom. Celui qui l'ajoute a ses alertes choisies ; les autres partent de
rien et allument leur case comme pour un thème. Une case de cette ligne ouvre aussi **Supprimer
l'alerte** (Annuler 10 s). Une alerte passée reste dans le tableau jusqu'à ce qu'on la supprime.

### 2.2 Alerte décrite avec ses mots

Seb, 12 décembre 2026, maquette validée https://claude.ai/artifact/MNVVDq25b34SBzkz44yHS6, sur le
modèle des consignes du Prévisionnel. **« + Ajouter une alerte »** remplace le tableau par « Nouvelle
alerte » (← Alertes pour revenir) :

1. Un champ « Décrivez quand prévenir, et de quoi. » (exemples dessous), bouton **Envoyer**.
2. L'appli répond **« J'ai compris : … »** (jour, heure de Paris, zone…), les deux prochaines dates
   (« Prochaine : samedi 6 février 2027, 9 h · Dans 2 semaines : Vacances d'hiver »), et **« Coût de
   cette demande : 0,011 € »**. « Voir la formule » montre le Python (pour les curieux).
3. Pas tout à fait ? On répond dessous, **Corriger** : l'appli redit ce qu'elle a compris, avec le
   coût de cette nouvelle demande. Sinon, niveau **Info / Alerte** et **Valider**.
4. Validée, l'alerte devient une ligne du tableau (sous son nom : ce qu'elle a compris), publique comme
   au §2.1 ; Supprimer l'alerte depuis une de ses cases.

Fonctionnement : l'assistant (Opus 5.5, effort bas) écrit une fonction `alertes(donnees, p)` qui rend
les alertes d'une période `[{date, heure, texte}]`. Elle tourne dans le bac à sable des prévisionnels
(`finances/sandbox.py`). Validée, elle est gardée en base et **rejouée chaque jour par l'appli, sans
rappeler l'assistant** : seules la description et chaque correction coûtent. Ce coût est noté au
poste **« Alertes décrites »** d'Admin › École › Usage des ressources (et compte dans le plafond
mensuel de l'assistant). Si la demande a besoin d'une donnée que l'appli ne donne pas, « J'ai compris »
dit laquelle et il n'y a rien à valider.

Données données à la formule : la période, l'académie et la zone de l'école (d'après son code postal),
les **vacances scolaires** des zones A, B et C (calendriers officiels 2026-2027 et 2027-2028, dans
`alerts/calendar_fr.py`, à compléter chaque année). D'autres données (impayés, soldes…) viendront à
la demande.

## 3. Thèmes

Un module déclare ses thèmes (`alert_topics` de son `Module`, spec/core.md §9 bis) : une clé, un nom,
une phrase « quand », et son **niveau** : **Alerte** (bandeau rouge, « Alerte » en rouge sous le nom
dans le tableau) ou **Info** (bandeau jaune) ; Seb, 12 décembre 2026 : deux niveaux bien distincts.
Le tableau montre les thèmes des modules allumés, dans l'ordre des modules,
puis les alertes ajoutées (§2.1) par date.

HelloAsso (spec/modules/helloasso.md) :

| Clé | Thème | Quand | Niveau |
| --- | --- | --- | --- |
| `helloasso.unpaid` | Impayé | Un versement HelloAsso est refusé. | Alerte |
| `helloasso.unpaid_follow_up` | Suivi d'impayé | L'adhérent répond à la relance ou régularise. | Alerte |
| `helloasso.new_member` | Nouvel adhérent | Une inscription arrive par HelloAsso. | Info |
| `helloasso.payout` | Versement HelloAsso vers le compte | HelloAsso verse l'argent des adhésions sur le compte. | Info |

Branchés le 10 décembre 2026 (étape 3), vus par la synchronisation HelloAsso (toutes les 5 minutes,
saison en cours ; jamais à la première lecture d'une adhésion, pour ne pas tout annoncer d'un coup) :

- **Impayé** : un versement passe à refusé. « Impayé : Léa Martin » · « 2e versement refusé (45,00 €) ».
- **Suivi d'impayé** : un versement refusé passe à payé sur HelloAsso (« a régularisé sur HelloAsso
  (45,00 €) ») ; une réponse en un clic de la relance (« a répondu : « J'arrête le club » »), une fois
  pour deux clics pareils ; un paiement par le lien de paiement (« a payé par carte… »).
- **Nouvel adhérent** : une adhésion vue pour la première fois, non résiliée. « Nouvel adhérent : Léa
  Martin » · sa formule.
- **Versement HelloAsso vers le compte** : des paiements passent à « versés » ; un seul message par
  jour de versement. « Versement HelloAsso : 1 240,00 € » · « versé sur le compte le 10 déc. ».

Un module prévient par `core.alert(db, organisation, thème, titre, détail)` ; le worker de relance
branche les mêmes thèmes sur sa synchronisation.

## 4. Envoi

- **Mail** : au mail de la fiche de l'administrateur, au nom de l'école ; objet = « Thème : détail ».
- **Bandeau appli** : un bandeau **rouge (Alerte) ou jaune (Info), tout en haut de l'appli ouverte, au-dessus de l'en-tête** (cloche,
  texte blanc ; Seb, 12 décembre 2026, maquette https://claude.ai/artifact/6A5UVEysB2psPGpCHcoosC),
  quel que soit l'onglet (« Texte · 15 déc. 9 h »), plusieurs empilés,
  relu chaque minute et au retour dans l'appli ; ✕ le ferme pour de bon. **Voir** (ouvre l'écran
  concerné, et ferme le bandeau) : Impayé et Suivi d'impayé → Admin › À encaisser ; Nouvel adhérent →
  Admin › Élèves ; pas de « Voir » pour un versement ni pour une alerte ajoutée.
- **Notification** : la notification push (spec/SPEC.md §8), sur tous ses appareils abonnés.
- Une alerte ajoutée (§2.1) part à son jour et son heure, une seule fois (le worker de relance
  regarde chaque minute), à chaque administrateur actuel qui a allumé sa case. Un canal en échec
  n'empêche pas les autres ; l'alerte n'est pas renvoyée.

## 5. Données

- `alert_choices` : (organisation, compte, thème) → canaux (`mail`, `app`, `push`). Pas de ligne =
  rien d'allumé. Thème d'une alerte ajoutée : `reminder:<id>`.
- `alert_reminders` : organisation, texte, niveau (`urgent`), échéance (UTC), auteur, envoyée le.
- `alert_rules` : les alertes décrites (§2.2) : organisation, nom, description, « J'ai compris »,
  formule, niveau, auteur ; jour de la dernière lecture de la formule et alertes du jour encore à
  envoyer. Thème : `rule:<id>`.
- `alert_notices` : les bandeaux du canal Bandeau appli (organisation, compte, texte, niveau (`urgent`), écran de « Voir »
  `onglet:sous-onglet`, fermé le).

## 6. Étapes

1. **Écran et réglages** (#506, en ligne le 10 décembre) : tableau, feuille Mail / Appli / Notification,
   droits, « + Ajouter une alerte », supprimer.
2. **Envoi des alertes ajoutées** à leur jour et leur heure (mail, bandeau, push) ; module toujours là
   (#507, en ligne le 10 décembre).
3. **Les quatre thèmes HelloAsso** branchés sur leurs événements (§3) (#508, en ligne le 10 décembre).
4. **« Voir »** sur le bandeau (§4).
5. **Bandeau rouge tout en haut**, au-dessus de l'en-tête (#510, en ligne le 12 décembre), puis **deux
   niveaux** Alerte (rouge) / Info (jaune), coches au lieu des grosses touches.
6. **Alertes décrites avec ses mots** (§2.2).
