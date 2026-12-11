// Comptes (module serveur `finances`, voir spec/modules/financier.md et
// backend/src/finances/receiver.py). Session et école choisie ajoutées par
// api/identite.js.

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const BASE = `${BASE_URL}/finances`

async function appel(chemin, options = {}) {
  const reponse = await fetch(`${BASE}${chemin}`, options)
  if (!reponse.ok) {
    let message = `Requête échouée (${reponse.status})`
    try {
      const { detail } = await reponse.json()
      if (typeof detail === 'string') message = detail
    } catch {
      // réponse sans JSON : message par défaut
    }
    throw new Error(message)
  }
  return reponse.status === 204 ? null : reponse.json()
}

// Historique de tous les comptes (accountId absent) ou d'un seul.
export const historique = (accountId) => appel(accountId ? `/ledger?account=${accountId}` : '/ledger')

// Relevés PDF ou archives : compte rendu { imported, skipped, errors }.
// choix : un par relevé, validés dans la revue (id du compte, "new", "skip").
// saisons : saisons passées à créer, validées dans la revue ({ name, start, end }).
export function importerReleves(fichiers, choix, saisons) {
  const body = new FormData()
  for (const fichier of fichiers) body.append('files', fichier)
  if (choix) body.append('choices', JSON.stringify(choix))
  if (saisons?.length) body.append('seasons', JSON.stringify(saisons))
  return appel('/import', { method: 'POST', body })
}

// Revue de l'import, sans rien écrire : { accounts: [{ id, name }], rows:
// [{ file, what, operations, account, newAccount, already, error }] }.
export function apercuReleves(fichiers) {
  const body = new FormData()
  for (const fichier of fichiers) body.append('files', fichier)
  return appel('/import/preview', { method: 'POST', body })
}

// Grille des relevés, saison par saison (backend statement_calendar) :
// { seasons: [{ id, name, current, accounts: [{ id, name, months: [{ month, state, file, docId }] }] }] }.
export const grilleReleves = () => appel('/statements/calendar')

// Saisons de l'école : { seasons: [{ id, name, startDate, endDate, current }], today }.
export const saisons = () => appel('/seasons')

// Connexion bancaire (backend/src/finances/bank.py) : { configured,
// connected, bank, psuType, validUntil, lastSyncAt, lastError, accounts }.
export const banque = () => appel('/bank')
export const banques = (q) => appel(`/bank/banks?q=${encodeURIComponent(q)}`)
// L'adresse de la banque où aller s'identifier : { url }.
export const connecterBanque = (bank, psuType) => appel('/bank/connect', json('POST', { bank, psuType }))
export const suivreComptes = (uids) => appel('/bank/accounts', json('PUT', { uids }))
export const actualiserBanque = () => appel('/bank/sync', { method: 'POST' })
export const renommerCompte = (id, name) => appel(`/accounts/${id}`, json('PUT', { name }))
export const numeroterCompte = (id, ledgerNumber) => appel(`/accounts/${id}`, json('PUT', { ledgerNumber }))

export function euros(montant) {
  return `${montant.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`
}

export function dateFr(isoDate) {
  const [year, month, day] = isoDate.split('-')
  return `${day}/${month}/${year}`
}

// Comptes ⋯ › Balance (§8.6) : { seasonId, seasonName, start, end, knownUntil, seasons, accounts }.
export function balance({ seasonId, start, end } = {}) {
  const q = new URLSearchParams()
  if (seasonId) q.set('season_id', seasonId)
  if (start) q.set('start', start)
  if (end) q.set('end', end)
  const qs = q.toString()
  return appel(`/balance${qs ? `?${qs}` : ''}`)
}
// Compte de résultat : la saison à côté de la saison d'avant, mêmes dates.
export function compteDeResultat({ seasonId, start, end } = {}) {
  const q = new URLSearchParams()
  if (seasonId) q.set('season_id', seasonId)
  if (start) q.set('start', start)
  if (end) q.set('end', end)
  const qs = q.toString()
  return appel(`/income-statement${qs ? `?${qs}` : ''}`)
}

export const urlBalancePdf = (seasonId, start, end) => `${BASE}/balance/pdf?season_id=${seasonId}&start=${start}&end=${end}`

// --- Bilan (sous-module, spec §4) ---

const json = (method, corps) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corps) })

