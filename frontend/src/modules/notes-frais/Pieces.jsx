import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import * as api from '../../api/notesFrais.js'
import * as sessionApi from '../../api/session.js'
import { useLieu } from '../../app/lieu.js'
import Icon from '../../components/Icon.jsx'
import Modal from '../../components/Modal.jsx'
import PlanComptable from '../finances/compta/PlanComptable.jsx'
import { telechargerFichier } from '../../utils/telechargement.js'
import { BadgeEtat, ChampsRib, Compte, naturesProposees, premierFichier, ProposerCompte, PaiementVu, Pieces as Vignettes, PreuveVirement, qui, raisonProposee, ribVide, SignePiece, TransactionLiee, Trombone, useSalaries } from './commun.jsx'
import { DetailDepenses } from './MesNotesDeFrais.jsx'
import { masquerIban } from './EnvoiModal.jsx'
import Virements from './Virements.jsx'
import Saisie from './Saisie.jsx'
import Revue, { Ecritures } from './Revue.jsx'
import Rapprocher from './Rapprocher.jsx'
import ATraiter from './ATraiter.jsx'
import * as autoImportApi from '../auto-import/api.js'
import VenteModal from './Vente.jsx'
import SalaireModal from './Salaire.jsx'

// Financier › Pièces (spec/modules/financier.md §8.3 et §8.3 bis) : notes de
// frais, honoraires et achats sont une seule structure « dépense », avec une
// nature ; chaque puce en est un filtre. Ventes = les pièces de recette
// (nature « vente », financier.md §8.12). Les lignes de banque, elles, se
// traitent dans Comptes (Seb, 31/10 : une pièce n'est pas une ligne).
// Un seul bouton principal, « + ».
const PUCES = [
  // Le circuit des pièces (Seb, 17/12) : À traiter (fichiers pas encore lus), puis À valider (toutes natures).
  { value: 'a_traiter', label: 'À traiter' },
  { value: 'a_valider', label: 'À valider' },
  { value: 'virements', label: 'Virements' },
  { value: 'rapprocher', label: 'Rapprocher' }, // banque ↔ factures, par lots (§7 septies, Seb 9/11)
  { value: 'frais', label: 'Notes de frais' },
  { value: 'honoraires', label: 'Honoraires' },
  { value: 'achat', label: 'Achats' },
  { value: 'vente', label: 'Ventes' },
  { value: 'salaire', label: 'Paie' }, // seulement si l'association a des salariés (financier.md §8.11)
  { value: 'a_trancher', label: 'À trancher' }, // « plus tard » et refusées (Seb, 6/11)
]

// Leur badge ne compte plus les pièces À valider : la puce À valider les compte (Seb, 17/12).
export const NATURES_DE_PUCE = ['frais', 'honoraires', 'achat', 'vente', 'salaire']

const SUR_ORDINATEUR = typeof window !== 'undefined' && window.matchMedia?.('(pointer: fine)').matches

