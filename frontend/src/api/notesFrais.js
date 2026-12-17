// Notes de frais (module serveur `notes_frais`, voir
// spec/modules/notes-de-frais.md et backend/src/notes_frais/receiver.py).
// Les justificatifs ne sont jamais servis par une URL publique : on les lit
// avec la session (en-têtes ajoutés par api/identite.js), puis on les
// affiche par une URL locale (blob).

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const BASE = `${BASE_URL}/notes-frais`

export class ErreurNotesFrais extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

// Trésorier qui saisit pour quelqu'un (Financier › ⋯) : tant que c'est réglé,
// chaque appel se fait au nom de cette personne (en-tête lu par le serveur).
let pourPersonne = null
export function agirPour(personId) {
  pourPersonne = personId
}

function avecPersonne(options = {}) {
  if (pourPersonne === null) return options
  const headers = new Headers(options.headers)
  headers.set('X-Pour-Personne', String(pourPersonne))
  return { ...options, headers }
}

async function appel(chemin, options = {}) {
  const reponse = await fetch(`${BASE}${chemin}`, avecPersonne(options))
  if (!reponse.ok) {
    let message = `Requête échouée (${reponse.status})`
    try {
      const { detail } = await reponse.json()
      if (typeof detail === 'string') message = detail
    } catch {
      // réponse sans JSON : message par défaut
    }
    throw new ErreurNotesFrais(reponse.status, message)
  }
  return reponse.status === 204 ? null : reponse.json()
}

const json = (method, corps) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(corps),
})

function fichier(f) {
  const donnees = new FormData()
  donnees.append('fichier', f, f.name || 'photo.jpg')
  return { method: 'POST', body: donnees }
}

// --- Membre ---

export const espace = () => appel('/moi')
export const compteurs = () => appel('/compteurs')
export const definirRib = (rib) => appel('/rib', json('PUT', rib))
// Lecture du ticket par l'IA : { date, montant_centimes, categorie_id,
// description } (champs absents = null). 422 si la photo n'est pas lisible.
export const lireTicket = (f) => appel('/lecture', fichier(f))
export const creerDepense = (d) => appel('/depenses', json('POST', d))
export const modifierDepense = (id, d) => appel(`/depenses/${id}`, json('PUT', d))
export const supprimerDepense = (id) => appel(`/depenses/${id}`, { method: 'DELETE' })
export const ajouterPiece = (depenseId, f) => appel(`/depenses/${depenseId}/pieces`, fichier(f))
export const supprimerPiece = (id) => appel(`/pieces/${id}`, { method: 'DELETE' })
export const envoyer = ({ depenseIds, titre, don, rib }) =>
  appel('/notes', json('POST', { depense_ids: depenseIds, titre, don, rib: rib ?? null }))
export const reprendre = (noteId) => appel(`/notes/${noteId}/reprendre`, { method: 'POST' })

export async function urlPiece(id) {
  const reponse = await fetch(`${BASE}/pieces/${id}`, avecPersonne())
  if (!reponse.ok) throw new ErreurNotesFrais(reponse.status, 'Justificatif introuvable')
  return URL.createObjectURL(await reponse.blob())
}

// --- Trésoriers ---

export const personnes = () => appel('/personnes')
// Personnes extérieures (spec notes-de-frais.md §7 quater) : { nom, email, telephone, rib }.
export const exterieurs = () => appel('/exterieurs')
export const ajouterExterieur = (e) => appel('/exterieurs', json('POST', e))
export const modifierExterieur = (id, e) => appel(`/exterieurs/${id}`, json('PUT', e))
export const retirerExterieur = (id) => appel(`/exterieurs/${id}`, { method: 'DELETE' })
// Mail qui lui demande son RIB ; il répond au trésorier.
export const demanderRib = (id) => appel(`/exterieurs/${id}/demander-rib`, { method: 'POST' })
export const tresorerie = (filtre) => appel(`/tresorerie?filtre=${filtre}`)
// Badges de Pièces et de ses puces : ce qui attend une action de qui regarde.
export const compteursTresorerie = () => appel('/tresorerie/compteurs')
export const notePourTresorier = (noteId) => appel(`/tresorerie/notes/${noteId}`)
export const valider = (noteId) => appel(`/notes/${noteId}/valider`, { method: 'POST' })
export const refuser = (noteId, motif) => appel(`/notes/${noteId}/refuser`, json('POST', { motif }))
export const rembourser = (noteIds) => appel('/remboursements', json('POST', { note_ids: noteIds }))
// `ventes` : les comptes de produits d'une vente (financier.md §8.12), à part des catégories de dépense.
export const categories = ({ ventes = false } = {}) => appel(ventes ? '/categories?ventes=true' : '/categories')