// Bilans de la saison, modèles et états possibles, nombre de bilans par saison.
export const bilans = (seasonId) => appel(`/reports?seasonId=${seasonId}`)
export const bilan = (id) => appel(`/reports/${id}`)
export const creerBilan = (donnees) => appel('/reports', json('POST', donnees))
export const modifierBilan = (id, donnees) => appel(`/reports/${id}`, json('PUT', donnees))
export const supprimerBilan = (id) => appel(`/reports/${id}`, { method: 'DELETE' })
// Lance le calcul (tableau + analyse) : le bilan revient en « running ».
export const calculerBilan = (id, donnees) => appel(`/reports/${id}/run`, json('POST', donnees))
export const urlTelechargementBilan = (id, format) => `${BASE}/reports/${id}/download?format=${format}`

// --- Assemblée générale (sous-module, spec §5) ---

const fichier = (chemin, f) => {
  const body = new FormData()
  body.append('file', f)
  return appel(chemin, { method: 'POST', body })
}

// AG de la saison, modèles et états, bilan et PowerPoint modèle par défaut,
// nombre d'AG par saison.
export const assemblees = (seasonId) => appel(`/assemblies?seasonId=${seasonId}`)
export const assemblee = (id) => appel(`/assemblies/${id}`)
export const creerAssemblee = (donnees) => appel('/assemblies', json('POST', donnees))
export const modifierAssemblee = (id, donnees) => appel(`/assemblies/${id}`, json('PUT', donnees))
export const supprimerAssemblee = (id) => appel(`/assemblies/${id}`, { method: 'DELETE' })
// Lance la préparation du PowerPoint : l'AG revient en « running ».
export const produireAssemblee = (id, donnees) => appel(`/assemblies/${id}/run`, json('POST', donnees))
// PowerPoint retouché par le trésorier, PowerPoint modèle de l'AG, modèle général de l'école.
export const envoyerPptModifie = (id, f) => fichier(`/assemblies/${id}/upload`, f)
export const envoyerPptModele = (id, f) => fichier(`/assemblies/${id}/model`, f)
export const envoyerModeleGeneral = (f) => fichier('/assemblies/template', f)
export const copierPptModele = (id, sourceId, kind) => appel(`/assemblies/${id}/model`, json('PUT', { sourceId, kind }))
export const sourcesDeModele = (exclude) => appel(`/assemblies/model-sources${exclude == null ? '' : `?exclude=${exclude}`}`)
export const urlTelechargementAssemblee = (id, kind) => `${BASE}/assemblies/${id}/download${kind ? `?kind=${kind}` : ''}`
export const diapos = (id, kind) => appel(`/assemblies/${id}/files/${kind}/slides`)
export const urlDiapo = (id, kind, image) => `${BASE}/assemblies/${id}/files/${kind}/slides/${image}.png`

// --- Prévisionnel (sous-module, spec §6) ---

// Prévisionnels de la saison, modèles et états possibles, nombre par saison.
export const previsionnels = (seasonId) => appel(`/forecasts?seasonId=${seasonId}`)
export const previsionnel = (id) => appel(`/forecasts/${id}`)
export const creerPrevisionnel = (donnees) => appel('/forecasts', json('POST', donnees))
export const modifierPrevisionnel = (id, donnees) => appel(`/forecasts/${id}`, json('PUT', donnees))
export const supprimerPrevisionnel = (id) => appel(`/forecasts/${id}`, { method: 'DELETE' })
// Lance le calcul (formule + courbe) : le prévisionnel revient en « running ».
export const calculerPrevisionnel = (id, donnees) => appel(`/forecasts/${id}/run`, json('POST', donnees))
// Rejoue la formule avec la position des curseurs (sans rappeler le modèle).
export const reglerPrevisionnel = (id, params) => appel(`/forecasts/${id}/params`, json('PUT', { params }))
// Image (png) ou PDF, avec les saisons comparées à l'écran.
export const urlTelechargementPrevisionnel = (id, format, seasonIds) =>
  `${BASE}/forecasts/${id}/download?format=${format}&seasons=${seasonIds.join(',')}`

// --- Comptabilité (spec §8) : plan comptable, compte sur chaque ligne, caisse ---

