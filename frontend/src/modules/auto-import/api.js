// Importation automatique de pièces (spec/modules/import-auto-pieces.md) — voir
// backend/src/auto_import/. Accès au Financier seulement ; sous-module
// éteint : 404.

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

async function requete(chemin, options = {}) {
  const reponse = await fetch(`${BASE_URL}${chemin}`, {
    ...options,
    headers: { 'Content-Type': 'application/json' },
  })
  if (!reponse.ok) {
    const corps = await reponse.json().catch(() => null)
    const erreur = new Error(typeof corps?.detail === 'string' ? corps.detail : `Requête échouée (${reponse.status})`)
    erreur.status = reponse.status
    throw erreur
  }
  return reponse.status === 204 ? null : reponse.json()
}

// → { rules: [...], seasons: [{ id, name }], drives: [{ id, name, provider }], mail_boxes: [{ id, name }] }
export const etat = () => requete('/auto-import')
// Le sous-module est-il allumé pour cette personne ? (entrée du menu ⋯)
export const disponible = () => etat().then(() => true, () => false)
export const creer = () => requete('/auto-import', { method: 'POST' })
export const enregistrer = (regle) => requete(`/auto-import/${regle.id}`, { method: 'PUT', body: JSON.stringify(regle) })
export const effacer = (id) => requete(`/auto-import/${id}`, { method: 'DELETE' })
// « Regarder maintenant » → { created, message }
export const regarder = (id) => requete(`/auto-import/${id}/run`, { method: 'POST' })
// « Voir » → { notes }
export const pieces = (id) => requete(`/auto-import/${id}/pieces`)
// Dossiers de Docs → [{ id, name, space }]
export const dossiersDocs = (parent) => requete(`/auto-import-docs-folders${parent ? `?parent=${parent}` : ''}`)
// Source HelloAsso → { formulas: [nom], accounts: [{ id, libelle, code }] }
export const helloasso = (saison) => requete(`/auto-import-helloasso${saison ? `?season_id=${saison}` : ''}`)
// « Ajouter au plan » le compte des licences à reverser → { id, code, libelle }
export const ajouterCompteLicences = () => requete('/auto-import-helloasso/licence-account', { method: 'POST' })
// Nouveaux fichiers des sources dossier (Seb, 16/12) → [{ rule_id, name, place, count }]
export const nouveaux = () => requete('/auto-import-pending')
// « Importer » → { created }
export const importerNouveaux = () => requete('/auto-import-pending/import', { method: 'POST' })
// « + › Choisir sur un drive » : un dossier de Docs (sans drive) ou d'un drive
// → { folders: [{ ref, name }], files: [{ key, name, done }] }
export const parcourir = (driveId, dossier) => {
  const q = new URLSearchParams()
  if (driveId) q.set('drive_id', driveId)
  if (dossier) q.set('folder', dossier)
  return requete(`/auto-import-browse?${q}`)
}
// « Créer N pièces » → { notes } pour la revue
export const choisir = (cles) => requete('/auto-import-browse/pick', { method: 'POST', body: JSON.stringify({ keys: cles }) })
