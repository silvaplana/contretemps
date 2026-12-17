import { useEffect, useState } from 'react'
import * as api from '../../api/notesFrais.js'
import Modal from '../../components/Modal.jsx'
import * as autoImportApi from '../auto-import/api.js'
import { ChoixDossier } from '../auto-import/ImportAuto.jsx'
import { Trombone } from './commun.jsx'

// Puce À traiter (Seb, 17/12 ; maquette F38Wy391i8ko5c8JMJv7FL) : les fichiers
// du dossier d'entrée (un seul, pour toutes les saisons) et des sources dossier
// des imports, pas encore lus. « Traiter » en fait des pièces À valider ; le
// fichier ne quitte son dossier qu'à la validation.
export default function ATraiter({ etat, onEtat, onTraite }) {
  const [enCours, setEnCours] = useState(null) // clé ou 'tous'
  const [erreur, setErreur] = useState('')
  const [changer, setChanger] = useState(false)

  async function traiter(cles, quoi) {
    setEnCours(quoi)
    setErreur('')
    try {
      const { notes } = await autoImportApi.choisir(cles)
      onTraite(notes.length)
    } catch (err) {
      setErreur(err.message)
    } finally {
      setEnCours(null)
    }
  }

  if (!etat) return <p className="muted">Lecture…</p>
  const fichiers = etat.files
  return (
    <div className="nf-a-traiter">
      <p className="muted">
        {etat.place ? `Dossier d’entrée, toutes saisons : ${etat.place}` : 'Aucun dossier d’entrée choisi.'}{' '}
        <button type="button" className="btn btn--link" onClick={() => setChanger(true)}>
          {etat.place ? 'Changer' : 'Choisir le dossier'}
        </button>
      </p>
      {etat.errors?.map((e) => (
        <p key={e} className="login-screen__erreur">
          {e}
        </p>
      ))}
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
      {fichiers.length > 0 && (
        <button type="button" className="btn btn--primary nf-a-traiter__tous" disabled={enCours !== null} onClick={() => traiter(fichiers.map((f) => f.key), 'tous')}>
          {enCours === 'tous' ? 'Lecture…' : `Traiter ${fichiers.length > 1 ? `les ${fichiers.length} pièces` : 'la pièce'}`}
        </button>
      )}
      {fichiers.length === 0 && <p className="muted">Rien à traiter.</p>}
      <div className="nf-liste">
        {fichiers.map((f) => (
          <div key={f.key} className="nf-ligne">
            <span className="nf-ligne__corps">
              <span className="nf-ligne__titre">{f.name}</span>
              <span className="muted">
                {etat.place && f.place !== etat.place ? `${f.place} · ` : ''}
                {f.modified ? `${api.dateCourte(f.modified.slice(0, 10))} · ` : ''}pas encore lu
              </span>
            </span>
            <Trombone charger={() => autoImportApi.urlFichier(f.key)} />
            <button type="button" className="btn btn--link" disabled={enCours !== null} onClick={() => traiter([f.key], f.key)}>
              {enCours === f.key ? 'Lecture…' : 'Traiter'}
            </button>
          </div>
        ))}
      </div>
      {changer && <DossierEntree etat={etat} onFermer={() => setChanger(false)} onEtat={onEtat} />}
    </div>
  )
}

// ⋮ › Dossier « À traiter » : Docs ou un drive du club, puis le dossier.
export function DossierEntree({ etat, onFermer, onEtat }) {
  const [lieu, setLieu] = useState(etat.drive_id ? String(etat.drive_id) : etat.drives.length ? String(etat.drives[0].id) : '')
  const [erreur, setErreur] = useState('')
  useEffect(() => setErreur(''), [lieu])

  async function choisir({ id, path }) {
    try {
      onEtat(await autoImportApi.dossierEntree(lieu ? { drive_id: Number(lieu), path } : { folder_id: id, path }))
      onFermer()
    } catch (err) {
      setErreur(err.message)
    }
  }

  return (
    <Modal title="Dossier « À traiter »" onClose={onFermer}>
      <p className="muted">Un seul pour toutes les saisons : on y dépose les pièces, l’appli les range dans leur saison d’après leur date.</p>
      <label className="mail__champ">
        <span>Où</span>
        <select value={lieu} onChange={(e) => setLieu(e.target.value)}>
          {etat.drives.map((d) => (
            <option key={d.id} value={String(d.id)}>
              Drive « {d.name} »
            </option>
          ))}
          <option value="">Docs</option>
        </select>
      </label>
      <ChoixDossier key={lieu} ecoleId={etat.org_id} kind={lieu ? 'drive' : 'docs'} driveId={lieu ? Number(lieu) : null} valeur="" onChoix={choisir} />
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </Modal>
  )
}