export default function Pieces({ aFaire, onCompteurs, onChange, onPour }) {
  const [puce, setPuce] = useState(() => {
    const derniere = sessionApi.lireEcran('financier-pieces')
    return PUCES.some((p) => p.value === derniere) ? derniere : 'virements'
  })
  useEffect(() => {
    sessionApi.sauvegarderEcran('financier-pieces', puce)
  }, [puce])
  // « + » = Saisir une dépense (Saisie.jsx) ; « Saisir à la main » demande
  // d'abord la nature, puis ouvre la saisie de cette puce (`plus`).
  const [saisie, setSaisie] = useState(false)
  const [deposes, setDeposes] = useState(null)
  const [natureAChoisir, setNatureAChoisir] = useState(false)
  const [plus, setPlus] = useState(false)
  const [revue, setRevue] = useState(null) // { notes, batchId } : la revue de l'import, en tableau
  const [fiche, setFiche] = useState(null) // { note, apres } : « Autre… » dans la revue
  const [version, setVersion] = useState(0) // relire la puce après une saisie
  const [relu, setRelu] = useState(0) // relire À traiter : une pièce annulée y renvoie son fichier (Seb, 17/12)
  const [survol, setSurvol] = useState(false)
  const parcourir = useRef(null)

  const glisser = SUR_ORDINATEUR
  const salaries = useSalaries()
  // À traiter : seulement si l'importation automatique de pièces est allumée.
  const [aTraiter, setATraiter] = useState(undefined) // undefined : lecture ; null : éteinte
  // Relu à l'ouverture de Pièces et à chaque ouverture de la puce : un fichier tout juste déposé y apparaît.
  const surATraiter = puce === 'a_traiter'
  useEffect(() => {
    autoImportApi.aTraiter().then(setATraiter, (err) => setATraiter(err.status === 404 || err.status === 403 ? null : { place: null, files: [], errors: [err.message], drives: [] }))
  }, [version, relu, surATraiter])
  useEffect(() => {
    if (aTraiter === null && puce === 'a_traiter') setPuce('a_valider')
  }, [aTraiter, puce])
  const puces = PUCES.filter((p) => (p.value !== 'salaire' || salaries) && (p.value !== 'a_traiter' || aTraiter !== null))
  const compte = (p) => (p.value === 'a_traiter' ? aTraiter?.files.filter((f) => !f.already && !f.copy_of).length : NATURES_DE_PUCE.includes(p.value) ? 0 : aFaire[p.value])
  useLieu(['Pièces', PUCES.find((p) => p.value === puce)?.label, revue && 'Revue de l’import'])

  // Après chaque geste : les pastilles et la liste d'À traiter se relisent d'elles-mêmes, sans F5 (Seb, 17/12).
  function changer() {
    onChange()
    setRelu((r) => r + 1)
  }

  function finDeRevue() {
    setRevue(null)
    setVersion((v) => v + 1)
    onChange()
  }

  return (
    <section
      aria-label="Pièces"
      className={survol ? 'nf-pieces nf-depot nf-depot--survol' : 'nf-pieces nf-depot'}
      onDragOver={
        glisser
          ? (e) => {
              e.preventDefault()
              setSurvol(true)
            }
          : undefined
      }
      onDragLeave={glisser ? () => setSurvol(false) : undefined}
      onDrop={
        glisser
          ? (e) => {
              e.preventDefault()
              setSurvol(false)
              setDeposes([...e.dataTransfer.files])
            }
          : undefined
      }
    >
      {revue ? (
        <Revue
          notes={revue.notes}
          batchId={revue.batchId}
          onOuvrir={(note, apres) => setFiche({ note, apres })}
          onFermer={finDeRevue}
          onChange={changer}
        />
      ) : (
      <>
      <div className="filter-chips" role="group" aria-label="Pièces">
        {puces.map((p) => (
          <button
            key={p.value}
            type="button"
            className={p.value === puce ? 'filter-chip filter-chip-active' : 'filter-chip'}
            aria-pressed={p.value === puce}
            onClick={() => setPuce(p.value)}
          >
            {p.label}
            <Compte n={compte(p)} banque={p.value === 'virements' || p.value === 'rapprocher'} />
          </button>
        ))}
      </div>
      {glisser && puce !== 'virements' && puce !== 'rapprocher' && (
        // Zone de dépôt visible sur ordinateur (Seb, 16/12 ; maquette CUk9m2uTsJVpX3dXC9hsTR) :
        // tout l'écran reçoit les fichiers, le cadre le montre et jaunit au survol.
        <div className={survol ? 'nf-zone nf-zone--survol' : 'nf-zone'}>
          <strong>Déposez vos pièces ici</strong>
          <span>PDF ou photos, plusieurs à la fois : chacune est lue et devient une pièce À valider.</span>
          <button type="button" className="btn btn--link" onClick={() => parcourir.current?.click()}>
            ou choisir des fichiers
          </button>
          <input
            ref={parcourir}
            type="file"
            multiple
            accept="application/pdf,image/*"
            hidden
            onChange={(e) => {
              if (e.target.files.length) setDeposes([...e.target.files])
              e.target.value = ''
            }}
          />
        </div>
      )}
      {puce === 'a_traiter' ? (
        aTraiter !== null && (
          <ATraiter
            etat={aTraiter}
            onEtat={setATraiter}
            onTraite={() => {
              setPuce('a_valider')
              setVersion((v) => v + 1)
              onChange()
            }}
          />
        )
      ) : puce === 'a_valider' ? (
        <AValider key={version} onOuvrir={(note, apres) => setFiche({ note, apres })} onChange={changer} />
      ) : puce === 'virements' ? (
        <Virements key={version} onChange={changer} />
      ) : puce === 'rapprocher' ? (
        <Rapprocher key={version} onChange={changer} onOuvrir={(note) => setFiche({ note, apres: () => setVersion((v) => v + 1) })} />
      ) : (
        <ListeNature
          key={`${puce}-${version}`}
          nature={puce}
          onCompteurs={onCompteurs}
          plus={plus}
          onPlusFerme={() => setPlus(false)}
          onPour={onPour}
          onChange={changer}
        />
      )}
      </>
      )}
      <div className="nf-barre">
        <span className="nf-barre__vide" />
        <button type="button" className="nf-barre__plus" aria-label="Saisir une dépense" onClick={() => setSaisie(true)}>
          <Icon name="plus" size={26} />
        </button>
      </div>
      <Saisie
        ouverte={saisie}
        deposes={deposes}
        onFermer={() => setSaisie(false)}
        onALaMain={() => {
          setSaisie(false)
          setNatureAChoisir(true)
        }}
        onRevue={(notes, batchId) => {
          setSaisie(false)
          setRevue({ notes, batchId })
        }}
        onChange={onChange}
      />
      {fiche && (
        <NoteModal
          key={fiche.note.id}
          note={fiche.note}
          nature={fiche.note.nature}
          onClose={() => {
            setFiche(null)
            fiche.apres()
          }}
          onFait={() => {
            setFiche(null)
            fiche.apres()
          }}
        />
      )}
      {natureAChoisir && (
        <Modal title="Quelle pièce ?" onClose={() => setNatureAChoisir(false)}>
          <div className="nf-choix">
            {naturesProposees(salaries).map(([value, label]) => (
              <button
                key={value}
                type="button"
                className="btn btn--secondary"
                onClick={() => {
                  setNatureAChoisir(false)
                  setPuce(value)
                  setPlus(true)
                }}
              >
                {label}
              </button>
            ))}
          </div>
        </Modal>
      )}
    </section>
  )
}

