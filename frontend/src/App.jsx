import { useEffect, useRef, useState } from 'react'
import './App.css'
import * as authApi from './api/auth.js'
import * as modulesApi from './api/modules.js'
import { MODULES } from './app/modules.js'
import * as apparenceApi from './api/apparence.js'
import * as choregraphiesApi from './api/choregraphies.js'
import * as comptesApi from './api/comptes.js'
import * as conversationsApi from './api/conversations.js'
import * as coursApi from './api/cours.js'
import * as elevesApi from './api/eleves.js'
import * as journalAppli from './utils/journalAppli.js'
import { reessayer } from './utils/reessayer.js'
import * as installationApi from './api/installation.js'
import * as messagesApi from './api/messages.js'
import * as notificationsApi from './api/notifications.js'
import * as presenceApi from './api/presence.js'
import * as profsApi from './api/profs.js'
import * as saisonApi from './api/saison.js'
import * as saisonsApi from './api/saisons.js'
import * as sessionApi from './api/session.js'
import { effacerFrappe, signalerFrappeRecue } from './utils/frappeIndicateur.js'
import { lienRecu, oublierLienRecu } from './utils/lienRecu.js'
import { PARTAGE_ENTRANT, useEnvoyerA } from './utils/envoyerA.js'
import { DOCS_AU_CHARGEMENT } from './modules/documents/lienDocs.js'
import { ESSAI_AU_CHARGEMENT } from './modules/trials/lienScan.js'
import { useMessagesEnvoyes } from './utils/messageOutbox.js'
import { appliquerEtatConnexion, initialiserPresence } from './utils/presenceEnLigne.js'
import { chargerTauxChange } from './utils/euros.js'
import { useTeleversementsTermines } from './utils/videoUploads.js'
import BandeauInstallation from './components/BandeauInstallation.jsx'
import BandeauMiseAJour from './components/BandeauMiseAJour.jsx'
import LigneChargement from './components/LigneChargement.jsx'
import BandeauNotifications from './components/BandeauNotifications.jsx'
import BottomNav from './components/BottomNav.jsx'
import Header from './components/Header.jsx'
import Logo from './components/Logo.jsx'
import { ongletCalcule, ongletsAvec, TABS } from './data/nav.js'
import { aUnDesRoles, isAdmin, isEleve, isOwner, isProf, isSuperuser, isTresorier } from './data/roles.js'
import AdminScreen from './screens/admin/AdminScreen.jsx'
import ChoixEcoleScreen from './screens/ChoixEcoleScreen.jsx'
import ChoregraphieScreen from './screens/ChoregraphieScreen.jsx'
import CreerMotDePasseScreen from './screens/CreerMotDePasseScreen.jsx'
import DocsScreen from './screens/DocsScreen.jsx'
import AssistantGlobal from './modules/documents/AssistantGlobal.jsx'
import { useAssistantGlobal } from './modules/documents/assistantGlobal.js'
import HeuresScreen from './screens/HeuresScreen.jsx'
import InstallationScreen from './screens/InstallationScreen.jsx'
import LoginScreen from './screens/LoginScreen.jsx'
import MessagerieScreen from './screens/MessagerieScreen.jsx'
import PresenceScreen from './screens/PresenceScreen.jsx'
import ProfilScreen from './screens/ProfilScreen.jsx'
import Financier from './modules/notes-frais/Financier.jsx'
import Blog, { blogDuRetourInstagram } from './modules/publications/Blog.jsx'
import * as publicationsApi from './modules/publications/api.js'
import * as publicationsPartage from './modules/publications/partage.js'
import Sparring from './modules/session-clips/Sparring.jsx'
import FfstOnglet from './modules/ffst/FfstOnglet.jsx'
import useNouveaux from './modules/session-clips/useNouveaux.js'
import useMailNonLus from './modules/mail/useMailNonLus.js'
import MesNotesDeFrais from './modules/notes-frais/MesNotesDeFrais.jsx'
import SupervisionScreen from './screens/SupervisionScreen.jsx'

// Rôle Admin, Professeur ou Élève selon le compte connecté (voir
// spec/SPEC.md). Toutes les données viennent du vrai backend via
// api/<domaine>.js (voir api/README.md) — plus de mode maquette.
// Aucune école choisie : avant la connexion, et pour le Superuser (§2.5)
// tant qu'il n'a pas choisi dans quelle école intervenir.
const ECOLE_VIDE = {
  id: null,
  nom: '',
  codePostal: '',
}

// Page rechargée (F5, ou rechargement auto après une mise en ligne) : ce
// n'est pas une ouverture de l'appli, on reste sur l'onglet affiché
// (option « L'appli affiche toujours <blog> à son ouverture », Seb
// 10 novembre).
const RECHARGEMENT = performance.getEntriesByType?.('navigation')?.[0]?.type === 'reload'

// Onglet sur lequel ouvrir l'appli : le dernier affiché sur cet appareil
// (voir api/session.js), s'il est permis à ce profil ; sinon les messages.
function ongletDeDepart(compte) {
  const dernier = sessionApi.lireEcran('onglet')
  // Un blog : vérifié quand les blogs de l'école sont lus.
  if (ongletCalcule(dernier)) return dernier
  const tab = TABS.find((t) => t.key === dernier)
  return tab && aUnDesRoles(compte, tab.roles) ? tab.key : 'messagerie'
}

