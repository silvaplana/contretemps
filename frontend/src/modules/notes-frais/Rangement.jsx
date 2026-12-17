import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import * as api from '../../api/notesFrais.js'
import Icon from '../../components/Icon.jsx'
import { ChoixDossier } from '../auto-import/ImportAuto.jsx'
import * as drivesApi from '../drives/api.js'

// Financier › Pièces › ⋯ › Rangement des pièces (financier.md §8.15 ; maquette
// https://claude.ai/artifact/XxjDuMquRHtSRBw2XPy666) : par saison, où ranger
// les pièces et comment. Étape 1 : le rangement proposé, créé sur un drive du
// club ; « Garder mon rangement » ouvre l'emplacement par nature (§8.13).

const DOSSIERS = [
  ['RELEVES BANCAIRES', 'Un sous-dossier par compte.'],
  ['ACHATS', 'Factures d’achat et tickets.'],
  ['ACHATS › FFST', 'Factures de licences de la fédération.'],
  ['PAIE', 'Bulletins de salaire, URSSAF, mutuelle santé.'],
  ['VENTES', 'Versements HelloAsso et autres ventes.'],
  ['HONORAIRES', 'Un sous-dossier par prof. Décoché : les honoraires vont dans ACHATS.'],
  ['NOTES DE FRAIS', 'Un sous-dossier par personne.'],
  ['BILAN', 'Documents de fin de saison.'],
]
const COMMENT = [
  ['propose', 'Utiliser le rangement proposé ci-dessous', 'Un dossier par saison, puis un dossier par nature. L’appli le crée.'],
  ['garder', 'Garder mon rangement', 'Vos dossiers, choisis nature par nature.'],
  ['decrire', 'Décrire mon rangement', 'Vous l’écrivez en français, l’appli propose. Bientôt.'],
]