// Puce À valider (Seb, 17/12) : toutes les pièces À valider, quelle que soit leur
// nature ou leur saison, dans la revue (compte, transaction, nom et dossier proposés).
function AValider({ onOuvrir, onChange }) {
  const [notes, setNotes] = useState(null)
  const [erreur, setErreur] = useState('')
  useEffect(() => {
    // Sans les pièces mises « plus tard » : elles sont dans À trancher.
    api.tresorerie('a_valider').then((d) => setNotes(d.notes.filter((n) => !n.plus_tard)), (err) => setErreur(err.message))
  }, [])
  if (erreur) return <p className="login-screen__erreur">{erreur}</p>
  if (!notes) return <p className="muted">Lecture…</p>
  if (!notes.length) return <p className="muted">Rien à valider.</p>
  return <Revue notes={notes} titre={null} onOuvrir={onOuvrir} onChange={onChange} />
}

// Une puce Notes de frais, Honoraires ou Achats : à valider en tête, puis le
// reste. Les photos et fichiers passent par « + » (Saisie.jsx) ; ici,
// `plus` = saisir à la main dans cette nature.
function ListeNature({ nature, onCompteurs, plus, onPlusFerme, onPour, onChange }) {
  const [notes, setNotes] = useState(null)
  const [ouverte, setOuverte] = useState(null) // note | 'nouvelle'
  const [periode, setPeriode] = useState({ debut: '', fin: '' })
  const [erreur, setErreur] = useState('')
  // « Transactions liées » (Seb, 17/12) : la transaction sous chaque pièce, au choix, retenu sur l'appareil.
  const [liees, setLiees] = useState(() => {
    try {
      return localStorage.getItem('nf-transactions-liees') !== '0'
    } catch {
      return true
    }
  })
  function montrerLiees(oui) {
    setLiees(oui)
    try {
      localStorage.setItem('nf-transactions-liees', oui ? '1' : '0')
    } catch {
      // sans stockage, le choix vaut pour cette visite
    }
  }

  const charger = useCallback(() => {
    api
      .tresorerie(nature)
      .then((d) => {
        setNotes(d.notes)
        onCompteurs(d.compteurs)
        setErreur('')
      })
      .catch((err) => setErreur(err.message))
  }, [nature, onCompteurs])
  useEffect(charger, [charger])

  // « Saisir à la main » dans cette nature : la fiche vide.
  const aTrancher = nature === 'a_trancher'
  const modale = ouverte ?? (plus && nature !== 'frais' && !aTrancher ? 'nouvelle' : null)

  let visibles = notes ?? []
  if (periode.debut || periode.fin) {
    visibles = visibles.filter((n) => {
      const jour = n.depenses[0]?.date ?? n.envoyee_le.slice(0, 10)
      return (!periode.debut || jour >= periode.debut) && (!periode.fin || jour <= periode.fin)
    })
  }

  return (
    <div className="nf-depot">
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
      {!notes && !erreur && <p className="muted">Chargement…</p>}
      {aTrancher && <p className="muted">Les pièces mises « plus tard » et les pièces refusées, avec la question de l’appli ; leurs fichiers attendent dans A TRAITER. Une pièce d’essai : ouvrez-la, puis « Annuler cette pièce ».</p>}
      {notes && visibles.length === 0 && <p className="muted">Rien pour l’instant.</p>}

      {visibles.length > 0 && (
        <label className="nf-case-discrete">
          <input type="checkbox" checked={liees} onChange={(e) => montrerLiees(e.target.checked)} /> Transactions liées
        </label>
      )}
      <div className="nf-liste">
        {visibles.map((n) => (
          <div key={n.id} className="nf-piece">
            <div className="nf-piece__ligne">
              <button type="button" className="nf-ligne" onClick={() => setOuverte(n)}>
                <SignePiece />
                <span className="nf-ligne__corps">
                  <span className="nf-ligne__titre">{qui(n)}</span>
                  <span className="muted">
                    {['achat', 'vente', 'salaire'].includes(n.nature) ? '' : `${n.titre} · `}
                    {api.dateCourte(n.depenses[0]?.date ?? n.envoyee_le)}
                    {n.depenses.length > 1 && n.nature !== 'salaire' ? ` · ${n.depenses.length} ${n.nature === 'vente' ? 'lignes' : 'dépenses'}` : ''}
                    {n.depenses[0]?.date_approximative ? ' · date à vérifier' : ''}
                    {n.doublon_de ? ` · même fichier que la pièce n° ${n.doublon_de}` : n.meme_facture ? ' · sans doute un doublon' : ''}
                    {n.paiement_propose ? ' · vu sur le compte' : n.paiements_possibles?.length ? ' · paiement possible' : ''}
                  </span>
                </span>
                <span className="nf-ligne__droite">
                  <span className="nf-ligne__montant">{n.total_centimes ? api.euros(n.total_centimes) : 'Montant ?'}</span>
                  <BadgeEtat note={n} proposition />
                </span>
              </button>
              <Trombone pieceId={premierFichier(n)} />
            </div>
            {liees && <TransactionLiee operation={n.operation ?? n.paiement_propose} proposee={!n.operation} />}
          </div>
        ))}
      </div>

      {!aTrancher && <div className="nf-periode">
        <label>
          Du
          <input
            type="date"
            className="field-input"
            value={periode.debut}
            onChange={(e) => setPeriode({ ...periode, debut: e.target.value })}
          />
        </label>
        <label>
          au
          <input
            type="date"
            className="field-input"
            value={periode.fin}
            onChange={(e) => setPeriode({ ...periode, fin: e.target.value })}
          />
        </label>
        <button
          type="button"
          className="btn btn--secondary"
          onClick={() =>
            telechargerFichier(api.urlExport(periode.debut, periode.fin, nature), `${nature}.xlsx`).catch((err) =>
              setErreur(err.message),
            )
          }
        >
          <Icon name="download" size={18} /> Excel
        </button>
        <button
          type="button"
          className="btn btn--secondary"
          onClick={() =>
            telechargerFichier(api.urlRapprochement(periode.debut, periode.fin), 'Rapprochement des pièces.pdf').catch((err) =>
              setErreur(err.message),
            )
          }
        >
          <Icon name="fileCheck" size={18} /> Rapprochement
        </button>
      </div>}

      {plus && nature === 'frais' && (
        <ChoixPersonneModal
          onClose={onPlusFerme}
          onChoisie={(personne) => {
            onPlusFerme()
            onPour(personne, 'depense')
          }}
        />
      )}

      {modale && (
        <NoteModal
          note={modale === 'nouvelle' ? null : modale}
          nature={nature}
          onClose={() => {
            setOuverte(null)
            onPlusFerme()
          }}
          onFait={() => {
            setOuverte(null)
            onPlusFerme()
            charger()
            onChange()
          }}
        />
      )}
    </div>
  )
}