// { level, natures: [{ id, label }], accounts: [{ id, number, label, nature, event, keywords, active, used }] }.
export const planComptable = () => appel('/chart')
export const choisirNiveau = (level) => appel('/chart/level', json('PUT', { level }))
export const choisirPlanDepart = (base) => appel('/chart/base', json('PUT', { base }))
// Journal des copies du plan (§8.7) : { id, takenAt, comment, accounts }.
export const memoriserPlan = (comment) => appel('/chart/snapshot', json('POST', { comment }))
// « Proposer des comptes » (Seb, 20/11) : sous-comptes d'après les transactions, à cocher ; annulable juste après.
export const comptesProposes = () => appel('/chart/proposals')
export const creerComptesProposes = (items) => appel('/chart/proposals', json('POST', { items }))
export const annulerComptesProposes = (items) => appel('/chart/proposals/undo', json('POST', { items }))
export const creerCompte = (donnees) => appel('/chart', json('POST', donnees))
export const modifierCompte = (id, donnees) => appel(`/chart/${id}`, json('PUT', donnees))
export const supprimerCompte = (id) => appel(`/chart/${id}`, { method: 'DELETE' })
// Fiche d'une opération : { id, date, label, details, amount, bankAccount, transfer, lines, proposal, piece, level }.
export const operation = (id) => appel(`/operations/${id}`)
// Ventilation confirmée : [{ accountId, amount }] ; une seule ligne = tout le montant ; vide = compte retiré.
export const ventiler = (id, lines) => appel(`/operations/${id}/accounts`, json('PUT', { lines }))
// Caisse : { balance, asOf, lines: [{ id, date, label, amount, account, transferOperationId }] }.
export const caisse = () => appel('/cash')
export const ajouterLigneCaisse = (donnees) => appel('/cash', json('POST', donnees))
export const supprimerLigneCaisse = (id) => appel(`/cash/${id}`, { method: 'DELETE' })

// --- Documents de l'AG (spec §8.6), sous un bilan ---

// { level, documents: [{ id, title, format, level }], synthese: {...} }.
export const documentsAG = (reportId) => appel(`/reports/${reportId}/documents`)
export const urlDocumentAG = (reportId, kind) => `${BASE}/reports/${reportId}/documents/${kind}`
// Rapport financier rédigé (financier.md §8.6) : le modèle écrit, l'appli place les chiffres.
export const rapportFinancier = (reportId) => appel(`/reports/${reportId}/rapport`)
// « Ce qu'il faut changer » sous le rapport (Seb, 20/11), et son retour en arrière.
export const corrigerRapport = (reportId, instruction) => appel(`/reports/${reportId}/rapport/correction`, json('POST', { instruction }))
export const annulerCorrectionRapport = (reportId) => appel(`/reports/${reportId}/rapport/correction`, { method: 'DELETE' })
export const redigerRapport = (reportId, donnees) => appel(`/reports/${reportId}/rapport`, json('POST', donnees))
export const urlRapportFinancier = (reportId, format, nom) =>
  `${BASE}/reports/${reportId}/rapport/download?format=${format}${nom ? `&name=${encodeURIComponent(nom)}` : ''}`
// Niveau Complet (financier.md §8.7) : soldes de départ, clôture, écritures d'une opération.
export const soldesDepart = (seasonId) => appel(`/opening-balances/${seasonId}`)
export const enregistrerSoldesDepart = (seasonId, accounts) => appel(`/opening-balances/${seasonId}`, json('PUT', { accounts }))
// Les soldes de clôture lus dans la Balance de l'an dernier (Docs), à vérifier puis « Utiliser ces soldes » (§8.7).
export const soldesPrecedents = (seasonId) => appel(`/opening-balances/${seasonId}/previous`)
export const cloturer = (reportId) => appel(`/reports/${reportId}/close`, { method: 'POST' })
export const rouvrir = (reportId) => appel(`/reports/${reportId}/close`, { method: 'DELETE' })
// Bilan › Préparer, étapes 6 et 7 (§8.10, Seb 10/11) : les documents de la saison d'après
// ceux de l'an dernier (rien n'est rangé dans Docs), la clôture.
export const documentsSaison = (seasonId) => appel(`/seasons/${seasonId}/documents`)
export const choisirDocuments = (seasonId, items) => appel(`/seasons/${seasonId}/documents`, json('PUT', { items }))
// « Voir » dans OnlyOffice, en lecture seule, sans ranger le fichier dans Docs (Seb 13/11).
export const apercuDocumentSaison = (seasonId, kind, nom) => appel(`/seasons/${seasonId}/documents/${kind}/preview?name=${encodeURIComponent(nom)}`)
export const apercuRapportFinancier = (reportId, nom) => appel(`/reports/${reportId}/rapport/preview?name=${encodeURIComponent(nom)}`)
// « Refaire la présentation » d'un document « Comme l'an dernier » (Seb, 20/11).
export const refaireMiseEnPage = (seasonId, kind) => appel(`/seasons/${seasonId}/documents/${kind}/layout`, { method: 'DELETE' })
// Étape 7 : la trésorière dépose les documents de la saison clôturée dans Docs (Seb 13/11).
export const deposerDocumentsSaison = (seasonId) => appel(`/seasons/${seasonId}/documents/deposit`, { method: 'POST' })
// Budget prévisionnel de la saison suivante (Bilan › Préparer, étape 6).
export const budget = (seasonId) => appel(`/seasons/${seasonId}/budget`)
export const enregistrerBudget = (seasonId, lines) => appel(`/seasons/${seasonId}/budget`, json('PUT', { lines }))
export const reprendreRealise = (seasonId) => appel(`/seasons/${seasonId}/budget/realised`, { method: 'POST' })

