import { useEffect, useRef, useState } from 'react'
import Modal from '../../components/Modal.jsx'
// Le même champ à badges que le Message de relance d'À encaisser (Seb :
// « exactement le même modèle »).
import TexteAMots from '../helloasso/TexteAMots.jsx'
import * as api from './api.js'

// Mail d'invitation (spec/modules/essai.md §4 ter, maquette
// https://claude.ai/artifact/DNeu8BsD9MFJB3GSPjrePG) : copie de la relance des
// impayés. ⋮ › Mail d'invitation règle le modèle ; le bouton Mail ou SMS
// d'une ligne ouvre le message rempli pour l'élève, avec la formule et le
// code promo à choisir au-dessus.

const SIGNATAIRES = [
  ['treasurer', 'Trésorier(ère)'],
  ['president', 'Président(e)'],
  ['secretary', 'Secrétaire'],
  ['board', 'Le Bureau'],
]

const MOTS = {
  '{prénom nom}': 'prénom nom',
  '{club}': 'club',
  "{lien d'inscription}": "lien d'inscription",
  '{QR code}': 'QR code',
  '{formule et code}': 'formule et code',
  '{signature}': 'signature',
}

const REPERE = '[formule et code]'

// La phrase avant « Cordialement » (Seb, 4 décembre 2026 : toujours une formule).
function phrase(formule, code) {
  if (!formule) return ''
  return code
    ? `Pour ton inscription, tu devras choisir la formule « ${formule} » et entrer le code promo « ${code} ».`
    : `Pour ton inscription, tu devras choisir la formule « ${formule} ».`
}

// Le SMS part de l'appli SMS du téléphone ; sur ordinateur, il est copié.
const surTelephone = () => window.matchMedia?.('(pointer: coarse)').matches ?? false

// Une liste à cocher, avec « + Ajouter » pour ce que HelloAsso ne donne pas.
function Cases({ titre, aide, tous, coches, onChange, ajouter }) {
  const [nouveau, setNouveau] = useState('')
  const liste = [...tous, ...coches.filter((x) => !tous.includes(x))]
  return (
    <fieldset className="relance__groupe">
      <legend>{titre}</legend>
      <p className="muted">{aide}</p>
      {liste.map((x) => (
        <label key={x} className="relance__choix">
          <input
            type="checkbox"
            checked={coches.includes(x)}
            onChange={(e) => onChange(e.target.checked ? [...coches, x] : coches.filter((y) => y !== x))}
          />{' '}
          {x}
        </label>
      ))}
      <div className="invitation__ajout">
        <input
          className="field-input"
          aria-label={ajouter}
          placeholder={ajouter}
          value={nouveau}
          onChange={(e) => setNouveau(e.target.value)}
        />
        <button
          type="button"
          className="btn btn--secondary"
          disabled={!nouveau.trim()}
          onClick={() => {
            const x = nouveau.trim()
            if (!coches.includes(x)) onChange([...coches, x])
            setNouveau('')
          }}
        >
          + Ajouter
        </button>
      </div>
    </fieldset>
  )
}

