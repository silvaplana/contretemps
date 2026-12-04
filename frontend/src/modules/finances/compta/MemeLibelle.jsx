// Comptes, après une catégorisation (spec/modules/financier.md §8.4, Seb 4/12) :
// l'appli propose de mettre dans le même compte les autres transactions au
// même libellé, puis laisse 10 s pour annuler. Quand une habitude est sûre,
// elle catégorise toute seule et le dit ici.
import { useEffect, useState } from 'react'
import * as api from '../api.js'

// suite : la réponse de l'enregistrement de la fiche ({ lines, similar, autoDone }).
export default function MemeLibelle({ suite, onChange, onClose }) {
  const [faites, setFaites] = useState(null) // les transactions qu'on vient de catégoriser, annulables
  const [erreur, setErreur] = useState('')
  const compte = suite.lines?.[0]
  const autres = suite.similar?.operationIds ?? []
  const question = !erreur && !faites && autres.length > 0 && compte

  // Sans question en attente, le bandeau s'en va tout seul au bout de 10 s.
  useEffect(() => {
    if (question) return undefined
    const minuteur = setTimeout(onClose, 10000)
    return () => clearTimeout(minuteur)
  }, [question, onClose])

  async function faire(action) {
    setErreur('')
    try {
      await action()
      onChange()
    } catch (err) {
      setErreur(err.message)
    }
  }

  const nomCompte = compte ? `${compte.number} ${compte.label}` : ''
  if (erreur) return <div className="fin-proposes__bandeau"><span>{erreur}</span></div>
  if (question) {
    return (
      <div className="fin-proposes__bandeau fin-memelibelle">
        <span>
          {autres.length > 1
            ? `Mettre aussi les ${autres.length} autres « ${suite.similar.name} » dans ${nomCompte} ?`
            : `Mettre aussi l’autre « ${suite.similar.name} » dans ${nomCompte} ?`}
        </span>
        <span className="fin-memelibelle__touches">
          <button type="button" className="btn btn--link" onClick={() => faire(async () => { await api.confirmerTransactions(autres, compte.accountId); setFaites(autres) })}>
            Oui
          </button>
          <button type="button" className="btn btn--link" onClick={onClose}>
            Non
          </button>
        </span>
      </div>
    )
  }
  if (faites) {
    return (
      <div className="fin-proposes__bandeau">
        <span>{faites.length > 1 ? `${faites.length} transactions mises dans ${nomCompte}` : `1 transaction mise dans ${nomCompte}`}</span>
        <button type="button" className="btn btn--link" onClick={() => faire(async () => { await api.retirerComptes(faites); onClose() })}>
          Annuler
        </button>
      </div>
    )
  }
  if (suite.autoDone > 0) {
    return (
      <div className="fin-proposes__bandeau">
        <span>
          {suite.autoDone > 1
            ? `${suite.autoDone} autres transactions catégorisées automatiquement, d’après vos habitudes.`
            : '1 autre transaction catégorisée automatiquement, d’après vos habitudes.'}
        </span>
      </div>
    )
  }
  return null
}
