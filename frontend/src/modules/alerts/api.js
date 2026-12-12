// Module Alertes (spec/modules/alertes.md), voir backend/src/alerts/.

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

async function requete(chemin, options = {}) {
  const reponse = await fetch(`${BASE_URL}${chemin}`, options)
  if (!reponse.ok) {
    const corps = await reponse.json().catch(() => null)
    const detail = typeof corps?.detail === 'string' ? corps.detail : null
    throw new Error(detail ?? `Requête échouée (${reponse.status})`)
  }
  return reponse.status === 204 ? null : reponse.json()
}

const json = (method, corps) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corps) })
const base = (ecoleId) => `/ecoles/${ecoleId}/alerts`

// { admins, topics, choices: { [thème]: { [compte]: canaux } }, me, manages_all }
export const tableau = (ecoleId) => requete(base(ecoleId))
export const choisir = (ecoleId, topic, accountId, channels) =>
  requete(`${base(ecoleId)}/choices`, json('PUT', { topic, account_id: accountId, channels }))
// `dueAt` : « 2026-12-15T09:00 », heure de Paris.
export const ajouter = (ecoleId, title, dueAt, channels, urgent) =>
  requete(`${base(ecoleId)}/reminders`, json('POST', { title, due_at: dueAt, channels, urgent }))
export const supprimer = (ecoleId, id) => requete(`${base(ecoleId)}/reminders/${id}`, { method: 'DELETE' })
// Canal « Appli » (§4) : mes bandeaux, jusqu'à ce que je les ferme.
export const bandeaux = (ecoleId) => requete(`${base(ecoleId)}/notices`)
export const fermerBandeau = (ecoleId, id) => requete(`${base(ecoleId)}/notices/${id}/seen`, { method: 'POST' })
// Alertes décrites (§2.2) : conversation [{ role: 'user'|'assistant', text }] →
// { understood, title, code, next: [{ date, heure, texte }], cost_usd }.
export const comprendre = (ecoleId, conversation) =>
  requete(`${base(ecoleId)}/understand`, json('POST', { conversation }))
export const ajouterRegle = (ecoleId, regle) => requete(`${base(ecoleId)}/rules`, json('POST', regle))
export const supprimerRegle = (ecoleId, id) => requete(`${base(ecoleId)}/rules/${id}`, { method: 'DELETE' })