// Financier › Pièces (spec/modules/financier.md §8.3 bis) : honoraires et
// achats établis par un trésorier, une photo = une pièce, lue par le serveur.
// `nature` null : l'appli la propose d'après la pièce (§7 quinquies).
export function etablir(nature, f, champs = {}) {
  const donnees = new FormData()
  if (nature) donnees.append('nature', nature)
  if (f) donnees.append('fichier', f, f.name || 'photo.jpg')
  for (const [cle, valeur] of Object.entries(champs)) {
    if (valeur !== null && valeur !== undefined && valeur !== '') donnees.append(cle, String(valeur))
  }
  return appel('/etablir', { method: 'POST', body: donnees })
}
// Un import (lot de fichiers d'une même saisie) peut être défait tant que ses
// pièces sont À valider (§7 quinquies).
export const dernierImport = () => appel('/imports/dernier')
export const annulerImport = (batchId) => appel(`/imports/${batchId}/annuler`, { method: 'POST' })
export const ajouterPage = (noteId, f) => appel(`/notes/${noteId}/pages`, fichier(f))
export const corriger = (noteId, champs) => appel(`/notes/${noteId}`, json('PATCH', champs))
// « Garder le compte de la transaction » (Bilan › Préparer) : la pièce prend ce compte.
export const prendreLeCompte = (noteId, code) => appel(`/notes/${noteId}/compte`, json('POST', { code }))
export const supprimerNote = (noteId) => appel(`/notes/${noteId}`, { method: 'DELETE' })
// Revenir en arrière d'une étape (Envoyé / Préparé → À payer, À payer → À valider).
// « Plus tard » (revue) et « Régler l'écart » d'une pièce payée (§7 quinquies, Seb 6/11).
export const relire = (noteId) => appel(`/notes/${noteId}/relire`, { method: 'POST' })
export const plusTard = (noteId) => appel(`/notes/${noteId}/plus-tard`, { method: 'POST' })
// « Déjà payée » (§7 septies, Seb 9/11) : validée sans chercher le paiement, attend dans Rapprocher.
export const dejaPayee = (noteId) => appel(`/notes/${noteId}/deja-payee`, { method: 'POST' })
export const accepterPersonne = (noteId) => appel(`/notes/${noteId}/personne-proposee`, { method: 'POST' })
// Transactions bancaires sans pièce (§7 octies, Seb 10/11) : justifiée sans facture, ou justificatif demandé.
// L'avis de virement gardé sur une transaction bancaire sans facture (§7 octies).
export async function urlAvis(operationId) {
  const reponse = await fetch(`${BASE}/rapprochement/transactions/${operationId}/avis`, avecPersonne())
  if (!reponse.ok) throw new ErreurNotesFrais(reponse.status, 'Avis de virement introuvable')
  return URL.createObjectURL(await reponse.blob())
}
export const justifierSansFacture = (operationId, raison) => appel(`/rapprochement/transactions/${operationId}/justifier`, json('POST', { raison }))
export const retirerJustification = (operationId) => appel(`/rapprochement/transactions/${operationId}/justifier`, { method: 'DELETE' })
export const demanderJustificatif = (operationId, personId) => appel(`/rapprochement/transactions/${operationId}/demander`, json('POST', { person_id: personId }))
export const reglerEcart = (noteId, choix) => appel(`/notes/${noteId}/ecart`, json('POST', { choix }))
export const revenir = (noteId) => appel(`/notes/${noteId}/revenir`, { method: 'POST' })

