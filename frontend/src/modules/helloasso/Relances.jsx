import { useEffect, useRef, useState } from 'react'
import Modal from '../../components/Modal.jsx'
import * as api from './api.js'
import { dehors, useToast } from './Contact.jsx'
import TexteAMots from './TexteAMots.jsx'

// Relancer les impayés (spec/modules/helloasso.md §7.4 bis, maquette validée
// par Seb le 1er décembre 2026 : https://claude.ai/artifact/L65Bo7pPcynCZwPMFZwx8G).
// Admin › À encaisser : une ligne par impayé (nom, montant, statut, Mail,
// SMS) ; toucher le nom ouvre le dossier (journal, commentaire, ⋯, « Classer
// le dossier ») ; ⋮ › Message de relance règle le mail et le SMS modèles.

const euros = (centimes) =>
  (centimes / 100).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' })

const jour = (iso) => (iso ? new Date(iso).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' }) : '')

const quand = (iso) =>
  iso
    ? new Date(iso).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' }) +
      (iso.length > 10 && !iso.endsWith('T10:00:00')
        ? `, ${new Date(iso).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}`
        : '')
    : ''

const echeance = (d) => `${/^\d+$/.test(d.installment) ? `Paiement ${d.installment}` : 'Échéance'} du ${jour(d.due_date)}`

// Le SMS part de l'appli SMS du téléphone ; sur ordinateur, il est copié
// avec le numéro (Seb, 1er décembre 2026 : SMS aussi sur ordinateur).
const surTelephone = () => window.matchMedia?.('(pointer: coarse)').matches ?? false

const QUOI = {
  refused: 'HelloAsso',
  mail: 'Mail envoyé',
  sms: 'SMS préparé',
  comment: 'Commentaire',
  reply: 'Réponse en un clic',
  received: 'Mail reçu',
  paid: 'Payé',
  closed: 'Dossier classé',
  reopened: 'Dossier rouvert',
}

export function Statut({ statut }) {
  return <span className={`relance__statut relance__statut--${statut.key}`}>{statut.label}</span>
}

// Mail ou SMS rempli pour la personne, relu et modifiable avant de partir.
function Relancer({ ecoleId, dossier, kind, onClose, onFait }) {
  const [lu, setLu] = useState(null)
  const [sujet, setSujet] = useState('')
  const [texte, setTexte] = useState('')
  const [erreur, setErreur] = useState('')
  const [envoi, setEnvoi] = useState(false)
  const [essaiFait, setEssaiFait] = useState('')

  useEffect(() => {
    api
      .messageImpaye(ecoleId, dossier.id)
      .then((m) => {
        setLu(m)
        setSujet(m.subject)
        setTexte(kind === 'mail' ? m.body : m.sms)
      })
      .catch((e) => setErreur(e.message))
  }, [ecoleId, dossier.id, kind])

  // Le même mail, envoyé à soi-même pour voir les boutons ; rien au dossier.
  async function essai() {
    setErreur('')
    setEssaiFait('')
    try {
      const { to } = await api.essaiMailImpaye(ecoleId, dossier.id, sujet, texte)
      setEssaiFait(`Essai envoyé à ${to}. Un clic sur ses boutons répond pour ce dossier.`)
    } catch (e) {
      setErreur(e.message)
    }
  }

  async function partir() {
    setErreur('')
    setEnvoi(true)
    try {
      if (kind === 'mail') {
        await api.relancerParMail(ecoleId, dossier.id, sujet, texte)
        onFait('Mail envoyé')
      } else {
        const { phone } = await api.relancerParSms(ecoleId, dossier.id, texte)
        if (surTelephone()) {
          window.location.href = `sms:${phone}?body=${encodeURIComponent(texte)}`
          onFait('SMS préparé dans ton téléphone')
        } else {
          await navigator.clipboard?.writeText(texte).catch(() => {})
          onFait(`SMS copié : à envoyer au ${phone}`)
        }
      }
    } catch (e) {
      setErreur(e.message)
      setEnvoi(false)
    }
  }

  const nom = `${dossier.first_name} ${dossier.last_name}`
  return (
    <Modal
      title={`${kind === 'mail' ? 'Mail' : 'SMS'} · ${nom}`}
      onClose={onClose}
      footer={
        <div className="contact__pied">
          <button type="button" className="btn btn--secondary" onClick={onClose}>
            Annuler
          </button>
          <button
            type="button"
            className="btn btn--primary"
            onClick={partir}
            disabled={!lu || envoi || !texte.trim() || (kind === 'mail' && !sujet.trim())}
          >
            {kind === 'mail' ? (envoi ? 'Envoi…' : 'Envoyer') : surTelephone() ? 'Ouvrir dans le téléphone' : 'Copier le SMS'}
          </button>
        </div>
      }
    >
      <p className="muted">
        {euros(dossier.amount)} · {dossier.status.label}
      </p>
      {lu && kind === 'mail' && (
        <>
          <p>
            <span className="muted">À </span>
            {lu.to_name}
            {lu.minor && ' (a payé sur HelloAsso)'}
            {lu.to && <span className="muted"> · {lu.to}</span>}
          </p>
          <p>
            <span className="muted">De </span>
            {lu.sender}
          </p>
          <label className="contact__lab" htmlFor="relance-objet">
            Objet
          </label>
          <input id="relance-objet" className="field-input" value={sujet} onChange={(e) => setSujet(e.target.value)} />
        </>
      )}
      <label className="contact__lab" htmlFor="relance-texte">
        Message · modifiable pour cette personne seulement
      </label>
      <textarea
        id="relance-texte"
        className="field-input contact__message relance__texte"
        value={texte}
        onChange={(e) => setTexte(e.target.value)}
      />
      {kind === 'mail' && (
        <button type="button" className="btn btn--secondary" onClick={essai} disabled={!lu || envoi || !texte.trim()}>
          M’envoyer un essai
        </button>
      )}
      {essaiFait && <p className="muted">{essaiFait}</p>}
      <p className="muted">Le modèle se change dans ⋮ › Message de relance.</p>
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </Modal>
  )
}

// Le dossier d'un impayé : statut, Mail, SMS, ⋯, commentaire, journal.
export function DossierImpaye({ ecoleId, id, onClose, onChange }) {
  const [d, setD] = useState(null)
  const [commentaire, setCommentaire] = useState('')
  const [ouvert, setOuvert] = useState(null) // 'mail' | 'sms' | 'paye' | 'menu'
  const [comment, setComment] = useState('virement')
  const [erreur, setErreur] = useState('')
  const [toast, montrer] = useToast()

  const relire = () =>
    api
      .dossierImpaye(ecoleId, id)
      .then(setD)
      .catch((e) => setErreur(e.message))
  useEffect(() => {
    relire()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ecoleId, id])

  async function faire(action, texte) {
    setErreur('')
    try {
      setD(await action())
      onChange()
      if (texte) montrer(texte)
    } catch (e) {
      setErreur(e.message)
    }
  }

  async function classer() {
    await faire(() => api.classerDossier(ecoleId, id))
    onClose()
  }

  if (!d)
    return (
      <Modal title="Dossier" onClose={onClose}>
        {erreur ? <p className="login-screen__erreur">{erreur}</p> : <p className="muted">Chargement…</p>}
      </Modal>
    )

  const classe = d.status.key === 'closed'
  return (
    <Modal
      title={`${d.first_name} ${d.last_name}`}
      onClose={onClose}
      footer={
        <button
          type="button"
          className="btn btn--primary relance__classer"
          onClick={classe ? () => faire(() => api.rouvrirDossier(ecoleId, id), 'Dossier rouvert') : classer}
        >
          {classe ? 'Rouvrir le dossier' : 'Classer le dossier'}
        </button>
      }
    >
      <p className="muted">{echeance(d)}</p>
      <p className="relance__somme">{euros(d.amount)}</p>
      <Statut statut={d.status} />
      <div className="relance__boutons">
        <button type="button" className="btn btn--secondary" onClick={() => setOuvert('mail')}>
          ✉ Mail{d.mails ? ` (${d.mails})` : ''}
        </button>
        {d.has_phone && (
          <button type="button" className="btn btn--secondary" onClick={() => setOuvert('sms')}>
            💬 SMS{d.sms ? ` (${d.sms})` : ''}
          </button>
        )}
        <button
          type="button"
          className="btn btn--secondary"
          aria-label="Plus d'actions"
          onClick={() => setOuvert(ouvert === 'menu' ? null : 'menu')}
        >
          ⋯
        </button>
      </div>
      {ouvert === 'menu' && (
        <div className="relance__menu">
          <button type="button" className="btn btn--secondary" onClick={() => setOuvert('paye')}>
            Marquer comme payé
          </button>
        </div>
      )}
      {ouvert === 'paye' && (
        <div className="relance__menu">
          <label className="contact__lab" htmlFor="relance-paye">
            Payé par
          </label>
          <select id="relance-paye" className="field-input" value={comment} onChange={(e) => setComment(e.target.value)}>
            <option value="virement">virement</option>
            <option value="chèque">chèque</option>
            <option value="espèces">espèces</option>
          </select>
          <div className="contact__pied">
            <button type="button" className="btn btn--secondary" onClick={() => setOuvert(null)}>
              Annuler
            </button>
            <button
              type="button"
              className="btn btn--secondary"
              onClick={() => {
                setOuvert(null)
                faire(() => api.marquerPaye(ecoleId, id, comment), 'Noté comme payé')
              }}
            >
              Noter comme payé
            </button>
          </div>
        </div>
      )}

      <label className="contact__lab" htmlFor="relance-commentaire">
        Ajouter un commentaire
      </label>
      <textarea
        id="relance-commentaire"
        className="field-input"
        rows={2}
        value={commentaire}
        onChange={(e) => setCommentaire(e.target.value)}
      />
      {commentaire.trim() && (
        <button
          type="button"
          className="btn btn--secondary"
          onClick={() =>
            faire(() => api.commenterImpaye(ecoleId, id, commentaire), 'Commentaire ajouté').then(() =>
              setCommentaire(''),
            )
          }
        >
          Ajouter
        </button>
      )}
      {erreur && <p className="login-screen__erreur">{erreur}</p>}

      <h3 className="relance__titre">Journal</h3>
      <ul className="relance__journal">
        {d.log.map((e, i) => (
          <li key={i} className={e.kind === 'comment' ? 'relance__note' : undefined}>
            <small>
              {quand(e.at)} · {QUOI[e.kind] ?? e.kind}
              {e.author && e.kind !== 'refused' ? ` · ${e.author}` : ''}
            </small>
            {e.subject && <b>{e.subject}</b>}
            {e.body && <span>{e.body}</span>}
            {e.error && <span className="login-screen__erreur">Pas parti : {e.error}</span>}
          </li>
        ))}
      </ul>

      {(ouvert === 'mail' || ouvert === 'sms') &&
        dehors(
          <Relancer
            ecoleId={ecoleId}
            dossier={d}
            kind={ouvert}
            onClose={() => setOuvert(null)}
            onFait={(texte) => {
              setOuvert(null)
              montrer(texte)
              relire()
              onChange()
            }}
          />,
        )}
      {toast}
    </Modal>
  )
}

// La ligne d'un impayé dans À encaisser.
export function LigneImpaye({ ecoleId, dossier, onOuvrir, onChange }) {
  const [ouvert, setOuvert] = useState(null)
  const [toast, montrer] = useToast()
  return (
    <div className="relance__ligne">
      <button type="button" className="relance__nom" onClick={onOuvrir}>
        <span>
          <b>{dossier.last_name}</b> {dossier.first_name} · {euros(dossier.amount)}
        </span>
        <small className="muted">{echeance(dossier)}</small>
        <Statut statut={dossier.status} />
      </button>
      {dossier.status.key !== 'closed' && dossier.status.key !== 'paid' && (
        <div className="relance__boutons">
          <button type="button" className="btn btn--secondary" onClick={() => setOuvert('mail')}>
            ✉ Mail{dossier.mails ? ` (${dossier.mails})` : ''}
          </button>
          {dossier.has_phone !== false && (
            <button type="button" className="btn btn--secondary" onClick={() => setOuvert('sms')}>
              💬 SMS{dossier.sms ? ` (${dossier.sms})` : ''}
            </button>
          )}
        </div>
      )}
      {ouvert &&
        dehors(
          <Relancer
            ecoleId={ecoleId}
            dossier={dossier}
            kind={ouvert}
            onClose={() => setOuvert(null)}
            onFait={(texte) => {
              setOuvert(null)
              montrer(texte)
              onChange()
            }}
          />,
        )}
      {toast}
    </div>
  )
}

const MOTS = {
  '{bonjour}': 'Bonjour',
  '{prénom}': 'prénom',
  '{élève}': 'élève',
  '{montant}': 'montant',
  '{date}': 'date',
  '{saison}': 'saison',
  '{solution 1}': 'solution 1',
  '{solution 2}': 'solution 2',
  '{solution 3}': 'solution 3',
  '{réponses}': 'réponses en un clic',
  '{signature}': 'signature',
}

// ⋮ › Message de relance : d'où part le mail, qui signe, le mail et le SMS modèles.
export function MessageDeRelance({ ecoleId, onClose }) {
  const [r, setR] = useState(null)
  const [erreur, setErreur] = useState('')
  const [envoi, setEnvoi] = useState(false)
  const champs = { subject: useRef(null), body: useRef(null), sms: useRef(null) }
  const [dernier, setDernier] = useState('body')
  const [essai, setEssai] = useState(false)

  useEffect(() => {
    api
      .messageDeRelance(ecoleId)
      .then(setR)
      .catch((e) => setErreur(e.message))
  }, [ecoleId])

  const changer = (cle, valeur) => setR((x) => ({ ...x, [cle]: valeur }))

  // Au curseur du dernier texte touché (objet, mail ou SMS).
  const inserer = (mot) => champs[dernier].current?.inserer(mot)

  async function enregistrer() {
    setErreur('')
    setEnvoi(true)
    try {
      await api.reglerMessageDeRelance(ecoleId, {
        box_id: r.box_id,
        sign_treasurer: r.sign_treasurer,
        sign_president: r.sign_president,
        sign_secretary: r.sign_secretary,
        subject: r.subject,
        body: r.body,
        sms: r.sms,
      })
      onClose()
    } catch (e) {
      setErreur(e.message)
      setEnvoi(false)
    }
  }

  // Un vrai paiement de 1 € par carte, pour voir le lien marcher ; la page
  // de retour propose de le rembourser.
  async function essayer() {
    setErreur('')
    setEssai(true)
    try {
      window.location.href = (await api.essayerLienDePaiement(ecoleId)).url
    } catch (e) {
      setErreur(e.message)
      setEssai(false)
    }
  }

  const personnes = (liste) =>
    liste?.length
      ? liste.map((p) => [p.name, p.phone].filter(Boolean).join(' · ')).join(' ; ')
      : 'Personne dans le Bureau de la saison (Admin › École › Administrateurs).'

  const zone = (cle, id, lignes) => (
    <TexteAMots
      id={id}
      ref={champs[cle]}
      value={r[cle]}
      mots={MOTS}
      unLigne={cle === 'subject'}
      lignes={lignes}
      onFocus={() => setDernier(cle)}
      onChange={(valeur) => changer(cle, valeur)}
    />
  )

  return (
    <Modal
      title="Message de relance"
      onClose={onClose}
      footer={
        <div className="contact__pied">
          <button type="button" className="btn btn--secondary" onClick={onClose}>
            Annuler
          </button>
          <button type="button" className="btn btn--primary" onClick={enregistrer} disabled={!r || envoi}>
            Enregistrer
          </button>
        </div>
      }
    >
      {!r && !erreur && <p className="muted">Chargement…</p>}
      {r && (
        <>
          <fieldset className="relance__groupe">
            <legend>De</legend>
            <label className="relance__choix">
              <input
                type="radio"
                name="relance-de"
                checked={r.box_id === null}
                onChange={() => changer('box_id', null)}
              />{' '}
              Mail de l’appli{r.app_sender ? ` (${r.app_sender})` : ''}
            </label>
            {r.boxes.map((b) => (
              <label key={b.id} className="relance__choix">
                <input
                  type="radio"
                  name="relance-de"
                  checked={r.box_id === b.id}
                  onChange={() => changer('box_id', b.id)}
                />{' '}
                Boîte {b.name} ({b.address})
              </label>
            ))}
            <p className="muted">
              {r.boxes.length
                ? 'Depuis une boîte de Messages › Mail : les réponses arrivent dans cette boîte, et une copie va dans ses « Envoyés ».'
                : 'Connectez une boîte dans Messages › Mail pour que les réponses y arrivent.'}
            </p>
          </fieldset>

          <fieldset className="relance__groupe">
            <legend>Signé par</legend>
            <label className="relance__choix">
              <input
                type="checkbox"
                checked={r.sign_treasurer}
                onChange={(e) => changer('sign_treasurer', e.target.checked)}
              />{' '}
              Trésorier·e
            </label>
            <p className="muted relance__retrait">{personnes(r.board.treasurer)}</p>
            <label className="relance__choix">
              <input
                type="checkbox"
                checked={r.sign_president}
                onChange={(e) => changer('sign_president', e.target.checked)}
              />{' '}
              Président·e
            </label>
            <p className="muted relance__retrait">{personnes(r.board.president)}</p>
            <label className="relance__choix">
              <input
                type="checkbox"
                checked={r.sign_secretary}
                onChange={(e) => changer('sign_secretary', e.target.checked)}
              />{' '}
              Secrétaire
            </label>
            <p className="muted relance__retrait">{personnes(r.board.secretary)}</p>
          </fieldset>

          <label className="contact__lab" htmlFor="relance-modele-objet">
            Objet du mail
          </label>
          {zone('subject', 'relance-modele-objet')}
          <div className="relance__mots">
            <span className="muted">Insérer :</span>
            {r.fields.map((mot) => (
              <button key={mot} type="button" className="relance__mot" onMouseDown={(e) => e.preventDefault()} onClick={() => inserer(mot)}>
                {MOTS[mot] ?? mot}
              </button>
            ))}
          </div>
          <label className="contact__lab" htmlFor="relance-modele-mail">
            Texte du mail
          </label>
          {zone('body', 'relance-modele-mail', 16)}
          <label className="contact__lab" htmlFor="relance-modele-sms">
            Texte du SMS
          </label>
          {zone('sms', 'relance-modele-sms', 4)}
          <p className="muted">
            Les badges sont remplis pour chaque personne ; touchez le texte puis un bouton Insérer pour en ajouter
            un. Bonjour : « Bonjour Emma, » pour un majeur ; pour un mineur, son responsable légal. Solution 2 : un
            lien pour payer le montant par carte, en une fois. Solution 3 : le virement, avec l’IBAN de l’école et
            un libellé propre au dossier, retrouvé tout seul dans les comptes. Réponses en un clic : les 4 réponses
            dans le mail, un lien vers elles dans le SMS.
          </p>
          <button type="button" className="btn btn--secondary" onClick={essayer} disabled={essai}>
            {essai ? 'Ouverture…' : 'Essayer un lien de paiement (1 €)'}
          </button>
          <p className="muted">Vous payez 1 € par carte comme un adhérent ; HelloAsso revient ici et propose de le rembourser.</p>
        </>
      )}
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </Modal>
  )
}
