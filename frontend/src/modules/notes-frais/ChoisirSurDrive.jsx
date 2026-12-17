import { useEffect, useState } from 'react'
import Modal from '../../components/Modal.jsx'
import * as autoImportApi from '../auto-import/api.js'

// « + › Choisir sur un drive » (Seb, 16/12 ; maquette CUk9m2uTsJVpX3dXC9hsTR) :
// Docs ou un drive du club, on descend dans les dossiers, on coche des
// fichiers ; un fichier déjà devenu une pièce est grisé. Chaque fichier
// coché devient une pièce À valider ; il quitte son dossier à la validation.
export default function ChoisirSurDrive({ drives, onFermer, onRevue }) {
  const [drive, setDrive] = useState('') // '' : Docs
  const [chemin, setChemin] = useState([]) // [{ ref, name }]
  const [contenu, setContenu] = useState(null)
  const [coches, setCoches] = useState([])
  const [enCours, setEnCours] = useState(false)
  const [erreur, setErreur] = useState('')

  const dossier = chemin.at(-1)?.ref ?? ''
  useEffect(() => {
    let actif = true
    autoImportApi
      .parcourir(drive, dossier)
      .then((c) => actif && (setContenu(c), setErreur('')))
      .catch((err) => actif && (setContenu({ folders: [], files: [] }), setErreur(err.message)))
    return () => {
      actif = false
    }
  }, [drive, dossier])

  function changerDrive(valeur) {
    setDrive(valeur)
    setChemin([])
    setCoches([])
    setContenu(null)
  }

  function ouvrir(index) {
    setChemin((c) => (index < 0 ? [] : c.slice(0, index + 1)))
    setContenu(null)
  }

  async function creer() {
    setEnCours(true)
    try {
      const { notes } = await autoImportApi.choisir(coches)
      if (notes.length) onRevue(notes)
      else onFermer()
    } catch (err) {
      setErreur(err.message)
      setEnCours(false)
    }
  }

  return (
    <Modal
      title="Choisir sur un drive"
      onClose={onFermer}
      footer={
        <button type="button" className="btn btn--primary" disabled={!coches.length || enCours} onClick={creer}>
          {enCours ? 'Lecture en cours…' : coches.length ? `Créer ${coches.length} pièce${coches.length > 1 ? 's' : ''}` : 'Cochez des fichiers'}
        </button>
      }
    >
      <label className="nf-drive__choix">
        Où
        <select className="field-input" value={drive} onChange={(e) => changerDrive(e.target.value)}>
          <option value="">Docs</option>
          {drives.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </select>
      </label>
      <p className="nf-drive__chemin">
        <button type="button" className="btn btn--link" onClick={() => ouvrir(-1)}>
          {drive ? drives.find((d) => String(d.id) === drive)?.name : 'Docs'}
        </button>
        {chemin.map((c, i) => (
          <span key={c.ref}>
            {' › '}
            <button type="button" className="btn btn--link" onClick={() => ouvrir(i)}>
              {c.name}
            </button>
          </span>
        ))}
      </p>
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
      {!contenu && <p className="muted">Chargement…</p>}
      {contenu && (
        <div className="nf-liste">
          {contenu.folders.map((f) => (
            <button key={f.ref} type="button" className="nf-ligne" onClick={() => (setChemin((c) => [...c, f]), setContenu(null))}>
              <span className="nf-ligne__corps">
                <span className="nf-ligne__titre">📁 {f.name}</span>
              </span>
            </button>
          ))}
          {contenu.files.map((f) => (
            <label key={f.key} className={f.done ? 'nf-ligne nf-drive__fait' : 'nf-ligne'}>
              <input
                type="checkbox"
                disabled={f.done}
                checked={f.done || coches.includes(f.key)}
                onChange={(e) => setCoches((c) => (e.target.checked ? [...c, f.key] : c.filter((k) => k !== f.key)))}
              />
              <span className="nf-ligne__corps">
                <span className="nf-ligne__titre">{f.name}</span>
                {f.done && <span className="muted">Déjà une pièce</span>}
              </span>
            </label>
          ))}
          {!contenu.folders.length && !contenu.files.length && <p className="muted">Aucun PDF ni photo ici.</p>}
        </div>
      )}
    </Modal>
  )
}
