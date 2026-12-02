// Serveur en cours de mise en ligne (Seb, 21/11/2026 : écrans vides, ex.
// Combats, pendant chaque mise en ligne). Une demande sans réponse ou en
// erreur serveur (voir api/identite.js) fait vérifier /health : s'il ne
// répond pas non plus, c'est le serveur entier qui redémarre, pas une route
// en panne. Le bandeau « Mise à jour en cours » s'affiche
// (components/BandeauMiseAJour.jsx), /health est relu toutes les 3 s, et
// quand il répond l'appli se recharge pour tout relire (nouvelle version
// comprise). Téléphone hors réseau : pas de bandeau, ce n'est pas une mise
// à jour.

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const INTERVALLE = 3000

let injoignable = false
let verification = false
const abonnes = new Set()

export const estInjoignable = () => injoignable

export function surChangement(rappel) {
  abonnes.add(rappel)
  return () => abonnes.delete(rappel)
}

function changer(valeur) {
  injoignable = valeur
  abonnes.forEach((rappel) => rappel(valeur))
}

async function repond(fetchNatif) {
  try {
    return (await fetchNatif(`${BASE_URL}/health`, { cache: 'no-store' })).ok
  } catch {
    return false
  }
}

// Revenu : un rechargement relit tout, sur tous les écrans. Sauf si une
// saisie est en cours (elle serait perdue) : les listes de l'appli sont
// alors relues sans recharger la page (voir App.jsx).
function revenu() {
  changer(false)
  const champ = document.activeElement
  const saisie = champ && (champ.tagName === 'INPUT' || champ.tagName === 'TEXTAREA' || champ.isContentEditable)
  if (saisie) window.dispatchEvent(new Event('contretemps:donnees-modifiees'))
  else window.location.reload()
}

function attendre(fetchNatif) {
  setTimeout(async () => {
    if (await repond(fetchNatif)) revenu()
    else attendre(fetchNatif)
  }, INTERVALLE)
}

export async function verifierServeur(fetchNatif) {
  if (injoignable || verification || navigator.onLine === false) return
  verification = true
  const ok = await repond(fetchNatif)
  verification = false
  if (ok || injoignable) return
  changer(true)
  attendre(fetchNatif)
}

// --- Ligne « Chargement… » / « Pas de réseau, nouvel essai… » (Seb,
// 2 décembre 2026, maquette https://claude.ai/artifact/L54MbtQLvznGT7TUcSWNVc).
// Chaque lecture (GET) vers notre API est suivie (voir api/identite.js).
// Rien la première seconde (souvent tout arrive avant) ; au-delà,
// « Chargement… » ; une demande échouée et toujours rien au bout de 5 s :
// « Pas de réseau, nouvel essai… » (les relances de utils/reessayer.js
// tournent en fond). La première réponse du serveur efface tout.

const enCours = new Map()
let numero = 0
let echecDepuis = null
let dernierEchec = 0
let attente = ''
let minuteur = null
const abonnesAttente = new Set()

export const etatAttente = () => attente

export function surAttente(rappel) {
  abonnesAttente.add(rappel)
  return () => abonnesAttente.delete(rappel)
}

function calculer() {
  // Plus aucun essai depuis 40 s (les relances ont lieu au moins toutes
  // les 30 s) : rien ne réessaie plus, la ligne s'efface.
  if (echecDepuis !== null && !enCours.size && Date.now() - dernierEchec > 40000) echecDepuis = null
  const debuts = [...enCours.values()]
  if (echecDepuis !== null) debuts.push(echecDepuis)
  if (!debuts.length) return ''
  const depuis = Date.now() - Math.min(...debuts)
  if (depuis < 1000) return ''
  return echecDepuis !== null && depuis >= 5000 ? 'reseau' : 'chargement'
}

function rafraichir() {
  const etat = calculer()
  if (etat !== attente) {
    attente = etat
    abonnesAttente.forEach((rappel) => rappel(etat))
  }
  if (!enCours.size && echecDepuis === null) {
    clearInterval(minuteur)
    minuteur = null
  }
}

export function debutLecture() {
  numero += 1
  enCours.set(numero, Date.now())
  if (!minuteur) minuteur = setInterval(rafraichir, 250)
  return numero
}

// `repondu` : le serveur a répondu, même par une erreur ; sinon pas de
// réponse du tout (réseau coupé) ; null : abandonnée par l'écran.
export function finLecture(id, repondu) {
  enCours.delete(id)
  if (repondu) echecDepuis = null
  else if (repondu === false) {
    dernierEchec = Date.now()
    if (echecDepuis === null) echecDepuis = dernierEchec
  }
  rafraichir()
}
