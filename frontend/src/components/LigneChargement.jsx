import { useEffect, useState } from 'react'
import * as miseAJour from '../utils/miseAJour.js'

// Sous le bandeau du haut, quand le serveur tarde (voir utils/miseAJour.js) :
// « Chargement… » après 1 s, « Pas de réseau, nouvel essai… » après 5 s
// sans réponse. Rien pendant une mise en ligne : le bandeau jaune le dit.
export default function LigneChargement() {
  const [etat, setEtat] = useState(miseAJour.etatAttente)
  const [miseEnLigne, setMiseEnLigne] = useState(miseAJour.estInjoignable)
  useEffect(() => miseAJour.surAttente(setEtat), [])
  useEffect(() => miseAJour.surChangement(setMiseEnLigne), [])
  if (!etat || miseEnLigne) return null
  return (
    <div className="ligne-chargement" role="status">
      {etat === 'chargement' ? (
        <>
          <svg className="ligne-chargement__roue" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" aria-hidden="true">
            <path d="M12 3a9 9 0 1 1-9 9" />
          </svg>
          Chargement…
        </>
      ) : (
        <>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M2 8.8a15 15 0 0 1 20 0" />
            <path d="M5 12.5a10 10 0 0 1 14 0" />
            <path d="M8.5 16a5 5 0 0 1 7 0" />
            <path d="M3 3l18 18" />
          </svg>
          Pas de réseau, nouvel essai…
        </>
      )}
    </div>
  )
}
