import { useEffect, useState } from 'react'
import * as api from '../../api/notesFrais.js'
import Modal from '../../components/Modal.jsx'
import * as autoImportApi from '../auto-import/api.js'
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
      if (notes.length) onTraite(notes.length)
      // Rien de créé : un certificat Urssaf attend le bulletin du même mois (Seb, 17/12).
      else setErreur('Aucune pièce créée. Un certificat Urssaf se joint au bulletin du même mois : traitez d’abord le bulletin.')
    } catch (err) {
      setErreur(err.message)
    } finally {
      setEnCours(null)
    }
  }

  if (!etat) return <p className="muted">Lecture…</p>
  // Doublon certain (même contenu, même renommé ; Seb 17/12) : grisé, jamais lu.
  const fichiers = etat.files.filter((f) => !f.already && !f.copy_of)
  const doublons = etat.files.filter((f) => f.already || f.copy_of)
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
      {fichiers.length === 0 && doublons.length === 0 && <p className="muted">Rien à traiter.</p>}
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
        {doublons.map((f) => (
          <div key={f.key} className="nf-ligne nf-ligne--grisee">
            <span className="nf-ligne__corps">
              <span className="nf-ligne__titre">{f.name}</span>
              <span className="muted">
                {f.already
                  ? `Déjà traité : « ${f.already.title} » du ${api.dateCourte(f.already.date)}. Supprimez ce fichier du dossier.`
                  : `Même fichier que « ${f.copy_of} » : supprimez l’un des deux.`}
              </span>
            </span>
            <Trombone charger={() => autoImportApi.urlFichier(f.key)} />
          </div>
        ))}
      </div>
      {changer && <DossierEntree etat={etat} onFermer={() => setChanger(false)} onEtat={onEtat} />}
    </div>
  )
}

// Dossier « À traiter » : Docs ou un drive du club, puis le dossier. Même parcours
// que « Choisir sur un drive » ; « Choisir ce dossier » reste visible en bas de la
// fenêtre (bug Seb 17/12 : le bouton du sélecteur précédent sortait de l'écran).
export function DossierEntree({ etat, onFermer, onEtat }) {
  const [drive, setDrive] = useState(etat.drive_id ? String(etat.drive_id) : etat.drives.length ? String(etat.drives[0].id) : '')
  const [chemin, setChemin] = useState([]) // [{ ref, name }]
  const [dossiers, setDossiers] = useState(null)
  const [enCours, setEnCours] = useState(false)
  const [erreur, setErreur] = useState('')
  const courant = chemin.at(-1)

  useEffect(() => {
    let actif = true
    autoImportApi
      .parcourir(drive, courant?.ref ?? '')
      .then((c) => actif && (setDossiers(c.folders), setErreur('')))
      .catch((err) => actif && (setDossiers([]), setErreur(err.message)))
    return () => {
      actif = false
    }
  }, [drive, courant])

  async function choisir() {
    setEnCours(true)
    try {
      // Docs : l'identifiant du dossier ; drive : son chemin, tel que le drive le donne.
      onEtat(await autoImportApi.dossierEntree(drive ? { drive_id: Number(drive), path: courant.ref } : { folder_id: Number(courant.ref), path: chemin.map((c) => c.name).join('/') }))
      onFermer()
    } catch (err) {
      setErreur(err.message)
      setEnCours(false)
    }
  }

  return (
    <Modal
      title="Dossier « À traiter »"
      onClose={onFermer}
      footer={
        <button type="button" className="btn btn--primary" disabled={!courant || enCours} onClick={choisir}>
          {courant ? `Choisir « ${courant.name} »` : 'Ouvrez un dossier'}
        </button>
      }
    >
      <p className="muted">Un seul pour toutes les saisons : on y dépose les pièces, l’appli les range dans leur saison d’après leur date.</p>
      <label className="nf-drive__choix">
        Où
        <select
          className="field-input"
          value={drive}
          onChange={(e) => {
            setDrive(e.target.value)
            setChemin([])
            setDossiers(null)
          }}
        >
          {etat.drives.map((d) => (
            <option key={d.id} value={String(d.id)}>
              {d.name}
            </option>
          ))}
          <option value="">Docs</option>
        </select>
      </label>
      <p className="nf-drive__chemin">
        <button type="button" className="btn btn--link" onClick={() => (setChemin([]), setDossiers(null))}>
          {drive ? etat.drives.find((d) => String(d.id) === drive)?.name : 'Docs'}
        </button>
        {chemin.map((c, i) => (
          <span key={c.ref}>
            {' › '}
            <button type="button" className="btn btn--link" onClick={() => (setChemin(chemin.slice(0, i + 1)), setDossiers(null))}>
              {c.name}
            </button>
          </span>
        ))}
      </p>
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
      {!dossiers && !erreur && <p className="muted">Lecture…</p>}
      {dossiers && (
        <div className="nf-liste">
          {dossiers.map((f) => (
            <button key={f.ref} type="button" className="nf-ligne" onClick={() => (setChemin([...chemin, f]), setDossiers(null))}>
              <span className="nf-ligne__corps">
                <span className="nf-ligne__titre">📁 {f.name}</span>
              </span>
            </button>
          ))}
          {!dossiers.length && <p className="muted">Pas de sous-dossier.</p>}
        </div>
      )}
    </Modal>
  )
}