function App() {
  const [loggedIn, setLoggedIn] = useState(false)
  // Écran plein écran d'installation (voir screens/InstallationScreen.jsx) —
  // recalculé (voir onLogin plus bas ET l'effet de restauration ci-dessous)
  // à chaque arrivée dans l'appli, connexion explicite OU reconnexion
  // silencieuse via la session mémorisée (voir api/session.js) — les deux
  // comptent : désinstaller l'appli n'efface PAS cette session (mécanismes
  // indépendants, bug signalé le 2026-09-22), donc rouvrir après
  // désinstallation redonne une session restaurée, pas un vrai écran de
  // connexion. Ne s'affiche que si l'appli n'est pas déjà installée et que
  // "Ne plus me demander" n'a jamais été coché sur cet appareil.
  const [installationAMontrer, setInstallationAMontrer] = useState(false)
  // Arrivée dans Chrome par transfert direct (voir l'effet de restauration
  // ci-dessous et api/installation.js : compteDepuisHandoff) — demande
  // utilisateur du 2026-09-23 : pas un 2e écran plein écran bloquant juste
  // après avoir déjà dû choisir Chrome, direct dans l'appli fonctionnelle
  // avec juste un bandeau non bloquant (voir BandeauInstallation.jsx) pour
  // le clic que Chrome exige quand même pour le vrai geste d'installation.
  const [bandeauInstallationAMontrer, setBandeauInstallationAMontrer] = useState(false)
  // Repart du dernier onglet affiché sur cet appareil (voir api/session.js).
  const [activeTab, setActiveTab] = useState(() => {
    // Arrivé par un lien vers un fichier des Docs (modules/documents/lienDocs.js).
    if (DOCS_AU_CHARGEMENT) return 'docs'
    // QR code d'essai lu avec l'appareil photo (modules/trials/lienScan.js).
    if (ESSAI_AU_CHARGEMENT) return 'admin'
    const dernier = sessionApi.lireEcran('onglet')
    return TABS.some((t) => t.key === dernier) || ongletCalcule(dernier) ? dernier : 'messagerie'
  })
  useEffect(() => {
    // Seuls les onglets de la barre du bas sont retenus (pas l'écran Heures).
    if (TABS.some((t) => t.key === activeTab) || ongletCalcule(activeTab)) sessionApi.sauvegarderEcran('onglet', activeTab)
  }, [activeTab])
  // Texte à envoyer avec « Envoyer à… » de la messagerie : partagé depuis
  // une autre appli ou envoyé par un autre module (voir utils/envoyerA.js).
  // Ouvre la messagerie, aussi juste après la connexion.
  const [partage, setPartage] = useState(PARTAGE_ENTRANT)
  useEnvoyerA(setPartage)
  // Compte réellement connecté (voir api/auth.js : `resultat.compte`) —
  // toujours renseigné une fois `loggedIn` vrai (voir onLogin ci-dessous).
  // Le repli `activeUser` ci-dessous (objet vide) ne sert qu'à ce que le
  // rendu qui précède l'écran de connexion (coursDuProfil, etc., voir plus
  // bas) ne plante pas AVANT ce premier login.
  const [compteReel, setCompteReel] = useState(null)
  useEffect(() => {
    if (partage && compteReel) setActiveTab('messagerie')
  }, [partage, compteReel])
  const activeUser = compteReel ?? { id: null, type: null, nom: '', prenom: '', initiales: '' }
  // Taux dollar -> euro pour afficher les coûts d'IA (une fois par session).
  useEffect(() => {
    if (compteReel?.id) chargerTauxChange()
  }, [compteReel?.id])
  // « Ouvrir dans Docs » depuis un autre onglet (Financier › Documents de
  // l'AG) : même chemin que le lien d'une bulle de la messagerie.
  // Avec retour, fermer l'aperçu ramène à l'onglet de départ (Bilan…).
  const ongletRetour = useRef(null)
  useEffect(() => {
    const ouvrir = (e) => {
      const { id, retour } = e.detail ?? {}
      setActiveTab((avant) => {
        ongletRetour.current = retour ? avant : null
        return 'docs'
      })
      setTimeout(() => window.dispatchEvent(new CustomEvent('dx-ouvrir', { detail: { id, retour } })), 0)
    }
    const revenir = () => {
      if (ongletRetour.current) setActiveTab(ongletRetour.current)
      ongletRetour.current = null
    }
    // Un autre onglet demandé (Admin › École › Connexions, app/connexions.js).
    const ouvrirOnglet = (e) => setActiveTab(e.detail)
    window.addEventListener('app-ouvrir-docs', ouvrir)
    window.addEventListener('app-retour', revenir)
    window.addEventListener('app-ouvrir-onglet', ouvrirOnglet)
    return () => {
      window.removeEventListener('app-ouvrir-docs', ouvrir)
      window.removeEventListener('app-retour', revenir)
      window.removeEventListener('app-ouvrir-onglet', ouvrirOnglet)
    }
  }, [])
  useEffect(() => {
    if (activeTab !== 'docs') ongletRetour.current = null
  }, [activeTab])

  // Session persistante (voir spec §2.2, api/session.js) : au tout
  // premier rendu, on ne sait pas encore s'il y a un profil à restaurer
  // (localStorage, vérifié via le backend — voir authApi.restaurerSession)
  // — `restaurationEnCours` évite d'afficher un flash de l'écran de
  // connexion pendant cette (courte) vérification. Un compte introuvable
  // (supprimé depuis, etc.) efface l'entrée sauvegardée et retombe
  // normalement sur l'écran de connexion.
  const [restaurationEnCours, setRestaurationEnCours] = useState(true)
  // Lien reçu par mail (invitation ou mot de passe oublié, spec §2.2) :
  // l'appli s'ouvre sur « Créer mon mot de passe », quelle que soit la
  // session mémorisée sur cet appareil.
  const [jetonLien, setJetonLien] = useState(lienRecu)
  useEffect(() => {
    // Lien reçu par mail : pas de reprise de session en parallèle (elle
    // pourrait échouer APRÈS la connexion par le lien et l'effacer).
    if (jetonLien) {
      // Même détection de désinstallation que plus bas (bug signalé le
      // 2026-10-01 : appli désinstallée, arrivée par un lien reçu par mail,
      // l'écran d'installation n'était pas proposé — « Ne plus me
      // demander » datait de l'ancienne installation et n'était remis à
      // zéro que sur le chemin de la reprise de session). Ici on ne touche
      // pas à la session : la connexion par le lien la remplace.
      if (installationApi.sessionEtaitLieeInstallation() && !installationApi.estInstallee()) {
        installationApi.estToujoursInstalleeSelonNavigateur().then((toujoursInstallee) => {
          if (toujoursInstallee !== true) {
            installationApi.oublierLienInstallation()
            installationApi.oublierNeJamaisDemander()
          }
        })
      }
      setRestaurationEnCours(false)
      return
    }
    // Arrivée depuis un AUTRE navigateur via "Lancer l'installation" (voir
    // api/installation.js: ouvrirDansChrome/compteDepuisHandoff, demande
    // utilisateur du 2026-09-23 : "on sait que le login est réussi", pas la
    // peine de repasser par LoginScreen) — prioritaire sur la session
    // mémorisée localement, qui ne peut de toute façon pas exister sur un
    // navigateur fraîchement arrivé ici pour la première fois.
    const compteIdHandoff = installationApi.compteDepuisHandoff()
    // Le jeton de session voyage avec (spec §2.2) : sans lui, Chrome ne
    // serait pas connecté.
    if (compteIdHandoff != null) sessionApi.ouvrirSession(compteIdHandoff, installationApi.jetonDepuisHandoff())
    const compteId = compteIdHandoff ?? sessionApi.lireCompteSauvegarde()
    if (!compteId) {
      setRestaurationEnCours(false)
      return
    }
    async function verifierPuisRestaurer() {
      // Désinstallation probable (demande utilisateur du 2026-09-22) :
      // cette session a déjà tourné en standalone (voir
      // marquerSessionLieeInstallation ci-dessous) mais ne l'est plus
      // maintenant — sauf si le navigateur confirme que l'appli est
      // encore installée ailleurs (voir api/installation.js). Une
      // session qui n'a JAMAIS tourné en standalone (utilisée seulement
      // au navigateur), OU qui vient d'un transfert tout juste reçu (voir
      // compteIdHandoff, sans historique local par définition), n'est
      // jamais concernée.
      if (
        compteIdHandoff == null &&
        installationApi.sessionEtaitLieeInstallation() &&
        !installationApi.estInstallee()
      ) {
        const toujoursInstallee = await installationApi.estToujoursInstalleeSelonNavigateur()
        if (toujoursInstallee !== true) {
          sessionApi.effacerCompteSauvegarde()
          installationApi.oublierLienInstallation()
          // "Ne plus me demander" n'a de sens que par rapport à
          // l'installation en cours (demande utilisateur du 2026-09-23) :
          // une désinstallation remet la question à zéro, même si elle
          // avait déjà été cochée avant.
          installationApi.oublierNeJamaisDemander()
          setRestaurationEnCours(false)
          return
        }
      }
      if (installationApi.estInstallee()) installationApi.marquerSessionLieeInstallation()

      // Saisons (spec §2.6) : la fiche mémorisée peut dater d'une saison
      // terminée depuis. Si la personne a été recopiée dans la saison
      // courante, on reprend directement sa nouvelle fiche, sans
      // reconnexion (décision utilisateur du 2026-09-24) ; sinon la
      // restauration échoue plus bas et ramène à l'écran de connexion.
      const idCourant = (await comptesApi.ficheCourante(compteId).catch(() => null)) ?? compteId
      if (idCourant !== compteId && sessionApi.lireCompteSauvegarde() !== null) {
        sessionApi.sauvegarderCompte(idCourant)
      }

      // Serveur injoignable au réveil du téléphone ou pendant une mise en
      // ligne : on réessaie, et la session n'est effacée que sur un vrai
      // refus du serveur (Seb, 20/11/2026).
      reessayer(() => authApi.restaurerSession(idCourant))
        .then(({ compte, ecole: ecoleRestauree }) => {
          if (idCourant !== compteId) notificationsApi.transfererAbonnement(compte.id)
          setCompteReel(compte)
          setEcole(ecoleRestauree ?? ECOLE_VIDE)
          // Onglet retenu mais plus permis à ce profil (rôle retiré...) :
          // retour aux messages.
          setActiveTab(ongletDeDepart(compte))
          if (!RECHARGEMENT) ouvrirSurLesActus(ecoleRestauree?.id)
          setLoggedIn(true)
          const proposerInstallation = !installationApi.estInstallee() && !installationApi.neJamaisDemander()
          if (compteIdHandoff != null) {
            // Arrivée par transfert (voir plus haut) : direct dans l'appli
            // fonctionnelle (demande du 2026-09-23 : "pas dans l'écran
            // d'installation, dans l'appli"), le bandeau non bloquant
            // (BandeauInstallation.jsx) propose l'installation par-dessus
            // plutôt qu'un 2e écran plein écran juste après avoir déjà dû
            // choisir Chrome. Mémorisée tout de suite (pas d'écran
            // Oui/Non à traiter sur ce chemin, voir onContinuer plus bas
            // pour l'autre cas).
            sessionApi.sauvegarderCompte(compte.id)
            setBandeauInstallationAMontrer(proposerInstallation)
          } else {
            // Même logique que la connexion explicite (voir onLogin plus
            // bas) : une session restaurée compte aussi comme "connexion"
            // pour cette invitation (bug signalé le 2026-09-22) — la
            // session n'est cela dit mémorisée pour de bon qu'une fois
            // cette invitation traitée (voir onContinuer plus bas), jamais
            // ici.
            setInstallationAMontrer(proposerInstallation)
          }
        })
        .catch((erreur) => {
          if (erreur?.definitive) sessionApi.effacerCompteSauvegarde()
        })
        .finally(() => {
          if (compteIdHandoff != null) installationApi.oublierHandoff()
          setRestaurationEnCours(false)
        })
    }
    verifierPuisRestaurer()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // "Ma famille" (Profil) et "Changer de profil" (Header) : la vraie
  // famille du compte réel connecté (voir api/comptes.js : listerFamille).
  const [familleReelle, setFamilleReelle] = useState([])
  useEffect(() => {
    if (compteReel) comptesApi.listerFamille(compteReel.id).then(setFamilleReelle)
    else setFamilleReelle([])
    // Volontaire : seul l'id doit déclencher un refetch, pas chaque patch
    // de mettreAJourActiveUser (email/téléphone/code de récupération) qui
    // change l'identité de l'objet `compteReel` sans changer de compte.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id])

  // Profil > crayon email/téléphone (admin, voir ProfilScreen.jsx) —
  // persiste côté backend puis met à jour l'affichage sans attendre une
  // reconnexion.
  async function mettreAJourActiveUser(patch) {
    await comptesApi.modifier(activeUser.id, patch)
    setCompteReel((u) => ({ ...u, ...patch }))
  }

  // Admin › École › Fonctionnalités : la barre suit tout de suite, le
  // serveur garde l'ordre pour l'école.
  async function rangerOnglets(ordre) {
    const avant = ordreOnglets
    setOrdreOnglets(ordre)
    try {
      setOrdreOnglets(await modulesApi.rangerOnglets(ecole.id, ordre))
    } catch (e) {
      setOrdreOnglets(avant)
      throw e
    }
  }

  function logout() {
    saisonApi.consulterSaison(null)
    setCompteReel(null)
    setLoggedIn(false)
    // Déconnexion volontaire : n'importe qui rouvrant l'appli sur cet
    // appareil doit retomber sur l'écran de connexion, pas être
    // reconnecté tout seul (voir api/session.js).
    sessionApi.effacerCompteSauvegarde()
  }

  // Écran "Comptage d'heures" (voir spec §5.7) : pas un onglet de nav
  // principal, ouvert depuis Admin > Professeurs ou Profil > "Mes heures" —
  // on retient qui consulter et où revenir au clic sur "Retour".
  const [heuresProfId, setHeuresProfId] = useState(null)
  const [heuresRetour, setHeuresRetour] = useState('profil')
  function openHeures(profId, retour) {
    setHeuresProfId(profId)
    setHeuresRetour(retour)
    setActiveTab('heures')
  }

  // Données "métier", possédées ici et redescendues aux écrans, toutes
  // chargées de façon async via api/<domaine>.js (voir api/README.md) —
  // rechargées à chaque connexion, pas seulement au montage.
  const [eleves, setEleves] = useState([])
  // École dont les élèves sont arrivés : avant, « Élèves » sans nombre,
  // jamais un faux 0 (Seb, 2 décembre 2026).
  const [elevesChargesPour, setElevesChargesPour] = useState(null)
  const [professeurs, setProfesseurs] = useState([])
  const [cours, setCours] = useState([])
  const [groupes, setGroupes] = useState([])
  // Comptes admin de l'école — jusqu'ici chargés seulement dans
  // AdminGroupes (Admin > Messagerie). Repris ici aussi pour la
  // recherche "Nouvelle discussion" de Messagerie (voir
  // ConversationListScreen.jsx), qui doit pouvoir proposer n'importe quel
  // compte de l'école (admin compris), pas seulement élèves/profs.
  const [admins, setAdmins] = useState([])
  const [presences, setPresences] = useState({})
  // Toutes les chorégraphies de l'école, chacune avec ses vidéos (voir
  // api/choregraphies.js) — plus d'onglet Vidéo (refonte du 2026-10-03).
  const [choregraphies, setChoregraphies] = useState([])
  // Upload vidéo par blocs (voir screens/video/AjouterVideo.jsx et
  // utils/videoUploads.js) : une vidéo ajoutée "en_cours" continue son
  // envoi en tâche de fond, indépendamment de l'écran affiché — ce hook
  // la rafraîchit ici, au niveau où les chorégraphies vivent, pour que ça
  // marche même si l'utilisateur a quitté l'écran entre-temps.
  useTeleversementsTermines((videoFraiche) => {
    setChoregraphies((liste) =>
      liste.map((ch) =>
        ch.videos.some((v) => v.id === videoFraiche.id)
          ? { ...ch, videos: ch.videos.map((v) => (v.id === videoFraiche.id ? videoFraiche : v)) }
          : ch,
      ),
    )
  })
  const [conversations, setConversations] = useState([])
  // "Nouveau groupe" (menu 3 points de Messagerie, voir menuExtra
  // ci-dessous) — la modale elle-même vit dans MessagerieScreen.jsx (pas
  // ici) : ce booléen ne fait que la déclencher, App.jsx étant le seul
  // ancêtre commun avec Header (qui porte le bouton).
  const [ecole, setEcole] = useState(ECOLE_VIDE)
  // Modules de l'école (spec/core.md §9 bis.3) : l'onglet d'un module éteint
  // est caché. Ils s'allument ou s'éteignent dans Admin > École >
  // Personnalisation de l'application > Fonctionnalités.
  const [modules, setModules] = useState([])
  // Ordre de la barre du bas pour toute l'école (Fonctionnalités, §10.4).
  const [ordreOnglets, setOrdreOnglets] = useState([])
  useEffect(() => {
    if (!ecole.id) return
    modulesApi.lister(ecole.id).then(setModules).catch(() => setModules([]))
    modulesApi.ordreOnglets(ecole.id).then(setOrdreOnglets).catch(() => setOrdreOnglets([]))
  }, [ecole.id])
  // Les blogs du module Publications (spec/modules/actualites.md §12) : un
  // onglet par blog que ce profil lit ; relus quand Fonctionnalités les
  // change. null : pas encore lus.
  const [blogs, setBlogs] = useState(null)
  useEffect(() => {
    if (!ecole.id) return undefined
    const lire = () => publicationsApi.lireBlogs(ecole.id).then(setBlogs)
    lire()
    window.addEventListener('publications:blogs', lire)
    return () => window.removeEventListener('publications:blogs', lire)
  }, [ecole.id, activeUser.id, modules])
  const tabs = ongletsAvec({ publications: blogs ?? [] })
  // Un lien partagé depuis une autre appli (YouTube...) : « Envoyer à… »
  // propose aussi de le publier dans un blog, nouveau ou brouillon
  // (modules/publications/partage.js ; Seb, 13 novembre).
  const [choixPublier, setChoixPublier] = useState([])
  const lienPartage = publicationsPartage.lienDans(partage)
  useEffect(() => {
    if (!lienPartage || !ecole.id) return undefined
    let actif = true
    publicationsPartage.choixDePartage(ecole.id).then((c) => actif && setChoixPublier(c))
    return () => {
      actif = false
    }
  }, [lienPartage, ecole.id])
  const destinationsDuPartage = lienPartage && {
    titre: 'Publier',
    choix: choixPublier.map((c) => ({
      ...c,
      onChoisir: () => {
        publicationsPartage.deposer({ blogId: c.blogId, postId: c.postId, lien: lienPartage })
        setPartage(null)
        setActiveTab(`blog-${c.blogId}`)
      },
    })),
  }
  const blogActif = tabs.find((t) => t.key === activeTab)?.blog ?? null
  const modulesEteints = new Set(modules.filter((m) => !m.enabled).map((m) => m.key))
  // Fights : combats validés pas encore ouverts (Seb, 17/11).
  const nouveauxCombats = useNouveaux(Boolean(compteReel) && !modulesEteints.has('session_clips'), `${ecole.id}|${activeUser.id}|${activeTab}`)
  // Non lus de la boîte mail du club (spec/modules/mail.md §2), ajoutés à la pastille de Messages.
  const { total: mailNonLus, parBoite: mailNonLusParBoite } = useMailNonLus(Boolean(compteReel) && !modulesEteints.has('mail'), ecole.id)
  useEffect(() => {
    const onglets = ongletsAvec({ publications: blogs ?? [] })
    const eteint = (t) => modules.some((m) => m.key === t.module && !m.enabled)
    if (onglets.some((t) => t.key === activeTab && eteint(t))) setActiveTab('profil')
    // Un blog qui n'existe plus ou qu'on ne lit pas.
    if (blogs && ongletCalcule(activeTab) && !onglets.some((t) => t.key === activeTab)) setActiveTab('profil')
  }, [activeTab, modules, blogs])
  // L'assistant de toute l'appli : bouton dans l'en-tête, même conversation
  // dans tous les onglets (Seb, 16 octobre).
  const assistant = useAssistantGlobal(ecole.id, activeUser.id)

  // Saisons (spec §2.6) : saison affichée (voir api/saison.js). `null` = la
  // courante ; sinon un admin consulte une ancienne saison, en lecture
  // seule dans toute l'appli (bandeau, actions d'écriture masquées — voir
  // App.css : .app--lecture-seule —, et refus du serveur en dernier
  // recours), sauf si elle est ouverte aux modifications.
  const saisonConsultee = saisonApi.useSaisonConsultee()
  const lectureSeule = Boolean(saisonConsultee) && !saisonConsultee.ouverte
  // Module Saisons éteint (spec/modules/saisons.md §2) : retour à la
  // saison courante, le bandeau disparaît.
  useEffect(() => {
    if (saisonConsultee && modules.some((m) => m.key === 'seasons' && !m.enabled)) saisonApi.consulterSaison(null)
  }, [saisonConsultee, modules])
  // Incrémenté pour tout recharger depuis le serveur (voir les effets de
  // chargement plus bas) : saison créée, écriture refusée...
  const [versionDonnees, setVersionDonnees] = useState(0)
  // Message bref après une écriture refusée dans une ancienne saison.
  const [avisSaison, setAvisSaison] = useState(null)

  // Bascule vers la fiche de la même personne dans la nouvelle saison
  // (spec §2.6) — sa fiche actuelle vient de passer en lecture seule
  // (saison créée par elle-même ou par un autre admin). Sans reconnexion ;
  // les notifications de cet appareil suivent (voir
  // api/notifications.js : transfererAbonnement). Plusieurs requêtes
  // peuvent signaler la même bascule en même temps : une seule est faite.
  const basculeEnCours = useRef(null)
  async function basculerVersFiche(nouvelId) {
    if (!nouvelId || basculeEnCours.current === nouvelId || compteReel?.id === nouvelId) return
    basculeEnCours.current = nouvelId
    try {
      const { compte } = await authApi.restaurerSession(nouvelId)
      saisonApi.consulterSaison(null)
      if (sessionApi.lireCompteSauvegarde() !== null) sessionApi.sauvegarderCompte(compte.id)
      setCompteReel(compte)
      setVersionDonnees((v) => v + 1)
      notificationsApi.transfererAbonnement(compte.id)
    } catch {
      logout()
    } finally {
      basculeEnCours.current = null
    }
  }

  // Signaux du serveur liés aux saisons, repérés sur n'importe quelle
  // requête (voir api/identite.js).
  useEffect(() => {
    if (!compteReel) return
    function surSignal(e) {
      const { code, compteId } = e.detail
      if (code === 'nouvelle_saison') basculerVersFiche(compteId)
      // Jeton expiré (30 jours sans usage) ou mot de passe changé sur un
      // autre appareil : retour à l'écran de connexion.
      else if (code === 'hors_saison' || code === 'session_expiree') logout()
      else if (code === 'lecture_seule') {
        setAvisSaison('Cette saison est terminée : consultation seulement.')
        // Défait les modifications déjà affichées (mises à jour optimistes).
        setVersionDonnees((v) => v + 1)
      }
    }
    window.addEventListener(saisonApi.EVENEMENT_SAISON, surSignal)
    return () => window.removeEventListener(saisonApi.EVENEMENT_SAISON, surSignal)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id])

  useEffect(() => {
    if (!avisSaison) return
    const minuteur = setTimeout(() => setAvisSaison(null), 4000)
    return () => clearTimeout(minuteur)
  }, [avisSaison])

  // Retour dans l'appli (téléphone rallumé, onglet remis au premier plan) :
  // une saison a pu être créée entre-temps. Beaucoup de routes de lecture
  // n'identifient pas l'appelant, donc ne signaleraient jamais la bascule
  // d'elles-mêmes. Pas pour le Superuser, qui n'a pas de saison.
  useEffect(() => {
    if (!compteReel || isSuperuser(compteReel)) return
    function verifier() {
      if (document.visibilityState !== 'visible') return
      comptesApi
        .ficheCourante(compteReel.id)
        .then((id) => {
          if (id === null) logout()
          else if (id !== compteReel.id) basculerVersFiche(id)
        })
        .catch(() => {})
    }
    document.addEventListener('visibilitychange', verifier)
    return () => document.removeEventListener('visibilitychange', verifier)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id])

  // Autre saison affichée : tout ce qui est par cours repart de zéro (les
  // cours eux-mêmes changent), rechargé par les effets ci-dessous.
  useEffect(() => {
    setPresences({})
    setChoregraphies([])
    setSelectedCoursId(null)
  }, [saisonConsultee?.id])

  // Saison supprimée (Admin > École) : l'admin garde sa fiche (ancienne
  // saison supprimée), bascule sur sa fiche de la saison redevenue
  // courante (il a supprimé la courante), ou est déconnecté s'il n'en a
  // pas. Renvoie vrai s'il garde sa fiche (voir SaisonsSection.jsx).
  function surSaisonSupprimee({ compteId, saisonId }) {
    if (saisonApi.lireSaisonConsultee()?.id === saisonId) saisonApi.consulterSaison(null)
    if (compteId == null) {
      logout()
      return false
    }
    if (compteId !== compteReel?.id) {
      basculerVersFiche(compteId)
      return false
    }
    setVersionDonnees((v) => v + 1)
    return true
  }

  // Saison créée : « Annuler » pendant 10 s la supprime (spec/modules/
  // saisons.md §3). Gardé ici : l'écran d'Admin est recréé par la bascule.
  const [saisonCreee, setSaisonCreee] = useState(null)
  useEffect(() => {
    if (!saisonCreee) return
    const minuteur = setTimeout(() => setSaisonCreee(null), 10000)
    return () => clearTimeout(minuteur)
  }, [saisonCreee])

  function surSaisonCreee({ compteId, saison }) {
    // Une saison passée (créée après coup) s'affiche aussitôt, pour la remplir.
    saisonApi.consulterSaison(saison.courante ? null : saison)
    setSaisonCreee(saison)
    if (compteId && compteId !== compteReel?.id) basculerVersFiche(compteId)
    else setVersionDonnees((v) => v + 1)
  }

  async function annulerSaisonCreee() {
    const saison = saisonCreee
    setSaisonCreee(null)
    try {
      const { compteId } = await saisonsApi.supprimer(ecole.id, saison.id)
      surSaisonSupprimee({ compteId, saisonId: saison.id })
    } catch (err) {
      setAvisSaison(err.message)
    }
  }

  // Superuser (§2.5) : l'école choisie est retenue sur l'appareil (voir
  // api/session.js), et on peut en changer depuis Profil.
  function choisirEcole(e) {
    setEcole({ ...ECOLE_VIDE, ...e })
    sessionApi.sauvegarderEcoleChoisie(e.id)
    setActiveTab('admin')
  }
  function changerEcole() {
    setEcole(ECOLE_VIDE)
    sessionApi.sauvegarderEcoleChoisie(null)
  }

  // Recharge élèves/profs/cours — au premier chargement ET à chaque
  // `cours_maj` reçu par SSE (voir plus bas), pour tenir le sélecteur de
  // cours à jour en direct (demande utilisateur du 2026-09-19) : création/
  // modification/suppression d'un cours, ou changement d'inscription
  // élève/professeur, chez N'IMPORTE QUEL compte de l'école (voir
  // backend/src/cours/receiver.py: _publier_cours_maj — diffusé à tout le
  // monde, filtré ici par rôle comme d'habitude, voir coursDuProfil).
  // Chaque lecture est refaite toute seule si elle échoue (voir
  // utils/reessayer.js) : sinon la liste restait vide (« 0 élève ») jusqu'à
  // la relance de l'appli (Seb, 20/11/2026).
  function resynchroniserCours() {
    const ecoleId = ecole.id
    reessayer(() => elevesApi.lister(ecoleId))
      .then((liste) => {
        if (!liste.length) journalAppli.noter('GET', `/eleves?ecole_id=${ecoleId}`, '0 élève reçu')
        setEleves(liste)
        setElevesChargesPour(ecoleId)
      })
      .catch(() => {})
    reessayer(() => profsApi.lister(ecoleId)).then(setProfesseurs).catch(() => {})
    reessayer(() => coursApi.lister(ecoleId)).then(setCours).catch(() => {})
  }

  // Données modifiées par l'assistant (carte « Tout faire ») : on recharge.
  useEffect(() => {
    const recharger = () => setVersionDonnees((v) => v + 1)
    window.addEventListener('contretemps:donnees-modifiees', recharger)
    return () => window.removeEventListener('contretemps:donnees-modifiees', recharger)
  }, [])

  useEffect(() => {
    // Pas d'école choisie (Superuser, §2.5) : rien à charger encore.
    if (!loggedIn || !ecole.id) return
    resynchroniserCours()
    reessayer(() => conversationsApi.listerEcole(ecole.id)).then(setGroupes).catch(() => {})
    reessayer(() => comptesApi.listerAdmins(ecole.id)).then(setAdmins).catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loggedIn, ecole.id, saisonConsultee?.id, versionDonnees])

  // Retour dans l'appli après plus de 30 s, ou réseau revenu : tout est
  // relu (élèves, profs, cours, groupes, Chat), comme à l'ouverture. Avant,
  // seul l'écran Élèves se relisait (Seb, 20/11/2026).
  useEffect(() => {
    if (!loggedIn) return
    let cacheeDepuis = null
    const relire = () => setVersionDonnees((v) => v + 1)
    function surVisibilite() {
      if (document.visibilityState === 'hidden') cacheeDepuis = Date.now()
      else if (cacheeDepuis !== null && Date.now() - cacheeDepuis > 30000) relire()
      if (document.visibilityState === 'visible') cacheeDepuis = null
    }
    document.addEventListener('visibilitychange', surVisibilite)
    window.addEventListener('online', relire)
    return () => {
      document.removeEventListener('visibilitychange', surVisibilite)
      window.removeEventListener('online', relire)
    }
  }, [loggedIn])

  // Recharge tout depuis le serveur (liste + messages + présence, voir
  // utils/presenceEnLigne.js) — au premier chargement ET à chaque
  // reconnexion du flux SSE (voir l'effet juste en dessous : onReconnect)
  // pour rattraper ce qui a pu être manqué pendant une coupure (bug
  // signalé : "des fois les messages n'arrivent pas", surtout sur
  // téléphone — voir ouvrirFluxEvenements pour le pourquoi).
  function resynchroniserConversations() {
    if (!compteReel) return
    // Ancienne saison (spec §2.6) : toutes ses conversations, la fiche
    // courante de l'admin n'y étant membre de rien.
    const lister = saisonApi.lireSaisonConsultee() ? messagesApi.listerToutesAvecMessages : messagesApi.listerAvecMessages
    lister(ecole.id, compteReel.id, cours).then((liste) => {
      setConversations(liste)
      initialiserPresence(liste.flatMap((c) => c.membres))
    })
  }

  // Messagerie (voir spec/SPEC.md §5.5/§6.9) : liste réelle, filtrée par
  // appartenance (backend: lister_du_compte). Redéclenché quand `cours`
  // arrive (pas encore prêt au tout premier rendu post-connexion) pour
  // que le nom des conversations automatiques de cours soit correct dès
  // que possible (voir api/messages.js : nomAffiche).
  useEffect(() => {
    if (compteReel && ecole.id) resynchroniserConversations()
    else setConversations([])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id, ecole.id, cours, saisonConsultee?.id, versionDonnees])

  // Remplace une bulle déjà affichée (statut reçu/lu, modification,
  // suppression), reçue en direct par le flux ci-dessous.
  function remplacerMessage({ conversation_id, message }) {
    setConversations((liste) => {
      const conv = liste.find((c) => c.id === conversation_id)
      if (!conv) return liste
      const messageMaj = messagesApi.versMessageEcran(message, compteReel.id, conv.membres)
      return liste.map((c) =>
        c.id === conversation_id
          ? { ...c, messages: c.messages.map((m) => (m.id === messageMaj.id ? messageMaj : m)) }
          : c,
      )
    })
  }

  // Réception en direct (voir api/messages.js : ouvrirFluxEvenements) :
  // UN SEUL flux SSE ouvert dès la connexion, fermé à la déconnexion —
  // pas un flux par conversation ouverte (voir le commentaire de
  // ouvrirFluxEvenements). Un message qui arrive pour une conversation PAS
  // ENCORE connue localement (typiquement un DM tout juste créé par
  // l'AUTRE partie — bug signalé : "je crée une conversation, j'envoie un
  // message, elle ne se crée pas chez l'autre") va la chercher plutôt que
  // de l'ignorer.
  useEffect(() => {
    if (!compteReel) return
    return messagesApi.ouvrirFluxEvenements(compteReel.id, {
      onMessage: ({ conversation_id, message }) => {
        effacerFrappe(conversation_id, message.expediteur_id)
        // Consultation d'une ancienne saison : la liste affichée n'est pas
        // celle de ce message (rechargée au retour à la saison courante).
        if (saisonApi.lireSaisonConsultee()) return
        setConversations((liste) => {
          const conv = liste.find((c) => c.id === conversation_id)
          if (!conv) {
            messagesApi.obtenirConversation(conversation_id, compteReel.id, cours).then((nouvelleConv) => {
              setConversations((liste2) =>
                liste2.some((c) => c.id === nouvelleConv.id) ? liste2 : [...liste2, nouvelleConv],
              )
              initialiserPresence(nouvelleConv.membres)
            })
            return liste
          }
          // Déjà présent (mon propre envoi, déjà ajouté localement par
          // ConversationThreadScreen.jsx avant même que ce flux ne le
          // confirme) : rien à faire, pas de doublon.
          if (conv.messages.some((m) => m.id === message.id)) return liste
          const nouveauMessage = messagesApi.versMessageEcran(message, compteReel.id, conv.membres)
          return liste.map((c) =>
            c.id === conversation_id ? { ...c, messages: [...c.messages, nouveauMessage] } : c,
          )
        })
        // "Reçu" dès que mon client l'a effectivement reçu (même
        // convention que listerAvecMessages) — jamais pour mon propre
        // message (pas de delivery à moi-même, voir messages.py: envoyer).
        if (message.expediteur_id !== compteReel.id) messagesApi.marquerRecu(message.id, compteReel.id)
      },
      onEtatConnexion: appliquerEtatConnexion,
      onEcrit: ({ conversation_id, compte_id }) => signalerFrappeRecue(conversation_id, compte_id),
      onReconnect: resynchroniserConversations,
      // Composition/nom changé (création de groupe, renommage,
      // ajout/retrait de membre — voir backend/src/messagerie/
      // receiver.py: _publier_conversation_maj). Demande utilisateur du
      // 2026-09-18 : "Nouveau groupe" doit apparaître EN DIRECT chez les
      // autres membres, pas seulement chez son créateur. Même mécanique
      // que pour un DM tout juste créé ci-dessus (onMessage) : on va
      // chercher la conversation à jour plutôt que d'essayer de deviner
      // ce qui a changé.
      onConversationMaj: ({ conversation_id }) => {
        if (saisonApi.lireSaisonConsultee()) return
        messagesApi.obtenirConversation(conversation_id, compteReel.id, cours).then((conv) => {
          setConversations((liste) =>
            liste.some((c) => c.id === conv.id) ? liste.map((c) => (c.id === conv.id ? conv : c)) : [...liste, conv],
          )
          initialiserPresence(conv.membres)
        })
      },
      // Conversation disparue DE CHEZ MOI (supprimée, ou moi retiré de
      // ses membres) — voir _publier_conversation_supprimee : rien à
      // re-télécharger, juste la retirer localement.
      onConversationSupprimee: ({ conversation_id }) => {
        setConversations((liste) => liste.filter((c) => c.id !== conversation_id))
      },
      // Une livraison de MON message a changé (reçu/lu — voir backend :
      // _publier_statut_message). Bug signalé : la coche ne passait au
      // bleu qu'en fermant/rouvrant le fil, jamais en direct pendant que
      // l'autre lisait le message.
      onMessageStatut: remplacerMessage,
      // Message modifié ou supprimé (spec/modules/messagerie-instantanee.md
      // §4.2) : même remplacement de la bulle, chez tous les membres.
      onMessageMaj: remplacerMessage,
      onCoursMaj: resynchroniserCours,
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id])

  // Push reçu appli ouverte (voir public/sw.js) : le flux ci-dessus a pu
  // se couper sans prévenir (téléphone) et rater le message. Bug signalé
  // par Seb (12/11) : pas de badge sur « Plus » ni de notification.
  useEffect(() => {
    if (!compteReel || !('serviceWorker' in navigator)) return undefined
    function surMessage(e) {
      if (e.data?.type === 'push') resynchroniserConversations()
    }
    navigator.serviceWorker.addEventListener('message', surMessage)
    return () => navigator.serviceWorker.removeEventListener('message', surMessage)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id, ecole.id, cours])

  // Un message envoyé via la file d'attente (voir utils/messageOutbox.js
  // et ConversationThreadScreen.jsx) vient de réussir — au tout premier
  // essai, ou après un ou plusieurs renvois automatiques. Câblé ici
  // (pas dans ConversationThreadScreen.jsx) pour que ça marche même si
  // l'utilisateur a changé d'écran/de conversation pendant que le renvoi
  // était en cours (même principe que useTeleversementsTermines).
  useMessagesEnvoyes((messageBrut) => {
    if (!compteReel) return
    setConversations((liste) => {
      const conv = liste.find((c) => c.id === messageBrut.conversation_id)
      if (!conv) return liste
      if (conv.messages.some((m) => m.id === messageBrut.id)) return liste
      const nouveauMessage = messagesApi.versMessageEcran(messageBrut, compteReel.id, conv.membres)
      return liste.map((c) =>
        c.id === messageBrut.conversation_id ? { ...c, messages: [...c.messages, nouveauMessage] } : c,
      )
    })
  })

  // Ferme les notifications système déjà affichées (voir api/notifications.js :
  // viderNotifications) dès qu'on (r)ouvre l'appli — signalé : sur Android,
  // le badge sur l'icône (nombre de notifs PAS ENCORE balayées dans le
  // tiroir) restait bloqué au dernier chiffre après avoir lu les messages
  // DANS l'appli, puisque ça ne fermait jamais, en soi, ces notifs déjà
  // affichées. Une fois au montage/login (`compteReel` posé) ET à chaque
  // retour au premier plan (onglet remis au premier plan, ou PWA relancée
  // depuis l'icône).
  useEffect(() => {
    if (!compteReel) return
    notificationsApi.viderNotifications()
    function surVisibilite() {
      if (document.visibilityState === 'visible') notificationsApi.viderNotifications()
    }
    document.addEventListener('visibilitychange', surVisibilite)
    return () => document.removeEventListener('visibilitychange', surVisibilite)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id])

  // Notifications autorisées sur le téléphone mais plus d'abonnement sur
  // cet appareil (ex. appli réinstallée) : réabonnement silencieux, sans
  // rien demander (voir api/notifications.js : reabonnerSiAutorise).
  useEffect(() => {
    if (compteReel) notificationsApi.reabonnerSiAutorise(compteReel.id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id])

  // Suivi de l'invitation (spec §2.2) : « appli installée ». Sur iPhone,
  // Safari Mac ou Samsung Internet, aucun événement ne signale
  // l'installation : c'est la première ouverture depuis l'icône qui le
  // fait (les autres cas sont signalés par api/installation.js).
  useEffect(() => {
    if (compteReel && installationApi.estInstallee()) installationApi.signalerInstallation()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id])

  // Total des messages non lus, toutes conversations confondues — même
  // donnée que le badge par conversation (voir api/messages.js :
  // compterNonLus), utilisée à la fois pour le badge de BottomNav.jsx
  // (dans l'appli) et pour le badge de l'ICÔNE DE L'APPLI elle-même
  // (écran d'accueil, voir juste ci-dessous) : un point rouge fixe ne
  // suffisait pas (demande) — sans appel explicite à setAppBadge, l'OS ne
  // sait afficher au mieux qu'un simple indicateur "il y a une notif",
  // jamais le vrai nombre.
  const totalNonLus = conversations.reduce((total, c) => total + messagesApi.compterNonLus(c), 0)

  // Redéclenché à chaque fois que ce total change (nouveau message via
  // SSE, ou fil ouvert qui repasse des messages à "lu") — tient à jour le
  // badge de l'icône même appli ouverte, pas seulement à la (ré)ouverture
  // (voir l'effet juste au-dessus, qui LUI ne s'occupe que des
  // notifications système, pas de ce badge).
  useEffect(() => {
    if (!compteReel) return
    notificationsApi.definirBadge(totalNonLus)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [compteReel?.id, totalNonLus])

  const [selectedCoursId, setSelectedCoursId] = useState(null)
  const selectedCours = cours.find((c) => c.id === selectedCoursId) ?? null

  // `cours` charge de façon async désormais (voir ci-dessus) : plus rien
  // pour sélectionner un premier cours par défaut au montage — on le fait
  // ici, dès que la liste arrive (et seulement si la sélection actuelle
  // n'existe plus/pas encore dans cette liste).
  //
  // Filtré par `coursDuProfil` (déclarée plus bas, mais une function
  // declaration est "hoisted" — appelable ici sans souci), PAS la liste
  // brute `cours` : bug signalé (demande utilisateur du 2026-09-19), si
  // le cours affiché disparaît (supprimé, ou moi retiré de ses
  // élèves/professeurs — voir onCoursMaj plus haut) ou n'est simplement
  // plus visible pour ce rôle, il faut basculer sur un cours dont
  // l'utilisateur fait encore partie, pas n'importe lequel de l'école.
  useEffect(() => {
    const visibles = coursDuProfil(activeUser)
    if (visibles.length > 0 && !visibles.find((c) => c.id === selectedCoursId)) {
      setSelectedCoursId(visibles[0].id)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cours, eleves, activeUser, selectedCoursId])

  // Présence : dépend de la liste des cours (voir api/presence.js, mode
  // réel — a besoin de savoir quels cours interroger). Attend que `cours`
  // soit chargé plutôt que de partir avec une liste vide.
  useEffect(() => {
    if (loggedIn && cours.length > 0) {
      presenceApi.listerTout(cours.map((c) => c.id)).then(setPresences)
    }
  }, [loggedIn, cours])

  // Chorégraphies : toutes celles de l'école (saison affichée), avec leurs
  // élèves et leurs vidéos, en une requête (voir api/choregraphies.js).
  useEffect(() => {
    if (loggedIn && ecole.id) {
      // Apparence de l'école du compte (spec §5.1.1), quelle que soit l'adresse.
      apparenceApi.chargerEcole(ecole.id)
      choregraphiesApi.lister(ecole.id).then(setChoregraphies).catch(() => {})
    }
  }, [loggedIn, ecole.id, versionDonnees])

  // "Ajouter une date" (Présence) : contrôlé ici, pas en état interne à
  // PresenceScreen, pour que le menu 3 points de l'en-tête (voir Header)
  // puisse aussi déclencher la modale — même action que le "+".
  const [presenceShowAdd, setPresenceShowAdd] = useState(false)

  // Cours accessibles à un profil donné (voir spec §4) : tous pour l'Admin,
  // ceux où il est inscrit pour un Élève, ceux qu'il enseigne pour un Prof.
  // Admin testé en PREMIER : un professeur-admin a l'union des droits
  // (spec §3), donc tous les cours, pas seulement ceux qu'il enseigne.
  function coursDuProfil(profil) {
    if (isAdmin(profil)) {
      return cours
    }
    if (isProf(profil)) {
      return cours.filter((c) => c.professeurId === profil.id)
    }
    if (isEleve(profil)) {
      return cours.filter((c) => eleves.find((e) => e.id === profil.id)?.coursIds.includes(c.id))
    }
    return cours
  }
  const coursVisibles = coursDuProfil(activeUser)

  // Bascule de profil famille (voir spec §2.1/§2.2) : `code` absent -> pas
  // de montée en privilège, on relit juste le compte visé (voir
  // api/auth.js: basculerLibre) ; `code` fourni -> vérifié pour de vrai
  // côté serveur (basculerAvecCode/confirmerBascule) — voir Header.jsx :
  // CodeConfirmModal, qui affiche une erreur et NE bascule PAS si le code
  // est faux (une erreur ici remonte donc jusque là, volontairement pas de
  // try/catch). Si l'onglet en cours n'est pas accessible au rôle du
  // nouveau profil (ex. Admin → Élève, sur l'onglet Admin), on retombe sur
  // Messagerie plutôt que sur un écran inaccessible. Le cours sélectionné
  // est aussi ajusté s'il n'est plus visible pour ce profil (ex. Élève
  // inscrit à un seul cours).
  async function switchProfil(id, code = null) {
    const profil = familleReelle.find((p) => p.id === id)
    if (!profil) return
    // Seul un admin consulte une ancienne saison (spec §2.6) : un autre
    // profil repart toujours de la saison courante.
    saisonApi.consulterSaison(null)
    const nouveauCompte = await authApi.basculer(id, code)
    setCompteReel(nouveauCompte)
    // Le profil ACTIF est celui qui doit être restauré à la prochaine
    // ouverture (voir api/session.js) — pas figé sur l'identité du login
    // initial : si on bascule vers un enfant puis ferme l'appli, elle
    // doit rouvrir sur ce même enfant.
    sessionApi.sauvegarderCompte(nouveauCompte.id)

    const tab = tabs.find((t) => t.key === activeTab)
    if (tab && !aUnDesRoles(profil, tab.roles)) {
      setActiveTab('messagerie')
    }
    // 'heures' n'est pas dans TABS (pas un onglet principal) : le cas ci-
    // dessus ne le couvre pas — on quitte aussi l'écran Heures si le nouveau
    // profil n'a pas le droit de voir celles consultées (pas admin, et pas
    // le prof concerné lui-même).
    if (activeTab === 'heures' && !isAdmin(profil) && profil.id !== heuresProfId) {
      setActiveTab('profil')
    }
    const coursDuNouveauProfil = coursDuProfil(profil)
    if (!coursDuNouveauProfil.find((c) => c.id === selectedCoursId)) {
      setSelectedCoursId(coursDuNouveauProfil[0]?.id ?? null)
    }
  }

  // Données via api/presence.js (voir api/README.md) — `presences` reste
  // un seul objet {[coursId]: {dates, parEleve, parProf}} comme avant,
  // juste rempli/modifié via la couche api désormais.
  async function cycleStatut(coursId, eleveId, index, cycle) {
    if (lectureSeule) return
    const courant = presences[coursId] ?? { dates: [], parEleve: {}, parProf: {} }
    const historique = courant.parEleve[eleveId] ?? courant.dates.map(() => 'present')
    const actuel = historique[index] ?? 'present'
    const suivant = cycle[(cycle.indexOf(actuel) + 1) % cycle.length]

    // MAJ optimiste : l'icône change au clic, sans attendre le réseau (bug
    // signalé — "l'icône met du temps à changer"). En mode réel,
    // definirStatutEleve fait plusieurs aller-retours (liste des séances,
    // PUT, puis reconstruction complète du cours, voir api/presence.js),
    // un délai très perceptible sur un vrai réseau pour une simple case
    // qu'on clique. La réponse du serveur écrase quand même le résultat
    // ensuite, donc pas de désync durable si jamais elle diffère.
    const nouvelHistorique = [...historique]
    nouvelHistorique[index] = suivant
    setPresences((byC) => ({
      ...byC,
      [coursId]: { ...courant, parEleve: { ...courant.parEleve, [eleveId]: nouvelHistorique } },
    }))

    const donnees = await presenceApi.definirStatutEleve(coursId, eleveId, index, suivant)
    setPresences((byC) => ({ ...byC, [coursId]: donnees }))
  }

  // Ajoute une colonne de date à la table de présence d'un cours (voir
  // PresenceScreen.jsx) — `dateIso` complet ('YYYY-MM-DD'), pas juste le
  // libellé affiché, pour que le mode réel puisse créer une vraie séance
  // datée (voir api/presence.js).
  async function addDatePresence(coursId, dateIso) {
    if (lectureSeule) return
    const donnees = await presenceApi.ajouterDate(coursId, dateIso)
    setPresences((byC) => ({ ...byC, [coursId]: donnees }))
  }

  // Heures réelles d'un professeur pour une séance (voir spec §5.2/§6.6) :
  // heureDebutReelle / heureFinReelle / depassementMinutes, un des 3 champs
  // à la fois (édition case par case).
  async function setHeureProf(coursId, profId, index, champ, valeur) {
    if (lectureSeule) return
    // MAJ optimiste : même cause/même correctif que cycleStatut ci-dessus
    // (bug signalé — "l'affichage est lent, même problème que pour les
    // présences élèves"). L'utilisateur tape dans le champ, l'affichage
    // ne doit pas attendre le réseau (plusieurs aller-retours en mode
    // réel, voir api/presence.js).
    const courant = presences[coursId] ?? { dates: [], parEleve: {}, parProf: {} }
    const historique =
      courant.parProf[profId] ??
      courant.dates.map(() => ({ heureDebutReelle: '', heureFinReelle: '', depassementMinutes: '' }))
    const nouvelHistorique = [...historique]
    // Défauts explicites avant le spread de l'existant : `historique[index]`
    // peut être absent (ex. juste après l'ajout d'une date, voir
    // ajouterDateMaquette/Reel qui n'étend pas parProf) — sans ça,
    // `{...undefined, [champ]: valeur}` ne garderait QUE ce champ, les
    // deux autres deviendraient `undefined` (warning React "value ne
    // doit pas être undefined" sur les inputs contrôlés voisins).
    nouvelHistorique[index] = {
      heureDebutReelle: '',
      heureFinReelle: '',
      depassementMinutes: '',
      ...nouvelHistorique[index],
      [champ]: valeur,
    }
    setPresences((byC) => ({
      ...byC,
      [coursId]: { ...courant, parProf: { ...courant.parProf, [profId]: nouvelHistorique } },
    }))

    const donnees = await presenceApi.definirHeureProf(coursId, profId, index, champ, valeur)
    setPresences((byC) => ({ ...byC, [coursId]: donnees }))
  }

  // Option « L'appli affiche toujours <blog> à son ouverture » (module
  // Publications, spec/modules/actualites.md §6 et §12.5) : à chaque arrivée
  // dans l'appli, pas au retour d'arrière-plan. Module éteint : rien ne
  // change. Retour de « Se connecter avec Instagram » : le blog qui l'a
  // demandé, sur ses paramètres.
  function ouvrirSurLesActus(ecoleId) {
    // Arrivée par un partage depuis une autre appli : « Envoyer à… » d'abord.
    if (!ecoleId || DOCS_AU_CHARGEMENT || PARTAGE_ENTRANT || ESSAI_AU_CHARGEMENT) return
    const retour = blogDuRetourInstagram()
    if (retour) {
      setActiveTab(`blog-${retour}`)
      return
    }
    publicationsApi.blogAOuvrir(ecoleId).then((b) => {
      if (b) setActiveTab(`blog-${b.id}`)
    })
  }

  // Entrée dans l'appli après une connexion réussie : par l'écran de
  // connexion, ou directement après avoir créé son mot de passe par un
  // lien reçu par mail. `resultat` ({ compte, ecole }) vient de api/auth.js.
  // `parLien` : arrivée par un lien reçu par mail. L'installation est alors
  // toujours proposée si l'appli n'est pas installée, même si « Ne plus me
  // demander » avait été coché un jour dans ce navigateur (bug signalé le
  // 2026-10-01 : rien n'était proposé après la création du mot de passe).
  function entrer(resultat, { parLien = false } = {}) {
    saisonApi.consulterSaison(null)
    setCompteReel(resultat.compte)
    setEcole(resultat.ecole ?? ECOLE_VIDE)
    // Même après une reconnexion (session expirée, déconnexion), on repart
    // du dernier onglet affiché sur cet appareil.
    setActiveTab(ongletDeDepart(resultat.compte))
    ouvrirSurLesActus(resultat.ecole?.id)
    setLoggedIn(true)
    // Si l'appli tourne déjà en standalone à cet instant (rare pour
    // une connexion EXPLICITE, mais possible après une déconnexion
    // manuelle depuis l'appli installée) : lie cette session à
    // l'installation (voir api/installation.js et l'effet de
    // restauration ci-dessus, qui détecte la désinstallation).
    if (installationApi.estInstallee()) installationApi.marquerSessionLieeInstallation()
    if (parLien) installationApi.oublierNeJamaisDemander()
    const montrerInstallation = !installationApi.estInstallee() && !installationApi.neJamaisDemander()
    setInstallationAMontrer(montrerInstallation)
    // Se rappeler de ce profil pour la prochaine ouverture de
    // l'appli (voir api/session.js et l'effet de restauration en
    // tête de fonction). Si l'écran d'installation va s'afficher,
    // on attend la réponse (voir onContinuer plus bas) avant
    // d'écrire quoi que ce soit ici — demande utilisateur du
    // 2026-09-23 : répondre "Oui" peut rediriger vers un AUTRE
    // navigateur (Chrome) pour une vraie installation, auquel cas
    // CE navigateur-ci (ex. Samsung Internet) n'a jamais besoin de
    // mémoriser cette session pour de bon.
    if (!montrerInstallation) sessionApi.sauvegarderCompte(resultat.compte.id)
  }

  // Écran vide (juste la marque) pendant la vérification d'une session
  // sauvegardée (voir l'effet en tête de fonction) — évite un flash de
  // l'écran de connexion à chaque ouverture d'appli quand une session
  // est bien restaurée.
  if (restaurationEnCours) {
    return (
      <div className="login-screen">
        <BandeauMiseAJour />
        <LigneChargement />
        <div className="login-screen__brand">
          <Logo size={110} />
          <h1>{apparenceApi.ENSEIGNES[apparenceApi.apparenceActuelle().enseigne]?.nom ?? 'Contretemps'}</h1>
        </div>
      </div>
    )
  }

  // Lien reçu par mail : « Créer mon mot de passe » / « Nouveau mot de
  // passe », puis entrée directe dans l'appli (spec §2.2).
  if (jetonLien) {
    function quitterLeLien() {
      oublierLienRecu()
      setJetonLien(null)
    }
    return (
      <CreerMotDePasseScreen
        jeton={jetonLien}
        onAbandon={quitterLeLien}
        onConnecte={(resultat) => {
          quitterLeLien()
          if (resultat) entrer(resultat, { parLien: true })
        }}
      />
    )
  }

  if (!loggedIn) {
    return (
      <LoginScreen
        // `resultat` ({ compte, ecole }) vient de api/auth.js — `compte`
        // déjà à la forme `activeUser` (voir auth.js : versActiveUserEcran).
        // `ecole` est la vraie école résolue côté backend (voir auth.js :
        // resoudreEcoleReelle) — eleves/profs/cours/... en dépendent tous
        // (voir les useEffect ci-dessus, ecole.id).
        onLogin={entrer}
      />
    )
  }

  if (installationAMontrer) {
    return (
      <InstallationScreen
        compteId={activeUser.id}
        ecoleId={ecole?.id}
        onContinuer={() => {
          // Mémorisée seulement maintenant (voir onLogin ci-dessus) —
          // jamais si "Oui" a mené vers Chrome entre-temps (ouvrirDansChrome
          // navigue hors de cette page : ce code ne s'exécute alors jamais
          // dans CE navigateur-ci).
          sessionApi.sauvegarderCompte(activeUser.id)
          setInstallationAMontrer(false)
        }}
      />
    )
  }

  // Superuser sans école choisie (juste connecté, ou "Changer d'école") :
  // il choisit d'abord où intervenir (§2.5).
  if (isSuperuser(activeUser) && !ecole.id) {
    return <ChoixEcoleScreen onChoisir={choisirEcole} onLogout={logout} />
  }

  const headerMode =
    activeTab === 'admin' ||
    ongletCalcule(activeTab) ||
    activeTab === 'profil' ||
    activeTab === 'heures' ||
    activeTab === 'notes-frais' ||
    activeTab === 'financier' ||
    activeTab === 'sparring' ||
    activeTab === 'ffst' ||
    activeTab === 'supervision' ||
    activeTab === 'docs' ||
    // Messagerie : rien à voir avec les cours (spec/modules/
    // messagerie-instantanee.md §2.6).
    activeTab === 'messagerie' ||
    // Chorégraphie : pas de sélecteur de cours, l'écran a le sien
    // (discipline / niveau) et montre toute l'école.
    activeTab === 'choregraphie'
      ? 'simple'
      : 'course'
  const headerTitle =
    activeTab === 'admin'
      ? 'Administration'
      : blogActif
      ? blogActif.nom
      : activeTab === 'profil'
        ? 'Profil'
        : activeTab === 'heures'
          ? 'Heures'
          : activeTab === 'notes-frais'
            ? 'Mes notes de frais'
            : activeTab === 'financier'
              ? 'Financier'
            : activeTab === 'sparring'
              ? 'Fights'
            : activeTab === 'ffst'
              ? 'FFST'
          : activeTab === 'supervision'
            ? 'Supervision'
            : activeTab === 'docs'
              ? 'Documents'
              : activeTab === 'choregraphie'
                ? 'Chorégraphies'
                : activeTab === 'messagerie'
                  ? 'Messagerie'
                  : 'Sélectionner un cours'

  return (
    <div className={lectureSeule ? 'app app--lecture-seule' : 'app'}>
      <BandeauMiseAJour />
      {/* Bandeaux des modules allumés, pour les admins, tout en haut, au-dessus
          de l'en-tête (Alertes, spec/modules/alertes.md §4 ; Seb, 12 décembre). */}
      {isAdmin(activeUser) &&
        MODULES.filter((m) => m.banner && !modules.some((x) => x.key === m.key && !x.enabled)).map(
          ({ key, banner: Bandeau }) => <Bandeau key={`${key}-${activeUser.id}`} ecoleId={ecole.id} />,
        )}
      <Header
        mode={headerMode}
        title={headerTitle}
        cours={coursVisibles}
        selectedCoursId={selectedCoursId}
        onSelectCours={setSelectedCoursId}
        user={activeUser}
        famille={familleReelle}
        onSwitchProfil={switchProfil}
        onNavigate={setActiveTab}
        onLogout={logout}
        // Module Assistant éteint dans l'école (Fonctionnalités) : pas de bouton.
        assistant={modulesEteints.has('assistant') ? null : assistant}
        menuExtra={
          lectureSeule
            ? undefined
            : activeTab === 'presence'
            ? {
                label: 'Ajouter une nouvelle date',
                icon: 'plus',
                onClick: () => setPresenceShowAdd(true),
              }
            : undefined
        }
      />
      <LigneChargement />

      {/* Consultation d'une ancienne saison (spec §2.6), rappel toujours
          visible, sur tous les écrans. */}
      {saisonConsultee && (
        <div className="bandeau-saison" role="status">
          <span>
            Saison <strong>{saisonConsultee.nom}</strong> :{' '}
            {lectureSeule ? 'consultation, lecture seule' : 'ouverte aux modifications, aucun mail n’est envoyé'}
          </span>
          <button type="button" className="btn btn--secondary" onClick={() => saisonApi.consulterSaison(null)}>
            Revenir à la saison courante
          </button>
        </div>
      )}
      {avisSaison && (
        <div className="bandeau-saison bandeau-saison--avis" role="alert">
          {avisSaison}
        </div>
      )}
      {saisonCreee && (
        <div className="admin-groupes__toast" role="status">
          <span>Saison {saisonCreee.nom} créée</span>
          <button type="button" onClick={annulerSaisonCreee}>
            Annuler
          </button>
        </div>
      )}

      {/* Arrivée par transfert depuis "Lancer l'installation" (voir plus
          haut, BandeauInstallation.jsx) : propose l'installation en un clic
          sans bloquer l'accès à l'appli. */}
      <BandeauInstallation
        visible={bandeauInstallationAMontrer}
        onTermine={() => setBandeauInstallationAMontrer(false)}
      />

      {/* Notifications jamais encore acceptées ni refusées sur cet appareil :
          bandeau "Activer" (voir BandeauNotifications.jsx). */}
      <BandeauNotifications key={activeUser.id} compteId={activeUser.id} />

      <main className="app__content">
        {activeTab === 'admin' && isAdmin(activeUser) && (
          <AdminScreen
            eleves={eleves}
            elevesCharges={elevesChargesPour === ecole.id}
            setEleves={setEleves}
            professeurs={professeurs}
            setProfesseurs={setProfesseurs}
            cours={cours}
            setCours={setCours}
            groupes={groupes}
            setGroupes={setGroupes}
            ecole={ecole}
            setEcole={setEcole}
            choregraphies={choregraphies}
            setChoregraphies={setChoregraphies}
            onOpenHeures={(profId) => openHeures(profId, 'admin')}
            activeUser={activeUser}
            onSaisonCreee={surSaisonCreee}
            onSaisonSupprimee={surSaisonSupprimee}
            modules={modules}
            onModulesChange={setModules}
            barre={{ tabs, ordre: ordreOnglets, onRanger: rangerOnglets }}
            onMonRoleTresorier={(oui) =>
              setCompteReel((u) => ({
                ...u,
                roles: oui ? [...new Set([...(u.roles ?? []), 'tresorier'])] : (u.roles ?? []).filter((r) => r !== 'tresorier'),
              }))
            }
          />
        )}

        {activeTab === 'heures' && (
          <HeuresScreen
            professeur={professeurs.find((p) => p.id === heuresProfId)}
            cours={cours}
            presences={presences}
            estAdmin={isAdmin(activeUser)}
            onBack={() => setActiveTab(heuresRetour)}
          />
        )}

        {activeTab === 'presence' &&
          aUnDesRoles(activeUser, ['admin', 'professeur']) && (
            <PresenceScreen
              cours={selectedCours}
              eleves={eleves}
              professeurs={professeurs}
              data={presences[selectedCoursId]}
              activeUser={activeUser}
              onCycle={cycleStatut}
              onAddDate={addDatePresence}
              onSetHeureProf={setHeureProf}
              showAdd={presenceShowAdd}
              setShowAdd={setPresenceShowAdd}
            />
          )}

        {activeTab === 'choregraphie' && (
          <ChoregraphieScreen
            ecoleId={ecole.id}
            cours={cours}
            list={choregraphies}
            setList={setChoregraphies}
            eleves={eleves}
            activeUser={activeUser}
          />
        )}

        {activeTab === 'messagerie' && (
          <MessagerieScreen
            conversations={conversations}
            setConversations={setConversations}
            compteId={activeUser.id}
            viewerRole={activeUser.type}
            ecoleId={ecole.id}
            mailNonLus={mailNonLus}
            mailNonLusParBoite={mailNonLusParBoite}
            admins={admins}
            professeurs={professeurs}
            eleves={eleves}
            cours={cours}
            groupes={groupes}
            setGroupes={setGroupes}
            peutCreerGroupe={isAdmin(activeUser)}
            lectureSeule={lectureSeule}
            partage={partage}
            onPartageTraite={() => setPartage(null)}
            autresDestinations={destinationsDuPartage}
            // Lien vers les Docs dans une bulle : l'onglet Docs ouvre le
            // fichier ou le dossier (événement écouté par le module Documents).
            onOuvrirDocs={(id) => {
              setActiveTab('docs')
              setTimeout(() => window.dispatchEvent(new CustomEvent('dx-ouvrir', { detail: { id } })), 0)
            }}
          />
        )}

        {activeTab === 'supervision' && isSuperuser(activeUser) && (
          <SupervisionScreen />
        )}

        {/* Notes de frais (spec/modules/notes-de-frais.md) : écran hors
            barre du bas, ouvert depuis Profil ; Financier pour les
            trésoriers. `key` : rechargé au changement de profil. */}
        {activeTab === 'notes-frais' && (
          <MesNotesDeFrais key={activeUser.id} onBack={() => setActiveTab('profil')} />
        )}
        {activeTab === 'financier' && isTresorier(activeUser) && <Financier key={activeUser.id} docs={<DocsScreen ecoleId={ecole.id} />} />}

        {activeTab === 'docs' && <DocsScreen ecoleId={ecole.id} />}

        {blogActif && <Blog key={`${activeUser.id}-${blogActif.id}`} ecoleId={ecole.id} blog={blogActif} prenom={activeUser.prenom} />}

        {activeTab === 'sparring' && <Sparring key={activeUser.id} ecoleId={ecole.id} cours={cours} appli={`Tournage ${apparenceApi.apparenceActuelle().nomAppli || ecole.nom}`} />}

        {/* FFST (spec/modules/ffst.md §6) : les listes du site de la fédération, admins. */}
        {activeTab === 'ffst' && <FfstOnglet ecoleId={ecole.id} peutConnecter={isOwner(activeUser)} />}

        {activeTab === 'profil' && (
          <ProfilScreen
            user={activeUser}
            famille={familleReelle}
            onLogout={logout}
            onOpenMesHeures={() => openHeures(activeUser.id, 'profil')}
            onOpenNotesFrais={() => setActiveTab('notes-frais')}
            onUpdateUser={mettreAJourActiveUser}
            onChangerEcole={isSuperuser(activeUser) ? changerEcole : undefined}
          />
        )}
      </main>

      {!modulesEteints.has('assistant') && (
        <AssistantGlobal
          etat={assistant}
          onglet={activeTab}
          onNavigate={setActiveTab}
          admin={isAdmin(activeUser) || isSuperuser(activeUser)}
        />
      )}

      <BottomNav
        active={activeTab}
        onChange={setActiveTab}
        profil={activeUser}
        eteints={modulesEteints}
        alertes={{ messagerie: totalNonLus + mailNonLus, sparring: nouveauxCombats }}
        tabs={tabs}
        ordre={ordreOnglets}
      />
    </div>
  )
}

export default App
