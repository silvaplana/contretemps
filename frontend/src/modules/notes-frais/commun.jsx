import { useEffect, useState } from 'react'
import * as api from '../../api/notesFrais.js'
import Icon from '../../components/Icon.jsx'
import { mots } from '../../api/mots.js'

// Vignette d'un justificatif : lu avec la session puis affiché par une URL
// locale (jamais d'URL publique). Un clic l'ouvre en grand. `piece.charger` :
// autre façon d'obtenir le fichier (l'avis gardé sur une transaction bancaire).
export function Vignette({ piece, onSupprimer }) {
  const [url, setUrl] = useState(null)
  const [grand, setGrand] = useState(false)
  // Une image que le navigateur ne sait pas montrer (HEIC…) : l'icône, et un clic l'ouvre à part (Seb, 10/11).
  const [illisible, setIllisible] = useState(false)
  const estImage = piece.type_mime?.startsWith('image/') && !illisible

  useEffect(() => {
    let annule = false
    let local = null
    // Sans point-virgule, une ligne qui commence par « ( » appelait `null(…)` : écran vide (Seb, 10/11).
    const fichier = piece.charger ? piece.charger() : api.urlPiece(piece.id)
    fichier
      .then((u) => {
        local = u
        if (annule) URL.revokeObjectURL(u)
        else setUrl(u)
      })
      .catch(() => {})
    return () => {
      annule = true
      if (local) URL.revokeObjectURL(local)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `charger` change à chaque rendu, le fichier non
  }, [piece.id])

  return (
    <div className="nf-vignette">
      <button
        type="button"
        className="nf-vignette__ouvrir"
        onClick={() => (estImage ? setGrand(true) : url && window.open(url, '_blank'))}
        aria-label={`Voir ${piece.nom || 'le justificatif'}`}
      >
        {estImage && url ? <img src={url} alt="" onError={() => setIllisible(true)} /> : <Icon name="fileCheck" size={26} />}
      </button>
      {piece.preuve ? <span className="nf-vignette__legende">{piece.legende || 'Virement'}</span> : null}
      {onSupprimer && (
        <button type="button" className="nf-vignette__retirer" onClick={onSupprimer} aria-label="Retirer la photo">
          <Icon name="x" size={14} />
        </button>
      )}
      {grand && url && (
        <div className="nf-plein-ecran" onClick={() => setGrand(false)}>
          <img src={url} alt={piece.nom || 'Justificatif'} />
        </div>
      )}
    </div>
  )
}

// Repères du Financier (Seb, 17/12 ; maquette N39Dd1vV2poRYXseFe8CZv) : une
// pièce porte l'icône document jaune, une transaction bancaire l'icône banque
// bleue ; le trombone ouvre le fichier de la pièce, sans son nom.
export function SignePiece({ petit = false }) {
  return (
    <span className={petit ? 'nf-signe nf-signe--piece nf-signe--petit' : 'nf-signe nf-signe--piece'} title="Pièce">
      <Icon name="piece" size={petit ? 16 : 20} />
    </span>
  )
}

export function SigneBanque({ petit = false }) {
  return (
    <span className={petit ? 'nf-signe nf-signe--banque nf-signe--petit' : 'nf-signe nf-signe--banque'} title="Transaction bancaire">
      <Icon name="banque" size={petit ? 16 : 20} />
    </span>
  )
}

// Le premier fichier d'une pièce (pas la preuve d'un virement) ; null sans fichier.
export function premierFichier(note) {
  const pieces = (note.depenses ?? []).flatMap((d) => d.pieces ?? [])
  return (pieces.find((p) => !p.preuve) ?? pieces[0])?.id ?? null
}

// `charger` : une autre façon d'avoir l'adresse du fichier (un fichier À traiter).
export function Trombone({ pieceId, charger }) {
  if (!pieceId && !charger) return null
  function ouvrir(e) {
    e.stopPropagation()
    // L'onglet s'ouvre au toucher (sinon le navigateur le bloque), le fichier y arrive ensuite.
    const onglet = window.open('', '_blank')
    ;(charger ? charger() : api.urlPiece(pieceId))
      .then((u) => {
        if (onglet) onglet.location.href = u
        else window.open(u, '_blank')
      })
      .catch(() => onglet?.close())
  }
  return (
    <button type="button" className="nf-trombone" onClick={ouvrir} aria-label="Ouvrir le fichier" title="Ouvrir le fichier">
      <Icon name="paperclip" size={20} />
    </button>
  )
}

// La transaction bancaire d'une pièce, en bleu sous elle : rattachée ou proposée.
export function TransactionLiee({ operation, proposee = false }) {
  if (!operation) return null
  return (
    <div className="nf-transaction-liee">
      <SigneBanque petit />
      <span className="nf-transaction-liee__corps">
        {api.dateCourte(operation.date)} · {operation.libelle}
        {operation.compte ? ` · ${operation.compte}` : ''}
        <span className="muted"> · transaction bancaire {proposee ? 'proposée' : 'rattachée'}</span>
      </span>
      <span className="nf-ligne__montant">{api.euros(operation.montant_centimes)}</span>
    </div>
  )
}

export function Pieces({ pieces }) {
  if (!pieces?.length) return <span className="badge badge--warning">sans justificatif</span>
  return (
    <div className="nf-vignettes">
      {pieces.map((p) => (
        <Vignette key={p.id} piece={p} />
      ))}
    </div>
  )
}

export function BadgeStatut({ note }) {
  const classe =
    note.statut === 'refusee'
      ? 'badge--danger'
      : note.statut === 'envoyee'
        ? 'badge--warning'
        : note.statut === 'remboursee' || note.don
          ? 'badge--success'
          : ''
  return <span className={`badge ${classe}`}>{note.libelle_statut}</span>
}

// Machine commune (§8.3 bis) : les états d'une dépense, vus du trésorier.
const ETATS = {
  envoyee: ['À valider', 'badge--warning'],
  refusee: ['Refusé', 'badge--danger'],
  validee: ['À payer', ''],
  preparee: ['Préparé', ''],
  viree: ['Envoyé', ''],
  remboursee: ['Payée', 'badge--success'],
}
// Une vente s'encaisse (financier.md §8.12) : À valider → À encaisser → Encaissée.
const ETATS_VENTE = { ...ETATS, validee: ['À encaisser', ''], remboursee: ['Encaissée', 'badge--success'] }

// `proposition` (vu du trésorier, Seb 1er/11) : une pièce à valider dit
// l'état qu'un toucher lui donnera — Payé si la banque a déjà payé, sinon À payer.
export function BadgeEtat({ note, proposition = false }) {
  const etats = note.nature === 'vente' ? ETATS_VENTE : ETATS
  let [label, classe] = note.don && note.statut === 'validee' ? ['Don', 'badge--success'] : etats[note.statut]
  if (proposition && note.statut === 'envoyee' && note.nature !== 'vente') label = `À valider → ${note.operation ? 'Payée' : 'À payer'}`
  if (note.plus_tard && note.statut === 'envoyee') label = 'À trancher'
  // « Déjà payée » (§7 septies) : validée, la ligne du compte reste à trouver dans Rapprocher.
  if (note.a_rapprocher && note.statut === 'validee') label = 'À rapprocher'
  // Vérifiée, mais une ligne sans compte du plan (Seb, 20/11) : « À catégoriser », en plus de son état.
  const aCategoriser = !['envoyee', 'refusee'].includes(note.statut) && (note.depenses ?? []).some((d) => !d.categorie)
  return (
    <>
      <span className={`badge ${classe}`}>{label}</span>
      {aCategoriser && <span className="badge badge--warning">À catégoriser</span>}
    </>
  )
}

// Pastille ronde du nombre de choses à faire (sous-onglet Pièces et ses
// puces) ; rien quand il n'y a rien à faire.
// `banque` : Virements et À rattacher, l'autre couleur (Seb, 31/10 : ce n'est
// pas une pièce à valider, c'est la banque à traiter).
export function Compte({ n, banque = false }) {
  if (!n) return null
  return (
    <span className={banque ? 'nf-compte nf-compte--banque' : 'nf-compte'} aria-label={`${n} à faire`}>
      {n}
    </span>
  )
}

export const NATURES = { frais: 'Note de frais', honoraires: 'Honoraires', achat: 'Achat', vente: 'Vente', salaire: 'Paie' }
// Les natures à proposer : le bulletin de salaire seulement si l'association a des salariés (financier.md §8.11).
export const naturesProposees = (salaries) => Object.entries(NATURES).filter(([value]) => value !== 'salaire' || salaries)
// « L'association a des salariés » (Fonctionnalités › Financier), lu une fois : éteint tant qu'on ne sait pas.
export function useSalaries() {
  const [salaries, setSalaries] = useState(false)
  useEffect(() => {
    api
      .paie()
      .then((p) => setSalaries(p.active))
      .catch(() => setSalaries(false))
  }, [])
  return salaries
}

// Pourquoi l'appli propose cette nature (notes-de-frais.md §7 quinquies) :
// un prof lu sur la pièce = honoraires, une autre personne = note de frais,
// personne = achat de l'association.
export function raisonProposee(note) {
  if (!note.depenses[0]?.lue_par_ia) return null
  if (note.nature === 'vente') return 'une recette de l’association (remise, reçu ou facture émis).'
  if (note.nature === 'achat') return 'une société, facturée à l’association.'
  if (!note.personne) return note.fournisseur ? `${note.fournisseur} n’est pas dans ${mots().lEcole} : choisissez pour qui, ou ajoutez-le.` : 'nom illisible ou inconnu, choisissez pour qui.'
  if (note.nature === 'honoraires') return `${note.personne.nom} est prof ${mots().deLEcole}.`
  return `${note.personne.nom} a payé ou facturé (${note.personne.role || 'membre'}).`
}

// Qui est derrière une pièce : la personne, ou le fournisseur d'un achat.
export function qui(note) {
  if (note.nature === 'achat') return note.fournisseur || 'Fournisseur à lire'
  if (note.nature === 'vente') return note.fournisseur || 'De qui ?'
  if (note.nature === 'salaire') return note.fournisseur || 'Salarié ?'
  // Sans fiche reconnue, le nom lu sur la pièce, à confirmer.
  return note.personne?.nom ?? (note.fournisseur ? `${note.fournisseur} ?` : 'Pour qui ?')
}

// Aucun compte du plan ne convenait à la lecture (financier.md §8.2 bis) : celui qu'elle propose, à créer d'un toucher.
export function ProposerCompte({ compte, enCours, onCreer }) {
  return (
    <p className="nf-proposer-compte">
      <span className="muted">Aucun compte ne convient. Proposé : {compte}</span>
      <button type="button" className="btn btn--secondary" disabled={enCours} onClick={onCreer}>
        Créer ce compte
      </button>
    </p>
  )
}

// La preuve d'un virement lue avec la pièce (§7 quinquies) : « Rattacher à cette transaction »
// la rattache à la transaction vue sur le compte, ou la passe Envoyé en attendant.
export function PreuveVirement({ note, onPaye }) {
  const p = note.preuve
  if (!p || note.statut === 'remboursee') return null
  return (
    <div className="nf-ligne nf-paiement-vu">
      <span className="nf-ligne__corps">
        <span className="nf-ligne__titre">Preuve de virement{p.date ? ` du ${api.dateCourte(p.date)}` : ''}</span>
        <span className="muted">
          {api.euros(p.montant_centimes)}
          {p.beneficiaire ? ` à ${p.beneficiaire}` : ''}
          {p.motif ? ` · ${p.motif}` : ''}
        </span>
      </span>
      {note.statut !== 'viree' && (
        <button type="button" className="btn btn--primary" onClick={onPaye}>
          Rattacher à cette transaction bancaire
        </button>
      )}
    </div>
  )
}

// « Vu sur le compte » (financier.md §8.3 bis) : l'opération qui semble payer
// la pièce, proposée par l'appli ; rien n'est rattaché sans « Confirmer ».
// Aucune ligne du montant exact (Seb, 1er/11) : `paiements_possibles`, les
// lignes au même nom avec l'écart, et les autres pièces qu'un même virement
// paierait (« paie aussi ») ; « C'est ce paiement » rattache tout d'un coup.
export function PaiementVu({ note, onConfirme }) {
  const op = note.paiement_propose
  if (op) {
    return (
      <div className="nf-ligne nf-paiement-vu">
        <span className="nf-ligne__corps">
          <span className="nf-ligne__titre">Vu sur le compte</span>
          <span className="muted">
            {op.libelle} · {api.euros(op.montant_centimes)} le {api.dateCourte(op.date)}
            {op.compte ? ` · ${op.compte}` : ''}
          </span>
        </span>
        <button type="button" className="btn btn--primary" onClick={() => onConfirme(op, [])}>
          Rattacher à cette transaction bancaire
        </button>
      </div>
    )
  }
  if (!note.paiements_possibles?.length) return null
  return note.paiements_possibles.map((p) => (
    <div key={p.operation.id} className="nf-ligne nf-paiement-vu">
      <span className="nf-ligne__corps">
        <span className="nf-ligne__titre">Paiement possible</span>
        <span className="muted">
          {p.operation.libelle} · {api.euros(p.operation.montant_centimes)} le {api.dateCourte(p.operation.date)}
          {p.aussi.length
            ? ` · paie aussi : ${p.aussi.map((a) => a.titre).join(', ')}`
            : ` · écart ${p.ecart_centimes > 0 ? '+' : ''}${api.euros(p.ecart_centimes)}`}
        </span>
      </span>
      <button type="button" className="btn btn--secondary" onClick={() => onConfirme(p.operation, p.aussi.map((a) => a.id))}>
        C’est ce paiement
      </button>
    </div>
  ))
}

// Champs du RIB (Profil > Mon RIB et fenêtre d'envoi, spec §4.4 et §4.5).
export function ChampsRib({ rib, onChange }) {
  return (
    <>
      <label htmlFor="nf-titulaire">Titulaire du compte</label>
      <input
        id="nf-titulaire"
        value={rib.titulaire}
        onChange={(e) => onChange({ ...rib, titulaire: e.target.value })}
        autoComplete="name"
      />
      <label htmlFor="nf-iban">IBAN</label>
      <input
        id="nf-iban"
        value={rib.iban}
        onChange={(e) => onChange({ ...rib, iban: e.target.value.toUpperCase() })}
        placeholder="FR76 …"
        autoCapitalize="characters"
        spellCheck={false}
      />
      <label htmlFor="nf-bic">BIC (facultatif)</label>
      <input
        id="nf-bic"
        value={rib.bic}
        onChange={(e) => onChange({ ...rib, bic: e.target.value.toUpperCase() })}
        autoCapitalize="characters"
        spellCheck={false}
      />
    </>
  )
}

export const ribVide = (rib) => ({ titulaire: rib?.titulaire ?? '', iban: rib?.iban ?? '', bic: rib?.bic ?? '' })

export const EXPLICATION_RIB =
  'Facultatif. Sert uniquement à vous rembourser vos notes de frais ; seuls les trésoriers de l’association le voient.'