// ⋮ › Mail d'invitation : le modèle de l'école.
export function ModeleInvitation({ ecoleId, onClose }) {
  const [r, setR] = useState(null)
  const [erreur, setErreur] = useState('')
  const [envoi, setEnvoi] = useState(false)
  const champs = { subject: useRef(null), body: useRef(null), sms: useRef(null) }
  const [dernier, setDernier] = useState('body')

  useEffect(() => {
    api
      .modeleInvitation(ecoleId)
      .then(setR)
      .catch((e) => setErreur(e.message))
  }, [ecoleId])

  const changer = (cle, valeur) => setR((x) => ({ ...x, [cle]: valeur }))
  const inserer = (mot) => champs[dernier].current?.inserer(mot)

  async function enregistrer() {
    setErreur('')
    setEnvoi(true)
    try {
      const { box_id, signer, link, formulas, codes, subject, body, sms } = r
      await api.reglerInvitation(ecoleId, { box_id, signer, link, formulas, codes, subject, body, sms })
      onClose()
    } catch (e) {
      setErreur(e.message)
      setEnvoi(false)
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
      title="Mail d'invitation"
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
              <input type="radio" name="invitation-de" checked={r.box_id === null} onChange={() => changer('box_id', null)} />{' '}
              Mail de l’appli{r.app_sender ? ` (${r.app_sender})` : ''}
            </label>
            {r.boxes.map((b) => (
              <label key={b.id} className="relance__choix">
                <input type="radio" name="invitation-de" checked={r.box_id === b.id} onChange={() => changer('box_id', b.id)} />{' '}
                Boîte {b.name} ({b.address})
              </label>
            ))}
          </fieldset>

          <fieldset className="relance__groupe">
            <legend>Signé par</legend>
            {SIGNATAIRES.map(([cle, nom]) => (
              <div key={cle}>
                <label className="relance__choix">
                  <input type="radio" name="invitation-signe" checked={r.signer === cle} onChange={() => changer('signer', cle)} />{' '}
                  {nom}
                </label>
                {cle !== 'board' && <p className="muted relance__retrait">{personnes(r.board[cle])}</p>}
              </div>
            ))}
          </fieldset>

          <Cases
            titre="Formules proposées"
            aide="Celles de la campagne HelloAsso de la saison. Cochées : dans la liste au-dessus de chaque mail."
            tous={r.available_formulas}
            coches={r.formulas}
            onChange={(v) => changer('formulas', v)}
            ajouter="Autre formule"
          />
          <Cases
            titre="Codes promo proposés"
            aide="Ceux déjà utilisés dans les adhésions (HelloAsso ne donne pas la liste)."
            tous={r.available_codes}
            coches={r.codes}
            onChange={(v) => changer('codes', v)}
            ajouter="Autre code"
          />

          <label className="contact__lab" htmlFor="invitation-lien">
            Lien pour s'inscrire
          </label>
          <input
            id="invitation-lien"
            className="field-input"
            type="url"
            placeholder="https://…"
            value={r.link}
            onChange={(e) => changer('link', e.target.value)}
          />
          <p className="muted">Devient le mot « lien d'inscription » et le QR code du mail.</p>

          <label className="contact__lab" htmlFor="invitation-modele-objet">
            Objet du mail
          </label>
          {zone('subject', 'invitation-modele-objet')}
          <div className="relance__mots">
            <span className="muted">Insérer :</span>
            {r.fields.map((mot) => (
              <button key={mot} type="button" className="relance__mot" onMouseDown={(e) => e.preventDefault()} onClick={() => inserer(mot)}>
                {MOTS[mot] ?? mot}
              </button>
            ))}
          </div>
          <label className="contact__lab" htmlFor="invitation-modele-mail">
            Texte du mail
          </label>
          {zone('body', 'invitation-modele-mail', 16)}
          <label className="contact__lab" htmlFor="invitation-modele-sms">
            Texte du SMS
          </label>
          {zone('sms', 'invitation-modele-sms', 4)}
          <p className="muted">
            Les badges sont remplis pour chaque élève. Formule et code : la phrase « Pour ton inscription, tu devras
            choisir la formule … » selon ce qui est choisi à l'envoi. QR code : une image dans le mail, rien dans le SMS.
          </p>
        </>
      )}
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </Modal>
  )
}