// Détail d'une pièce. Note de frais envoyée par la personne : Valider /
// Refuser (elle corrige elle-même). Pièce établie depuis « + » (photo lue,
// nature proposée) : nature, personne et montant à vérifier ou corriger, puis
// Valider ; `note` null = saisie à la main ; `revue` = rang dans le lot.
// « Revenir en arrière » (Seb, 31/10) : une étape, trésorier seul ; jamais
// une pièce payée rattachée à la banque (Détacher d'abord).
const ETAPE_AVANT = { viree: 'À payer', preparee: 'À payer', validee: 'À valider' }

// Une vente a sa propre fiche (financier.md §8.12) ; toute pièce ouverte passe par ici.
export function NoteModal(props) {
  // La pièce ouverte, pour l'assistant (« cette pièce »).
  const n = props.note
  useLieu([], n && { nature: 'pièce', id: n.id, nom: [n.numero_piece && `n° ${n.numero_piece}`, qui(n)].filter(Boolean).join(' · ') })
  if ((props.note?.nature ?? props.nature) === 'vente') return <VenteModal note={props.note} onClose={props.onClose} onFait={props.onFait} />
  if ((props.note?.nature ?? props.nature) === 'salaire') return <SalaireModal note={props.note} onClose={props.onClose} onFait={props.onFait} />
  return <NoteModalDepense {...props} />
}

