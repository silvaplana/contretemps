import { useEffect, useState } from 'react'
import * as api from './api.js'
import * as sessionApi from '../../api/session.js'
import { ouvrirOnglet } from '../../app/connexions.js'
import './alerts.css'

// Canal « Bandeau appli » des Alertes (spec/modules/alertes.md §4) : un bandeau
// tout en haut de l'appli ouverte (rouge = « Alerte », jaune = « Info »), au-dessus de l'en-tête, relu chaque minute ; ✕ le ferme pour de bon,
// « Voir » ouvre l'écran du thème (`link` : « onglet:sous-onglet ») et le ferme.
const RELIRE_MS = 60000

export default function BandeauAlertes({ ecoleId }) {
  const [bandeaux, setBandeaux] = useState([])

  useEffect(() => {
    let annule = false
    const lire = () =>
      api
        .bandeaux(ecoleId)
        .then((liste) => !annule && setBandeaux(liste))
        .catch(() => {})
    lire()
    const minuteur = setInterval(lire, RELIRE_MS)
    const auRetour = () => document.visibilityState === 'visible' && lire()
    document.addEventListener('visibilitychange', auRetour)
    return () => {
      annule = true
      clearInterval(minuteur)
      document.removeEventListener('visibilitychange', auRetour)
    }
  }, [ecoleId])

  function fermer(id) {
    setBandeaux((liste) => liste.filter((b) => b.id !== id))
    api.fermerBandeau(ecoleId, id).catch(() => {})
  }

  function voir(b) {
    const [onglet, sousOnglet] = b.link.split(':')
    if (sousOnglet) {
      // Lu par Admin à son affichage, et entendu s'il est déjà affiché.
      sessionApi.sauvegarderEcran(onglet, sousOnglet)
      window.dispatchEvent(new CustomEvent('app-ouvrir-sous-onglet', { detail: { onglet, sousOnglet } }))
    }
    ouvrirOnglet(onglet)
    fermer(b.id)
  }

  if (!bandeaux.length) return null
  return (
    <div className="alertes__bandeaux" role="status">
      {bandeaux.map((b) => (
        <div key={b.id} className={`alertes__bandeau${b.urgent ? '' : ' alertes__bandeau--info'}`}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9" />
            <path d="M10 20a2 2 0 0 0 4 0" />
          </svg>
          <span>{b.text}</span>
          {b.link && (
            <button type="button" className="alertes__voir" onClick={() => voir(b)}>
              Voir
            </button>
          )}
          <button type="button" aria-label="Fermer" onClick={() => fermer(b.id)}>
            ✕
          </button>
        </div>
      ))}
    </div>
  )
}