// Virements (§8.3 bis) : l'appli ne paie pas, elle aide à faire le virement.
export const virements = () => appel('/virements')
export const payeurs = () => appel('/payeurs')
export const definirPayeurs = (personIds) => appel('/payeurs', json('PUT', { person_ids: personIds }))
export const ribNote = (noteId, rib) => appel(`/notes/${noteId}/rib`, json('PUT', rib))
export const preparer = (noteId, payeurId) => appel(`/notes/${noteId}/preparer`, json('POST', { payeur_id: payeurId }))
export const virementFait = (noteId) => appel(`/notes/${noteId}/virement`, { method: 'POST' })
// Opération vue sur le compte, confirmée : la pièce est payée.
export const payee = (noteId, operationId, aussi = [], manuel = false) =>
  appel(`/notes/${noteId}/payee`, json('POST', { operation_id: operationId, aussi, manuel }))
// Rattachée à tort : la pièce rend la ligne du compte (tant que la saison n'est pas clôturée).
export const detacher = (noteId) => appel(`/notes/${noteId}/detacher`, { method: 'POST' })
// Le compte proposé par la lecture, créé au plan comptable (financier.md §8.2 bis).
export const creerCompte = (depenseId) => appel(`/depenses/${depenseId}/creer-compte`, { method: 'POST' })
// Vente encaissée en espèces : elle entre dans la caisse (financier.md §8.12).
export const especes = (noteId) => appel(`/notes/${noteId}/especes`, { method: 'POST' })
export const definirCategories = (libelles) => appel('/categories', json('PUT', { libelles }))
// La paie (financier.md §8.11) : « L'association a des salariés », éteinte par défaut.
export const paie = () => appel('/paie')
export const reglerPaie = (active) => appel('/paie', json('PUT', { active }))

export const urlJustificatifs = (noteId) => `${BASE}/notes/${noteId}/justificatifs.zip`

// Rapprochement des pièces (§7 sexies) : le PDF de l'état des pièces de la
// période face aux lignes du compte, pour le validateur.
// Puce Rapprocher (§7 septies) : le même état en JSON { paires, sans_paiement, lignes_sans_piece, rattachees }.
export function rapprochement(debut, fin) {
  const params = new URLSearchParams()
  if (debut) params.set('debut', debut)
  if (fin) params.set('fin', fin)
  return appel(`/rapprochement?${params}`)
}
export function urlRapprochement(debut, fin) {
  const params = new URLSearchParams()
  if (debut) params.set('debut', debut)
  if (fin) params.set('fin', fin)
  return `${BASE}/rapprochement.pdf?${params}`
}
export function urlExport(debut, fin, nature = 'frais') {
  const params = new URLSearchParams({ nature })
  if (debut) params.set('debut', debut)
  if (fin) params.set('fin', fin)
  const requete = params.toString()
  return `${BASE}/export.xlsx${requete ? `?${requete}` : ''}`
}

// --- Affichage ---

const FORMAT_EUROS = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' })
export const euros = (centimes) => FORMAT_EUROS.format((centimes ?? 0) / 100)

// "12,50" ou "12.5" -> 1250 ; null si illisible.
export function versCentimes(texte) {
  const propre = String(texte ?? '').replace(/\s|€/g, '').replace(',', '.')
  if (!/^\d+(\.\d{0,2})?$/.test(propre)) return null
  return Math.round(Number(propre) * 100)
}

export const versTexteMontant = (centimes) => (centimes == null ? '' : (centimes / 100).toFixed(2).replace('.', ','))

export function dateCourte(iso) {
  if (!iso) return ''
  return new Date(iso.length === 10 ? `${iso}T12:00:00` : iso).toLocaleDateString('fr-FR', {
    day: 'numeric',
    month: 'short',
  })
}

export const aujourdhui = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
// Emplacement des pièces manuelles (financier.md §8.13) :
// → { org_id, seasons: [{ id, name }], season_id, places: [{ nature, kind: 'docs' | 'drive', drive_id, path, by_month, default }] }
export const emplacements = (saison) => appel(`/emplacements${saison ? `?season_id=${saison}` : ''}`)
export const reglerEmplacement = (nature, place) => appel(`/emplacements/${nature}`, json('PUT', place))
export const creerRangement = (corps) => appel('/rangement', json('POST', corps))
// Les dossiers sous Financier › chemin (« / » entre les noms), saison en cours → [nom]
export const dossiersFinancier = (chemin = '') => appel(`/emplacements-docs?chemin=${encodeURIComponent(chemin)}`)