export default function Rangement({ onClose, onGarder }) {
  const [etat, setEtat] = useState(null) // { org_id, seasons, season_id }
  const [drives, setDrives] = useState([])
  const [lieu, setLieu] = useState('docs') // 'docs' | id du drive
  const [base, setBase] = useState('')
  const [comment, setComment] = useState('propose')
  const [parMois, setParMois] = useState(false)
  const [honoraires, setHonoraires] = useState(false)
  const [erreur, setErreur] = useState(null)
  const [manque, setManque] = useState(null) // dossier de départ introuvable : l'appli propose de le créer (Seb, 17/12)
  const [fait, setFait] = useState(null)
  const [envoi, setEnvoi] = useState(false)
  const [enCours, setEnCours] = useState(null) // la saison en cours

  useEffect(() => {
    api
      .emplacements()
      .then((e) => {
        setEtat(e)
        setEnCours(e.season_id)
        drivesApi.etat(e.org_id).then(
          (d) => {
            const actifs = d.drives.filter((x) => !x.cut)
            setDrives(actifs)
            if (actifs.length) setLieu(actifs[0].id)
          },
          () => setDrives([]),
        )
      })
      .catch((e) => setErreur(e.message))
  }, [])

  if (!etat) {
    return createPortal(
      <div className="creer-saison" role="dialog" aria-label="Rangement des pièces">
        <div className="creer-saison__corps nf-emp">{erreur ? <p className="login-screen__erreur">{erreur}</p> : <p className="mail__discret">Chargement…</p>}</div>
      </div>,
      document.body,
    )
  }

  const saison = etat.seasons.find((x) => x.id === etat.season_id)
  const courante = etat.season_id === enCours
  const drive = drives.find((d) => d.id === lieu)
  const depart = base.split('/').map((p) => p.trim()).filter(Boolean)
  const adresse = drive
    ? [`Drive « ${drive.name} »`, ...depart, saison?.name, 'FINANCIER'].join(' › ')
    : `Docs › ${saison?.name} › Financier`
  const aTraiter = drive && [`Drive « ${drive.name} »`, ...depart, 'A TRAITER'].join(' › ')

  async function creer(creerDepart = false) {
    setEnvoi(true)
    setErreur(null)
    setManque(null)
    try {
      await api.creerRangement({ drive_id: drive.id, base: depart.join('/'), season_id: etat.season_id, by_month: parMois, create_base: creerDepart, with_fees: honoraires })
      setFait(`Dossiers créés dans ${aTraiter} et dans ${adresse}. Chaque pièce validée va maintenant dans le dossier de sa nature.`)
    } catch (e) {
      if (e.status === 404) setManque(e.message)
      else setErreur(e.message)
    } finally {
      setEnvoi(false)
    }
  }

  return createPortal(
    <div className="creer-saison" role="dialog" aria-label="Rangement des pièces">
      <div className="thread-screen__header nf-emp__entete">
        <h2 className="creer-saison__titre">Rangement des pièces</h2>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Fermer">
          <Icon name="x" size={22} />
        </button>
      </div>
      <div className="creer-saison__corps nf-emp">
        <p className="mail__discret">
          À régler une fois. L’appli ne regarde jamais le nom d’un dossier, seulement sa nature : chaque association garde ses noms et son organisation.
        </p>
        <label className="mail__champ">
          <span>Saison</span>
          <select
            value={etat.season_id ?? ''}
            onChange={(e) => {
              setFait(null)
              setEtat((x) => ({ ...x, season_id: Number(e.target.value) }))
            }}
          >
            {etat.seasons.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        <p className="mail__discret">
          {courante
            ? 'Ce réglage vaut pour cette saison et les suivantes, tant qu’on ne le change pas. Aucun fichier n’est déplacé.'
            : 'Saison passée : les dossiers sont créés vides, vous les remplissez ensuite. Aucun fichier n’est déplacé.'}
        </p>

        <h3 className="nf-rang__titre">1. Où sont rangées les pièces ?</h3>
        <div className="nf-rang__choix">
          {drives.map((d) => (
            <button key={d.id} type="button" aria-pressed={lieu === d.id} onClick={() => setLieu(d.id)}>
              <strong>{d.name}</strong>
              <span className="mail__discret">Drive du club, connecté</span>
            </button>
          ))}
          <button type="button" aria-pressed={lieu === 'docs'} onClick={() => setLieu('docs')}>
            <strong>Dans l’appli</strong>
            <span className="mail__discret">Docs, sans drive extérieur</span>
          </button>
        </div>
        {drives.length === 0 && <p className="mail__discret">Pour ranger sur kDrive ou Google Drive, connectez-le dans Admin › École › Connexions › Drives du club.</p>}
        {drive && (
          <label className="mail__champ">
            <span>Dossier de départ dans ce drive (modifiable). L’appli y ajoute la saison, puis FINANCIER.</span>
            <input type="text" className="nf-emp__nouveau" value={base} placeholder="Ex. ASC La Ciotat" onChange={(e) => { setBase(e.target.value); setManque(null) }} />
          </label>
        )}
        {drive && (
          <ChoixDossier ecoleId={etat.org_id} kind="drive" driveId={drive.id} valeur={base} onChoix={({ path }) => { setBase(path); setManque(null) }} />
        )}

        <h3 className="nf-rang__titre">2. Comment ?</h3>
        <div className="nf-rang__choix">
          {COMMENT.map(([id, titre, detail]) => (
            <button key={id} type="button" aria-pressed={comment === id} disabled={id === 'decrire'} onClick={() => setComment(id)}>
              <strong>{titre}</strong>
              <span className="mail__discret">{detail}</span>
            </button>
          ))}
        </div>

        {comment === 'propose' && drive && (
          <>
            <p className="nf-rang__ici">
              Au-dessus des saisons, un seul dossier pour toutes :<br />
              <strong>{aTraiter}</strong>
            </p>
            <p className="mail__discret">Ce qu’on dépose sans savoir où le mettre. L’appli le lit une fois choisi dans Pièces › À traiter › Choisir le dossier.</p>
            <p className="nf-rang__ici">
              Et pour la saison, ces dossiers seront créés ici :<br />
              <strong>{adresse}</strong>
            </p>
            <div className="nf-rang__liste">
              {DOSSIERS.map(([nom, quoi]) => (
                <div key={nom}>
                  <strong>{nom}</strong>
                  <span className="mail__discret">{quoi}</span>
                  {nom === 'HONORAIRES' && (
                    <label className="nf-emp__case">
                      <input type="checkbox" checked={honoraires} onChange={(e) => setHonoraires(e.target.checked)} />
                      <span>Créer ce dossier</span>
                    </label>
                  )}
                  {nom === 'ACHATS' && (
                    <label className="nf-emp__case">
                      <input type="checkbox" checked={parMois} onChange={(e) => setParMois(e.target.checked)} />
                      <span>Un sous-dossier par mois</span>
                    </label>
                  )}
                </div>
              ))}
            </div>
          </>
        )}
        {comment === 'propose' && !drive && (
          <p className="mail__discret">Dans l’appli, les dossiers du Financier existent déjà pour chaque saison ({adresse}) : il n’y a rien à créer.</p>
        )}
        {comment === 'garder' && <p className="mail__discret">Vous choisissez, pour chaque nature de pièce, le dossier où elle va, dans l’appli ou sur un drive.</p>}

        {erreur && <p className="login-screen__erreur">{erreur}</p>}
        {/* Dossier de départ introuvable : un seul bouton, qui le crée aussi (Seb, 17/12). */}
        {manque && <p className="mail__discret">{manque}</p>}
        {fait && <p role="status"><strong>{fait}</strong></p>}
        {comment === 'propose' && drive && (
          <button type="button" className="btn btn--primary" disabled={envoi} onClick={() => creer(Boolean(manque))}>
            {manque ? `Créer « ${depart[0]} » puis ces dossiers` : `Créer ces dossiers dans ${adresse}`}
          </button>
        )}
        {comment === 'garder' && (
          <button type="button" className="btn btn--primary" onClick={onGarder}>
            Choisir mes dossiers
          </button>
        )}
      </div>
    </div>,
    document.body,
  )
}