// Mail ou SMS rempli pour l'élève, relu et modifiable avant de partir.
export function Inviter({ ecoleId, eleve, kind, onClose, onFait }) {
  const [lu, setLu] = useState(null)
  const [sujet, setSujet] = useState('')
  const [texte, setTexte] = useState('')
  const [formule, setFormule] = useState('')
  const [code, setCode] = useState('')
  const [erreur, setErreur] = useState('')
  const [envoi, setEnvoi] = useState(false)
  const [essaiFait, setEssaiFait] = useState('')

  useEffect(() => {
    api
      .messageInvitation(ecoleId, eleve.id, kind)
      .then((m) => {
        setLu(m)
        setSujet(m.subject)
        setTexte(m.text)
      })
      .catch((e) => setErreur(e.message))
  }, [ecoleId, eleve.id, kind])

  // La phrase remplace le repère, puis la phrase précédente.
  function choisir(f, c) {
    const avant = phrase(formule, code) || REPERE
    const apres = phrase(f, c) || REPERE
    setTexte((t) => (t.includes(avant) ? t.replace(avant, apres) : t))
    setFormule(f)
    setCode(c)
  }

  async function essai() {
    setErreur('')
    setEssaiFait('')
    try {
      const { to } = await api.essaiInvitation(ecoleId, eleve.id, sujet, texte)
      setEssaiFait(`Essai envoyé à ${to}.`)
    } catch (e) {
      setErreur(e.message)
    }
  }

  async function partir() {
    setErreur('')
    setEnvoi(true)
    try {
      if (kind === 'mail') {
        await api.inviter(ecoleId, eleve.id, sujet, texte)
        onFait('Mail envoyé')
      } else if (surTelephone()) {
        window.location.href = `sms:${lu.to}?body=${encodeURIComponent(texte)}`
        onFait('SMS préparé dans ton téléphone')
      } else {
        await navigator.clipboard?.writeText(texte).catch(() => {})
        onFait(`SMS copié : à envoyer au ${lu.to}`)
      }
    } catch (e) {
      setErreur(e.message)
      setEnvoi(false)
    }
  }

  const nom = `${eleve.first_name} ${eleve.last_name}`
  const bouton = kind === 'mail' ? (envoi ? 'Envoi…' : 'Envoyer') : surTelephone() ? 'Ouvrir dans le téléphone' : 'Copier le SMS'
  return (
    <Modal
      title={`${kind === 'mail' ? 'Mail' : 'SMS'} · ${nom}`}
      onClose={onClose}
      footer={
        <div className="contact__pied">
          <button type="button" className="btn btn--secondary" onClick={onClose}>
            Annuler
          </button>
          <button type="button" className="btn btn--primary" onClick={partir} disabled={!lu || envoi || !formule || !texte.trim()}>
            {bouton}
          </button>
        </div>
      }
    >
      {lu && (
        <>
          <p>
            <span className="muted">À </span>
            {nom}
            {lu.to && <span className="muted"> · {lu.to}</span>}
          </p>
          {kind === 'mail' && (
            <p>
              <span className="muted">De </span>
              {lu.sender}
            </p>
          )}
          <div className="invitation__listes">
            <label className="contact__lab" htmlFor="invitation-formule">
              Formule
              <select id="invitation-formule" className="field-input" value={formule} onChange={(e) => choisir(e.target.value, code)}>
                <option value="">Choisir…</option>
                {lu.formulas.map((f) => (
                  <option key={f} value={f}>
                    {f}
                  </option>
                ))}
              </select>
            </label>
            <label className="contact__lab" htmlFor="invitation-code">
              Code promo
              <select id="invitation-code" className="field-input" value={code} onChange={(e) => choisir(formule, e.target.value)}>
                <option value="">Aucun</option>
                {lu.codes.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {lu.formulas.length === 0 && (
            <p className="muted">Aucune formule : ajoutez-en dans Admin › École › Tarifs, ou dans ⋮ › Mail d'invitation.</p>
          )}
          {kind === 'mail' && (
            <>
              <label className="contact__lab" htmlFor="invitation-objet">
                Objet
              </label>
              <input id="invitation-objet" className="field-input" value={sujet} onChange={(e) => setSujet(e.target.value)} />
            </>
          )}
        </>
      )}
      <label className="contact__lab" htmlFor="invitation-texte">
        Message · modifiable pour cette personne seulement
      </label>
      <textarea
        id="invitation-texte"
        className="field-input contact__message relance__texte"
        value={texte}
        onChange={(e) => setTexte(e.target.value)}
      />
      {kind === 'mail' && (
        <button type="button" className="btn btn--secondary" onClick={essai} disabled={!lu || envoi || !formule}>
          M’envoyer un essai
        </button>
      )}
      {essaiFait && <p className="muted">{essaiFait}</p>}
      <p className="muted">Formule à choisir avant d'envoyer. Le modèle se change dans ⋮ › Mail d'invitation.</p>
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </Modal>
  )
}