function NoteModalDepense({ note, nature, onClose, onFait }) {
  const salaries = useSalaries()
  const corrigeable =
    note === null || ((note.nature !== 'frais' || note.etablie) && ['envoyee', 'validee'].includes(note.statut))
  const natureModifiable = note !== null && corrigeable && note.statut === 'envoyee'
  const depense = note?.depenses[0]
  const [pour, setPour] = useState(note?.personne ?? null)
  const [choixPour, setChoixPour] = useState(false)
  const [fournisseur, setFournisseur] = useState(note?.fournisseur ?? '')
  const [jour, setJour] = useState(depense?.date ?? api.aujourdhui())
  const [montant, setMontant] = useState(api.versTexteMontant(depense?.montant_centimes || null))
  const [description, setDescription] = useState(depense?.description ?? '')
  const [numero, setNumero] = useState(note?.numero_piece ?? '') // facultatif (Seb, 10/11)
  // Saisie à la main : on peut quand même joindre une photo ou un fichier (Seb, 10/11).
  const [joint, setJoint] = useState(null)
  const camera = useRef(null)
  const galerie = useRef(null)
  const [categorieId, setCategorieId] = useState(depense?.categorie?.id ?? '')
  const [categories, setCategories] = useState([])
  const [plan, setPlan] = useState(false)
  const [refus, setRefus] = useState(null)
  const [confirmer, setConfirmer] = useState(false) // « Êtes-vous sûr ? » avant de tout défaire (Seb, 17/12)
  const [erreur, setErreur] = useState('')
  const [enCours, setEnCours] = useState(false)
  const [genre, setGenre] = useState(note?.nature ?? nature)

  // Catégories = comptes de charges du plan comptable (financier.md §8.3
  // ter) ; le crayon ouvre le plan, la liste est relue en le fermant.
  const chargerCategories = useCallback(() => {
    api
      .categories()
      .then(setCategories)
      .catch((err) => setErreur(err.message))
  }, [])

  useEffect(() => {
    if (corrigeable) chargerCategories()
  }, [corrigeable, chargerCategories])

  // Aucun compte ne convenait à la lecture : « Créer le compte » proposé (financier.md §8.2 bis), on reste sur la fiche.
  async function creerCompte() {
    setErreur('')
    setEnCours(true)
    try {
      const n = await api.creerCompte(depense.id)
      setCategories(await api.categories())
      setCategorieId(n.depenses.find((d) => d.id === depense.id)?.categorie?.id ?? '')
    } catch (err) {
      setErreur(err.message)
    } finally {
      setEnCours(false)
    }
  }

  async function agir(action) {
    setErreur('')
    setEnCours(true)
    try {
      await action()
      onFait()
    } catch (err) {
      setErreur(err.message)
      setEnCours(false)
    }
  }

  function champs() {
    const centimes = api.versCentimes(montant)
    if (!centimes) throw new Error('Indiquez le montant, par exemple 480,00.')
    if (genre !== 'achat' && !pour) throw new Error('Choisissez pour qui est cette pièce.')
    return {
      ...(note && genre !== note.nature ? { nature: genre } : {}),
      date: jour,
      montant_centimes: centimes,
      description: description.trim(),
      ...(categorieId ? { categorie_id: Number(categorieId) } : {}),
      ...(numero.trim() && numero.trim() !== note?.numero_piece ? { numero_piece: numero.trim() } : {}),
      ...(genre !== 'achat' ? { person_id: pour.person_id } : { fournisseur: fournisseur.trim() }),
    }
  }

  async function enregistrer(valider) {
    const corps = champs()
    if (note === null) {
      await api.etablir(genre, joint, { ...corps, valider: true })
      return
    }
    if (joint) await api.ajouterPage(note.id, joint)
    await api.corriger(note.id, corps)
    if (valider) await api.valider(note.id)
  }

  // Le plan comptable prend la place de la fiche le temps de le modifier
  // (la saisie en cours est gardée).
  if (plan) {
    const fermer = () => {
      setPlan(false)
      chargerCategories()
    }
    return (
      <Modal title="Plan comptable" onClose={fermer}>
        <PlanComptable onClose={fermer} />
      </Modal>
    )
  }

  const aValider = note === null || note.statut === 'envoyee'
  const footer =
    note !== null && !corrigeable && note.statut !== 'envoyee' ? null : refus !== null ? (
      <div className="nf-boutons">
        <button type="button" className="btn btn--secondary" onClick={() => setRefus(null)}>
          Annuler
        </button>
        <button
          type="button"
          className="btn btn--danger"
          disabled={enCours || !refus.trim()}
          onClick={() => agir(() => api.refuser(note.id, refus.trim()))}
        >
          Refuser
        </button>
      </div>
    ) : (
      <div className="nf-boutons">
        {note !== null && aValider && (
          <button type="button" className="btn btn--danger" disabled={enCours} onClick={() => setRefus('')}>
            Refuser…
          </button>
        )}
        {note !== null && aValider && !note.plus_tard && (
          <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => agir(() => api.plusTard(note.id))}>
            Plus tard
          </button>
        )}
        {note !== null && aValider && !note.operation && !note.paiement_propose && (
          <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => agir(() => api.dejaPayee(note.id))}>
            Déjà payée
          </button>
        )}
        <button
          type="button"
          className="btn btn--primary"
          disabled={enCours}
          onClick={() =>
            agir(() => (corrigeable ? enregistrer(aValider) : api.valider(note.id)))
          }
        >
          {aValider ? (note?.operation ? 'Valider : Payée' : 'Valider : À payer') : 'Enregistrer'}
        </button>
      </div>
    )

  return (
    <Modal
      title={
        note
          ? note.nature === 'achat'
            ? 'Achat'
            : note.titre
          : genre === 'achat'
            ? 'Nouvel achat'
            : genre === 'frais'
              ? 'Nouvelle note de frais'
              : 'Nouveaux honoraires'
      }
      onClose={onClose}
      footer={footer}
    >
      {note && (
        <div className="nf-entete-note">
          <span>
            {qui(note)}
            {note.nature !== 'achat' && note.personne?.role ? <span className="muted"> ({note.personne.role})</span> : null}
          </span>
          <BadgeEtat note={note} proposition />
        </div>
      )}
      {natureModifiable && (
        <div className="filter-chips nf-natures" role="group" aria-label="Nature de la pièce">
          {naturesProposees(salaries).map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={value === genre ? 'filter-chip filter-chip-active' : 'filter-chip'}
              aria-pressed={value === genre}
              // Vente, bulletin de salaire : leur propre fiche ; la pièce change de nature et rejoint sa puce.
              onClick={() => (value === 'vente' || value === 'salaire' ? agir(() => api.corriger(note.id, { nature: value })) : setGenre(value))}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {natureModifiable && genre === note.nature && raisonProposee(note) && (
        <p className="muted nf-raison">Proposé d’après la pièce : {raisonProposee(note)}</p>
      )}
      {note && <PaiementVu note={note} onConfirme={(op, aussi) => agir(() => api.payee(note.id, op.id, aussi))} />}
      {note && (
        <PreuveVirement
          note={note}
          onPaye={() =>
            agir(async () => {
              if (note.paiement_propose) return api.payee(note.id, note.paiement_propose.id)
              // La banque n'a pas encore la ligne : Envoyé, elle la verra.
              if (note.statut === 'envoyee') await enregistrer(true)
              await api.virementFait(note.id)
            })
          }
        />
      )}
      {note?.numero_piece && <p className="muted">Pièce n° {note.numero_piece}</p>}
      {note && depense?.lue_par_ia && corrigeable && (
        <p className="badge badge--warning nf-a-verifier">Rempli d’après le ticket, à vérifier</p>
      )}
      {note && depense?.date_approximative && (
        <p className="badge badge--warning nf-a-verifier">
          Date à vérifier : la pièce ne porte qu’un mois, son dernier jour a été retenu
        </p>
      )}
      {corrigeable ? (
        <>
          {note && <Vignettes pieces={note.depenses.flatMap((d) => d.pieces)} />}
          {genre !== 'achat' ? (
            <>
              <label htmlFor="nf-pour">Pour qui ?</label>
              <button id="nf-pour" type="button" className="btn btn--secondary nf-pour" onClick={() => setChoixPour(true)}>
                <Icon name="search" size={18} />
                {pour ? pour.nom : note?.fournisseur ? `${note.fournisseur} ?` : 'Choisir'}
              </button>
              {choixPour && (
                <ChoixPersonneModal
                  initial={!pour && note?.fournisseur ? note.fournisseur : ''}
                  onClose={() => setChoixPour(false)}
                  onChoisie={(p) => {
                    setPour(p)
                    setChoixPour(false)
                  }}
                />
              )}
            </>
          ) : (
            <>
              <label htmlFor="nf-fournisseur">Nom du fournisseur</label>
              <input id="nf-fournisseur" value={fournisseur} onChange={(e) => setFournisseur(e.target.value)} maxLength={120} />
            </>
          )}
          <label htmlFor="nf-numero">Numéro de pièce (facultatif)</label>
          <input id="nf-numero" value={numero} onChange={(e) => setNumero(e.target.value)} maxLength={20} placeholder="Donné par l’appli à la validation si vide" />
          <label htmlFor="nf-date">Date</label>
          <input id="nf-date" type="date" value={jour} max={api.aujourdhui()} onChange={(e) => setJour(e.target.value)} />
          <label htmlFor="nf-montant">Montant (€)</label>
          <input id="nf-montant" inputMode="decimal" value={montant} onChange={(e) => setMontant(e.target.value)} placeholder="0,00" />
          <div className="nf-label-crayon">
            <label htmlFor="nf-categorie">Catégorie</label>
            <button type="button" className="btn btn--secondary" aria-label="Modifier les catégories" title="Modifier les catégories" onClick={() => setPlan(true)}>
              <Icon name="edit" size={18} />
            </button>
          </div>
          <select id="nf-categorie" value={categorieId} onChange={(e) => setCategorieId(e.target.value)}>
            <option value="">—</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.code ? `${c.code} ${c.libelle}` : c.libelle}
              </option>
            ))}
          </select>
          {depense?.compte_propose && !categorieId && <ProposerCompte compte={depense.compte_propose} enCours={enCours} onCreer={creerCompte} />}
          <label htmlFor="nf-description">Description</label>
          <input id="nf-description" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={200} />
          <label>Justificatif</label>
          {joint ? (
            <p className="nf-joindre">
              <span className="nf-joindre__nom">{joint.name}</span>
              <button type="button" className="btn btn--secondary" onClick={() => setJoint(null)}>
                Retirer
              </button>
            </p>
          ) : (
            <div className="nf-joindre">
              <button type="button" className="btn btn--secondary" onClick={() => camera.current?.click()}>
                <Icon name="camera" size={18} /> Prendre une photo
              </button>
              <button type="button" className="btn btn--secondary" onClick={() => galerie.current?.click()}>
                <Icon name="image" size={18} /> Joindre un fichier
              </button>
            </div>
          )}
          <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={(e) => setJoint(e.target.files?.[0] ?? null)} />
          <input ref={galerie} type="file" accept="image/*,application/pdf" hidden onChange={(e) => setJoint(e.target.files?.[0] ?? null)} />
        </>
      ) : (
        <>
          <p className="muted">
            Envoyée le {api.dateCourte(note.envoyee_le)}
            {note.traitee_par ? ` · traitée par ${note.traitee_par}` : ''}
          </p>
          <DetailDepenses depenses={note.depenses} />
          <p className="nf-total">
            Total : <strong>{api.euros(note.total_centimes)}</strong>
          </p>
          {note.statut !== 'refusee' && !note.don && <Ecritures note={note} paiement={note.operation ?? note.paiement_propose} />}
        </>
      )}
      {note?.don ? (
        <p className="badge badge--success">Don à l’association : pas de remboursement</p>
      ) : note?.rib ? (
        <p className="nf-iban">
          RIB : {note.rib.titulaire ? `${note.rib.titulaire} · ` : ''}
          {note.statut === 'envoyee' ? masquerIban(note.rib.iban) : note.rib.iban}
          {note.rib.bic ? ` · ${note.rib.bic}` : ''}
        </p>
      ) : null}
      {note?.motif_refus && <p className="login-screen__erreur">Motif du refus : {note.motif_refus}</p>}
      {note?.saison_cloturee && (
        <p className="muted">Saison de la pièce clôturée au Financier : rangée dans la saison en cours.</p>
      )}
      {note && note.depenses.some((d) => d.pieces.length) && (
        <button
          type="button"
          className="btn btn--secondary"
          onClick={() =>
            telechargerFichier(api.urlJustificatifs(note.id), 'justificatifs.zip').catch((err) => setErreur(err.message))
          }
        >
          <Icon name="download" size={18} /> Télécharger les justificatifs
        </button>
      )}
      {note?.operation && (
        <div className="nf-ligne nf-paiement-vu">
          <span className="nf-ligne__corps">
            <span className="nf-ligne__titre">{note.statut === 'envoyee' ? 'Payée selon la banque' : 'Payée'}</span>
            <span className="muted">
              {note.operation.libelle} · {api.euros(note.operation.montant_centimes)} le {api.dateCourte(note.operation.date)}
              {-note.operation.montant_centimes !== note.total_centimes
                ? ` · écart ${-note.operation.montant_centimes - note.total_centimes > 0 ? '+' : ''}${api.euros(-note.operation.montant_centimes - note.total_centimes)}`
                : ''}
            </span>
          </span>
          {note.detachable && (
            <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => agir(() => api.detacher(note.id))}>
              {note.statut === 'envoyee' ? 'Pas cette transaction bancaire' : 'Détacher de la transaction bancaire'}
            </button>
          )}
        </div>
      )}
      {note?.statut === 'remboursee' && note.ecart_centimes ? (
        <Ecart note={note} enCours={enCours} onChoix={(choix) => agir(() => api.reglerEcart(note.id, choix))} />
      ) : null}
      {note?.rangement && note.nom_propose ? (
        <p className="muted nf-rangement">
          À la validation : « {note.nom_propose} », rangée dans {lieuRangement(note.rangement)}
        </p>
      ) : note?.rangement ? (
        <p className="muted nf-rangement">Rangée dans {lieuRangement(note.rangement)}</p>
      ) : null}
      {note && ETAPE_AVANT[note.statut] && refus === null && (
        <button type="button" className="btn btn--link" disabled={enCours} onClick={() => agir(() => api.revenir(note.id))}>
          Revenir en arrière : {ETAPE_AVANT[note.statut]}
        </button>
      )}
      {note && !(note.statut === 'remboursee' && note.operation_id) && refus === null && !confirmer && (
        <button type="button" className="btn btn--link nf-supprimer" disabled={enCours} onClick={() => setConfirmer(true)}>
          {note.nature === 'frais' && !note.etablie ? 'Annuler cette note : elle revient à la personne' : 'Annuler cette pièce : tout défaire'}
        </button>
      )}
      {note && confirmer && (
        <div className="nf-confirmer" role="alert">
          <strong>Êtes-vous sûr ?</strong>
          {note.nature === 'frais' && !note.etablie ? (
            <p>La note revient à {qui(note)} : ses dépenses repassent « À envoyer » et elle est prévenue.</p>
          ) : (
            <ul>
              <li>La pièce et ses lignes sont effacées des comptes.</li>
              <li>Son fichier part à la corbeille de Docs. Un fichier resté sur un drive n’est pas touché.</li>
              {note.operation_id ? <li>Sa transaction bancaire redevient « Justificatif manquant ».</li> : null}
              {note.especes ? <li>Ses lignes de caisse sont effacées aussi.</li> : null}
            </ul>
          )}
          <span className="nf-confirmer__boutons">
            <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => setConfirmer(false)}>
              Annuler
            </button>
            <button type="button" className="btn btn--danger" disabled={enCours} onClick={() => agir(() => api.supprimerNote(note.id))}>
              Oui, tout défaire
            </button>
          </span>
        </div>
      )}
      {refus !== null && (
        <>
          <label htmlFor="nf-motif">Motif du refus</label>
          <textarea id="nf-motif" rows={3} value={refus} onChange={(e) => setRefus(e.target.value)} autoFocus />
        </>
      )}
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </Modal>
  )
}

