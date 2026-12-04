import { useEffect, useRef, useState } from 'react'
import * as api from './api.js'
import './essais.css'

// Admin > Essais > Inscription (spec/modules/essai.md §4 bis, maquette
// https://claude.ai/artifact/DNeu8BsD9MFJB3GSPjrePG) : plein écran, en gros,
// rempli par les élèves eux-mêmes au début du cours. Chaque Valider enregistre
// la personne dans le tableau Élèves à l'essai.

// Les 3 derniers caractères cachés, pour que le suivant ne lise pas le 06 ou le mail.
const masquer = (t) => (t.length > 3 ? `${t.slice(0, -3)}•••` : t)

function avis(r) {
  if (!r?.previous) return null
  const n = r.previous
  return {
    phrase: `${r.student.first_name} ${r.student.last_name} a déjà ${n === 1 ? 'un cours' : `${n} cours`} d'essai.`,
    rang: ` (${n + 1}e cours)`,
  }
}

export default function Inscription({ ecoleId, onQuitter }) {
  // Lignes validées : { texte, resultat } ; `edition` = la ligne rouverte au crayon.
  const [lignes, setLignes] = useState([])
  const [brouillon, setBrouillon] = useState('')
  const [edition, setEdition] = useState(null)
  const [erreur, setErreur] = useState('')
  const [envoi, setEnvoi] = useState(false)
  const champ = useRef(null)

  // Même feuille toute la journée : on retrouve les inscrits du jour en rouvrant l'écran.
  useEffect(() => {
    api
      .feuilleDuJour(ecoleId)
      .then((f) => setLignes((l) => (l.length ? l : f.map((x) => ({ texte: x.text, resultat: x.result })))))
      .catch((e) => setErreur(e.message))
  }, [ecoleId])

  useEffect(() => {
    if (edition === null) champ.current?.focus()
  }, [edition, lignes.length])

  async function valider() {
    const texte = brouillon.trim()
    if (!texte || envoi) return
    setEnvoi(true)
    setErreur('')
    try {
      const resultat = await api.inscrireALaSeance(ecoleId, texte)
      setLignes((l) => [...l, { texte, resultat }])
      setBrouillon('')
    } catch (e) {
      setErreur(e.message)
    } finally {
      setEnvoi(false)
    }
  }

  // Crayon : rouvre la ligne en entier ; la coche l'enregistre à nouveau.
  async function basculer(i) {
    if (edition?.i !== i) {
      setEdition({ i, texte: lignes[i].texte })
      return
    }
    const texte = edition.texte.trim()
    if (texte && texte !== lignes[i].texte) {
      setErreur('')
      try {
        const resultat = await api.inscrireALaSeance(ecoleId, texte, lignes[i].resultat.student.id)
        setLignes((l) => l.map((x, j) => (j === i ? { texte, resultat } : x)))
      } catch (e) {
        setErreur(e.message)
        return
      }
    }
    setEdition(null)
  }

  // Juste la date, « Vendredi 4 décembre » (Seb, 4 décembre 2026).
  const jourLong = new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })
  const jour = jourLong.charAt(0).toUpperCase() + jourLong.slice(1)

  return (
    <div className="seance" role="dialog" aria-modal="true" aria-label={jour}>
      <div className="seance__haut">
        <button type="button" className="seance__croix" onClick={onQuitter} aria-label="Quitter">
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </div>
      <h1 className="seance__titre">{jour}</h1>
      <div className="seance__liste">
        {lignes.map((l, i) => {
          const a = avis(l.resultat)
          const ouverte = edition?.i === i
          return (
            <div key={i} className="seance__eleve">
              <div className="seance__rangee">
                {ouverte ? (
                  <input
                    id={`seance-eleve-${i + 1}`}
                    className="seance__champ seance__champ--edition"
                    type="text"
                    autoComplete="off"
                    aria-label={`Ligne ${i + 1}`}
                    value={edition.texte}
                    onChange={(e) => setEdition({ i, texte: e.target.value })}
                    onKeyDown={(e) => e.key === 'Enter' && basculer(i)}
                  />
                ) : (
                  <div className="seance__fige">
                    {masquer(l.texte)}
                    {a?.rang}
                  </div>
                )}
                <button
                  type="button"
                  className={`seance__crayon${ouverte ? ' seance__crayon--ok' : ''}`}
                  onClick={() => basculer(i)}
                  aria-label={ouverte ? 'Fini' : 'Modifier'}
                >
                  {ouverte ? (
                    <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M5 12.5l4.5 4.5L19 7.5" />
                    </svg>
                  ) : (
                    <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M4 20h4L19 9l-4-4L4 16v4z" />
                      <path d="M13.5 6.5l4 4" />
                    </svg>
                  )}
                </button>
              </div>
              {a && <p className="seance__avis">{a.phrase}</p>}
            </div>
          )
        })}
        <div className="seance__eleve">
          {/* Seb, 4 décembre : la consigne au lieu de « Élève n » ; elle
              disparaît des lignes validées. */}
          <label className="seance__label seance__label--courant" htmlFor="seance-eleve">
            Inscrivez vos prénom, nom, 06 ou mail
          </label>
          <input
            id="seance-eleve"
            ref={champ}
            className="seance__champ"
            type="text"
            autoComplete="off"
            placeholder="Prénom, Nom, 06 ou mail"
            value={brouillon}
            onChange={(e) => setBrouillon(e.target.value)}
            // Le clavier s'ouvre : le champ remonte au milieu de l'écran.
            onFocus={(e) => setTimeout(() => e.target.scrollIntoView({ block: 'center', behavior: 'smooth' }), 300)}
            onKeyDown={(e) => e.key === 'Enter' && valider()}
          />
        </div>
        {erreur && <p className="seance__erreur">{erreur}</p>}
      </div>
      <div className="seance__bas">
        <button type="button" className="seance__valider" onClick={valider} disabled={envoi || !brouillon.trim()}>
          Valider
        </button>
      </div>
    </div>
  )
}