export const urlDocumentSaison = (seasonId, kind, nom) => `${BASE}/seasons/${seasonId}/documents/${kind}/file?name=${encodeURIComponent(nom)}`
export const bilanDuRapport = (seasonId) => appel(`/seasons/${seasonId}/rapport-report`, { method: 'POST' })
export const cloturerSaison = (seasonId) => appel(`/seasons/${seasonId}/close`, { method: 'POST' })
export const rouvrirSaison = (seasonId) => appel(`/seasons/${seasonId}/close`, { method: 'DELETE' })
// « Repartir à zéro sur cette saison » (§8.7) : le nom de la saison retapé confirme.
export const repartirAZero = (seasonId, confirm, snapshotId) => appel(`/seasons/${seasonId}/reset`, json('POST', { confirm, snapshotId }))
export const ecritures = (operationId) => appel(`/operations/${operationId}/entries`)
// Bilan › Préparer (financier.md §8.10) : l'état des six étapes d'une saison, et « Valider le compte ».
export const preparation = (seasonId) => appel(`/seasons/${seasonId}/preparation`)
// Étape 4 : les écritures à la main de la saison (journal OD, niveau Complet).
export const ecrituresManuelles = (seasonId) => appel(`/seasons/${seasonId}/manual-entries`)
export const ajouterEcriture = (seasonId, donnees) => appel(`/seasons/${seasonId}/manual-entries`, json('POST', donnees))
export const supprimerEcriture = (id) => appel(`/manual-entries/${id}`, { method: 'DELETE' })
// Étape 4 : les écritures de fin d'année (§8.14, Engagement) : propositions, « Valider mes choix », « Annuler ».
export const ecrituresFinAnnee = (seasonId) => appel(`/seasons/${seasonId}/year-end`)
export const validerEcrituresFinAnnee = (seasonId, items) => appel(`/seasons/${seasonId}/year-end`, json('POST', { items }))
export const annulerEcrituresFinAnnee = (seasonId) => appel(`/seasons/${seasonId}/year-end`, { method: 'DELETE' })
// Étape 6 : l'explication d'un compte en écart avec la saison précédente (vide = effacée).
export const expliquerCompte = (seasonId, number, note) => appel(`/seasons/${seasonId}/notes/${encodeURIComponent(number)}`, json('PUT', { note }))
// Comptes, après une catégorisation (Seb 4/12) : le même compte sur les autres transactions au même libellé, puis « Annuler ».
export const confirmerTransactions = (operationIds, accountId) => appel('/operations/confirm-accounts', json('POST', { operationIds, accountId }))
export const retirerComptes = (operationIds) => appel('/operations/unconfirm-accounts', json('POST', { operationIds }))
export const validerCompte = (seasonId, operationIds, accountId) =>
  appel(`/seasons/${seasonId}/confirm-accounts`, json('POST', { operationIds, accountId }))
// L'œil des documents de l'AG : produit le fichier, le range dans Docs › Financier › AG, rend { id, orgId }.
export const documentAGDansDocs = (reportId, kind) => appel(`/reports/${reportId}/documents/${kind}/docs`, { method: 'POST' })
export const rapportDansDocs = (reportId, format) => appel(`/reports/${reportId}/rapport/docs?format=${format}`, { method: 'POST' })