// Choix de la personne pour qui le trésorier saisit : les membres de
// l'école, puis les personnes extérieures (notes-de-frais.md §7 quater), avec une
// recherche par nom ; en bas, « + Quelqu'un d'extérieur ».
export function ChoixPersonneModal({ onClose, onChoisie, initial = '' }) {
  const [personnes, setPersonnes] = useState(null)
  const [recherche, setRecherche] = useState(initial)
  const [nouvel, setNouvel] = useState(null) // { nom, email, rib }
  const [erreur, setErreur] = useState('')

  useEffect(() => {
    api
      .personnes()
      .then(setPersonnes)
      .catch((err) => setErreur(err.message))
  }, [])

  const cle = recherche.trim().toLocaleLowerCase('fr')
  const trouvees = (personnes ?? []).filter((p) => p.nom.toLocaleLowerCase('fr').includes(cle))
  const premierExterieur = trouvees.find((p) => p.role === 'extérieur')

  if (nouvel) {
    return (
      <Modal
        title="Quelqu’un d’extérieur"
        onClose={onClose}
        footer={
          <div className="nf-boutons">
            <button type="button" className="btn btn--secondary" onClick={() => setNouvel(null)}>
              Annuler
            </button>
            <button
              type="button"
              className="btn btn--primary"
              disabled={!nouvel.nom.trim()}
              onClick={async () => {
                setErreur('')
                try {
                  onChoisie(await api.ajouterExterieur({ ...nouvel, rib: nouvel.rib.iban.trim() ? nouvel.rib : null }))
                } catch (err) {
                  setErreur(err.message)
                }
              }}
            >
              Ajouter
            </button>
          </div>
        }
      >
        <FicheExterieur fiche={nouvel} onChange={setNouvel} />
        {erreur && <p className="login-screen__erreur">{erreur}</p>}
      </Modal>
    )
  }

  return (
    <Modal title="Pour qui ?" onClose={onClose}>
      <input
        type="search"
        className="field-input"
        placeholder="Rechercher un nom"
        value={recherche}
        onChange={(e) => setRecherche(e.target.value)}
      />
      {!personnes && !erreur && <p className="muted">Chargement…</p>}
      <div className="nf-liste">
        {trouvees.map((p) => (
          <Fragment key={p.person_id}>
            {p === premierExterieur && <p className="nf-vir-h">Extérieurs</p>}
            <button type="button" className="nf-ligne nf-ligne--note" onClick={() => onChoisie(p)}>
              <span className="nf-ligne__corps">
                <span className="nf-ligne__titre">{p.nom}</span>
                {p.role && p.role !== 'extérieur' && <span className="muted">{p.role}</span>}
              </span>
            </button>
          </Fragment>
        ))}
      </div>
      {personnes && (
        <button
          type="button"
          className="btn btn--secondary nf-ajout-exterieur"
          onClick={() => setNouvel({ nom: recherche.trim(), email: '', telephone: '', rib: ribVide(null) })}
        >
          + Quelqu’un d’extérieur
        </button>
      )}
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </Modal>
  )
}

