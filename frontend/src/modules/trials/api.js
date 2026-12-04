// Module Essai (spec/modules/essai.md), voir backend/src/trials/.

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
const base = (ecoleId) => `/ecoles/${ecoleId}/trials`

// Admin > Essais (administrateurs).
export const reglages = (ecoleId) => requete(`${base(ecoleId)}/settings`)
export const enregistrerReglages = (ecoleId, r) => requete(`${base(ecoleId)}/settings`, json('PUT', r))
export const inscrits = (ecoleId) => requete(`${base(ecoleId)}/students`)
export const fiche = (ecoleId, id) => requete(`${base(ecoleId)}/students/${id}`)
export const modifier = (ecoleId, id, champs) => requete(`${base(ecoleId)}/students/${id}`, json('PATCH', champs))
export const supprimer = (ecoleId, id) => requete(`${base(ecoleId)}/students/${id}`, { method: 'DELETE' })
export const coursAujourdhui = (ecoleId, id) => requete(`${base(ecoleId)}/students/${id}/courses`, { method: 'POST' })
export const scanner = (ecoleId, code) => requete(`${base(ecoleId)}/checkin`, json('POST', { code }))
// Inscription à la séance (§4 bis) : une ligne « Prénom, Nom, 06 ou mail » ;
// `replaces` = l'élève de la ligne corrigée au crayon.
// La feuille du jour : vierge le lendemain.
export const feuilleDuJour = (ecoleId) => requete(`${base(ecoleId)}/session-signups`)
export const inscrireALaSeance = (ecoleId, text, replaces = null) =>
  requete(`${base(ecoleId)}/session-signups`, json('POST', { text, replaces }))
// Mail d'invitation (§4 ter).
export const modeleInvitation = (ecoleId) => requete(`${base(ecoleId)}/invitation`)
export const reglerInvitation = (ecoleId, r) => requete(`${base(ecoleId)}/invitation`, json('PUT', r))
export const messageInvitation = (ecoleId, id, kind) => requete(`${base(ecoleId)}/students/${id}/invitation?kind=${kind}`)
export const inviter = (ecoleId, id, subject, text) =>
  requete(`${base(ecoleId)}/students/${id}/invitation`, json('POST', { subject, text }))
export const essaiInvitation = (ecoleId, id, subject, text) =>
  requete(`${base(ecoleId)}/students/${id}/invitation/test`, json('POST', { subject, text }))

// Page publique, sans compte.
export const pagePublique = (orgId) => requete(`/trials/public/orgs/${orgId}/page`)
export const inscrire = (orgId, formulaire) =>
  requete(`/trials/public/orgs/${orgId}/registrations`, { method: 'POST', body: formulaire })
