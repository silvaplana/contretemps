// « Plan comptable de départ » (spec/modules/financier.md §8.2 quater, Seb
// 11/12) : une nouvelle organisation choisit de partir du plan comptable
// général ou du plan comptable associatif, et voit ce qui change de l'un à l'autre.
import { useState } from 'react'
import * as api from '../api.js'
import './compta.css'

const NOTES = {
  general: { 706: 'Les cotisations des adhérents vont ici.', 758: 'Les dons vont ici.' },
  associatif: {},
}

export default function PlanDepart({ plan, onChoisi }) {
  const [base, setBase] = useState('general')
  const [ecarts, setEcarts] = useState(false)
  const [erreur, setErreur] = useState('')
  const [envoi, setEnvoi] = useState(false)

  const autre = base === 'general' ? 'associatif' : 'general'
  const ici = new Map(plan.startingCharts[base].map((c) => [c.number, c.label]))
  const ailleurs = new Map(plan.startingCharts[autre].map((c) => [c.number, c.label]))
  const numeros = [...new Set([...ici.keys(), ...ailleurs.keys()])].sort()
  const lignes = numeros
    .map((n) => ({ number: n, label: ici.get(n) ?? ailleurs.get(n), absent: !ici.has(n), change: ici.get(n) !== ailleurs.get(n) }))
    .filter((l) => (ecarts ? l.change : !l.absent))
  const classes = plan.classes.map((k) => ({ ...k, lignes: lignes.filter((l) => l.number.startsWith(k.id)) })).filter((k) => k.lignes.length)

  async function utiliser() {
    setEnvoi(true)
    try {
      await api.choisirPlanDepart(base)
      onChoisi()
    } catch (err) {
      setErreur(err.message)
      setEnvoi(false)
    }
  }

  return (
    <section className="fin-cp" aria-label="Plan comptable de départ">
      <h2>Plan comptable de départ</h2>
      <div className="fin-cp-niveau" role="group" aria-label="Plan de départ">
        {[
          ['general', 'Plan comptable général'],
          ['associatif', 'Plan comptable associatif'],
        ].map(([id, label]) => (
          <button key={id} type="button" className={base === id ? 'is-active' : ''} aria-pressed={base === id} onClick={() => setBase(id)}>
            {label}
          </button>
        ))}
      </div>
      <p className="muted">
        {base === 'general'
          ? `Le plan des entreprises : ${ici.size} comptes de départ. Il n’a pas de compte « Cotisations » ni « Dons » : les cotisations vont en 706, les dons en 758.`
          : `Le plan général, plus les comptes propres aux associations (756 Cotisations, 754 Dons) : ${ici.size} comptes de départ.`}{' '}
        Les lignes en couleur changent d’un plan à l’autre. Ensuite, vous ajoutez et renommez les comptes comme vous voulez.
      </p>
      <label className="fin-depart-case">
        <input type="checkbox" checked={ecarts} onChange={(e) => setEcarts(e.target.checked)} /> Seulement ce qui change entre les deux
      </label>
      {classes.map((classe) => (
        <div key={classe.id} className="fin-cp-carte">
          <h3>{`Classe ${classe.id} · ${classe.label}`}</h3>
          {classe.lignes.map((l) => (
            <div key={l.number} className={`fin-cp-compte${l.change ? ' fin-depart-change' : ''}${l.absent ? ' fin-depart-absent' : ''}`}>
              <span className="fin-cp-num">{l.number}</span>
              <span>
                {l.label}
                {(l.absent || NOTES[base][l.number]) && <small>{l.absent ? 'Pas dans ce plan.' : NOTES[base][l.number]}</small>}
              </span>
            </div>
          ))}
        </div>
      ))}
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
      <button type="button" className="btn btn--primary" disabled={envoi} onClick={utiliser}>
        Utiliser ce plan
      </button>
    </section>
  )
}