// Nom, mail et RIB d'une personne extérieure : ajout depuis « Pour qui ? »,
// correction depuis Financier › ⋯ › Extérieurs.
export function FicheExterieur({ fiche, onChange }) {
  return (
    <>
      <label htmlFor="nf-ext-nom">Nom</label>
      <input id="nf-ext-nom" value={fiche.nom} onChange={(e) => onChange({ ...fiche, nom: e.target.value })} autoComplete="off" />
      <label htmlFor="nf-ext-email">Mail (facultatif, pour le prévenir)</label>
      <input
        id="nf-ext-email"
        type="email"
        value={fiche.email}
        onChange={(e) => onChange({ ...fiche, email: e.target.value })}
        autoComplete="off"
      />
      <label htmlFor="nf-ext-telephone">Téléphone (facultatif)</label>
      <input
        id="nf-ext-telephone"
        type="tel"
        value={fiche.telephone}
        onChange={(e) => onChange({ ...fiche, telephone: e.target.value })}
        autoComplete="off"
      />
      <ChampsRib rib={fiche.rib} onChange={(rib) => onChange({ ...fiche, rib })} />
    </>
  )
}

// Menu ⋯ › « Annuler le dernier import » : défait les pièces encore À valider
// du dernier lot importé (§7 quinquies) ; celles déjà validées restent.
export function AnnulerImportModal({ onClose, onFait }) {
  const [dernier, setDernier] = useState(undefined) // undefined : en lecture ; null : rien
  const [enCours, setEnCours] = useState(false)
  const [erreur, setErreur] = useState('')
  useEffect(() => {
    api
      .dernierImport()
      .then(setDernier)
      .catch((e) => setErreur(e.message))
  }, [])
  const n = dernier?.a_valider ?? 0
  return (
    <Modal
      title="Annuler le dernier import"
      onClose={onClose}
      footer={
        n > 0 ? (
          <div className="nf-boutons">
            <button type="button" className="btn btn--secondary" onClick={onClose}>
              Garder
            </button>
            <button
              type="button"
              className="btn btn--danger"
              disabled={enCours}
              onClick={async () => {
                setEnCours(true)
                try {
                  await api.annulerImport(dernier.batch_id)
                  onFait()
                } catch (e) {
                  setErreur(e.message)
                  setEnCours(false)
                }
              }}
            >
              Annuler {n > 1 ? `ces ${n} pièces` : 'cette pièce'}
            </button>
          </div>
        ) : null
      }
    >
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
      {dernier === undefined && !erreur && <p className="muted">Lecture…</p>}
      {dernier === null && <p>Aucun import à annuler.</p>}
      {dernier && n === 0 && <p>Les {dernier.total} pièces de l’import du {api.dateCourte(dernier.le)} sont déjà validées : rien à annuler.</p>}
      {dernier && n > 0 && (
        <p>
          Import du {api.dateCourte(dernier.le)} : {n > 1 ? `${n} pièces encore à valider` : 'une pièce encore à valider'}
          {n < dernier.total ? ` sur ${dernier.total} (les autres sont déjà validées et restent)` : ''}. Les annuler les retire de l’appli
          avec leurs fichiers.
        </p>
      )}
    </Modal>
  )
}

// Une pièce payée par une ligne qui ne fait pas son montant (Seb, 6/11) :
// dire ce qu'on fait de l'écart. La décision reste écrite sur la pièce.
const ECARTS = { refund: 'Il nous rembourse', pay_rest: 'On lui doit encore', write_off: 'On laisse tomber' }

function Ecart({ note, enCours, onChoix }) {
  const [ouvert, setOuvert] = useState(false)
  const ecart = note.ecart_centimes
  const texte = `${ecart > 0 ? 'payé ' : 'reste '}${api.euros(Math.abs(ecart))} ${ecart > 0 ? 'de trop' : 'à payer'}`
  if (note.ecart_regle) {
    return (
      <p className="nf-ecart">
        Écart {texte} : {ECARTS[note.ecart_regle]}
        {note.ecart_regle === 'refund' ? ' (remboursement attendu sur le compte)' : note.ecart_regle === 'pay_rest' ? ' (une pièce À payer du reste est dans Virements)' : ''}
      </p>
    )
  }
  return (
    <div className="nf-ecart">
      <p>Écart avec la transaction bancaire : {texte}.</p>
      {ouvert ? (
        <div className="nf-choix">
          {ecart > 0 && (
            <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => onChoix('refund')}>
              Il nous rembourse {api.euros(ecart)}
            </button>
          )}
          {ecart < 0 && (
            <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => onChoix('pay_rest')}>
              On lui doit encore {api.euros(-ecart)}
            </button>
          )}
          <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => onChoix('write_off')}>
            On laisse tomber
          </button>
        </div>
      ) : (
        <button type="button" className="btn btn--secondary" disabled={enCours} onClick={() => setOuvert(true)}>
          Régler l’écart…
        </button>
      )}
    </div>
  )
}

// « Docs › Financier › … » ou, sur un drive du club, « Drive › … ».
function lieuRangement(rangement) {
  return rangement.startsWith('Drive') ? rangement : `Docs › ${rangement}`
}
