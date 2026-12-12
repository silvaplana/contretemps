import { useEffect, useRef, useState } from 'react'
import Icon from '../../components/Icon.jsx'
import { enEuros } from '../../utils/euros.js'
import * as api from './api.js'
import './alerts.css'

// Admin › École › Alertes (spec/modules/alertes.md §2, maquette
// https://claude.ai/artifact/DYCRiLH4qrjN1NrzNPEDaV) : un thème par ligne,
// un administrateur par colonne ; la case ouvre Mail / Bandeau appli / Notification.
const CANAUX = ['mail', 'app', 'push']
const LIBELLE = { mail: 'Mail', app: 'Bandeau appli', push: 'Notification' }
const ANNULER_MS = 10000
const MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']

// Prénom seul ; « Prénom N. » quand deux administrateurs ont le même prénom.
function nomCourt(admin, admins) {
  const memes = admins.filter((a) => a.first_name === admin.first_name).length > 1
  return memes && admin.last_name ? `${admin.first_name} ${admin.last_name[0]}.` : admin.first_name
}

// « 15 déc. 9 h » / « 15 déc. 9 h 30 ».
function quand(dueAt) {
  const [jour, heure] = dueAt.split('T')
  const [, m, d] = jour.split('-').map(Number)
  const [h, mi] = heure.split(':')
  return `${d} ${MOIS[m - 1]} ${Number(h)} h${mi === '00' ? '' : ` ${mi}`}`
}

function demain() {
  const d = new Date()
  d.setDate(d.getDate() + 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export default function Alertes({ ecoleId }) {
  const [ouvert, setOuvert] = useState(false)
  const [donnees, setDonnees] = useState(null)
  const [erreur, setErreur] = useState(null)
  // { topic, adminId } : la case ouverte ; { nouvelle } : « + Ajouter une alerte ».
  const [feuille, setFeuille] = useState(null)
  const [toast, setToast] = useState(null)
  // « + Ajouter une alerte » : la description avec ses mots (§2.2) remplace le tableau.
  const [decrire, setDecrire] = useState(false)
  const minuteur = useRef(null)
  // Thèmes supprimés mais pas encore effacés (Annuler 10 s).
  const [caches, setCaches] = useState([])

  function recharger() {
    return api
      .tableau(ecoleId)
      .then(setDonnees)
      .catch((err) => setErreur(err.message))
  }

  useEffect(() => {
    if (ouvert) recharger()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ouvert, ecoleId])

  useEffect(() => () => clearTimeout(minuteur.current), [])

  function montrerToast(texte, annuler, apres) {
    clearTimeout(minuteur.current)
    setToast({ texte, annuler })
    minuteur.current = setTimeout(() => {
      setToast(null)
      apres?.()
    }, ANNULER_MS)
  }

  const canaux = (topic, adminId) => donnees?.choices[topic]?.[adminId] ?? []
  const peutRegler = (adminId) => donnees?.manages_all || donnees?.me === adminId

  async function appliquer(topic, adminId, liste) {
    const { channels } = await api.choisir(ecoleId, topic, adminId, liste)
    setDonnees((d) => {
      const ligne = { ...(d.choices[topic] ?? {}), [adminId]: channels }
      return { ...d, choices: { ...d.choices, [topic]: ligne } }
    })
  }

  async function basculer(topic, admin, canal) {
    setErreur(null)
    const avant = canaux(topic, admin.id)
    const allume = !avant.includes(canal)
    const apres = allume ? [...avant, canal] : avant.filter((c) => c !== canal)
    try {
      await appliquer(topic, admin.id, apres)
      const theme = donnees.topics.find((t) => t.key === topic)
      montrerToast(`${theme.label} : ${LIBELLE[canal]} ${allume ? 'allumé' : 'éteint'} pour ${admin.first_name}`, () =>
        appliquer(topic, admin.id, avant),
      )
    } catch (err) {
      setErreur(err.message)
    }
  }

  async function validerRegle(regle) {
    const { id } = await api.ajouterRegle(ecoleId, regle)
    setDecrire(false)
    await recharger()
    montrerToast(`Alerte ajoutée : ${regle.title}`, async () => {
      await api.supprimerRegle(ecoleId, id)
      await recharger()
    })
  }

  async function ajouter(nouvelle) {
    setErreur(null)
    try {
      const { id } = await api.ajouter(
        ecoleId,
        nouvelle.title,
        `${nouvelle.date}T${nouvelle.heure}`,
        nouvelle.channels,
        nouvelle.urgent,
      )
      setFeuille(null)
      await recharger()
      montrerToast(`Alerte ajoutée : ${nouvelle.title.trim()}`, async () => {
        await api.supprimer(ecoleId, id)
        await recharger()
      })
    } catch (err) {
      setErreur(err.message)
    }
  }

  // Supprimer : la ligne disparaît tout de suite, l'effacement attend 10 s.
  function supprimer(theme) {
    setFeuille(null)
    setCaches((c) => [...c, theme.key])
    montrerToast(
      `Alerte supprimée : ${theme.label}`,
      () => setCaches((c) => c.filter((k) => k !== theme.key)),
      () =>
        (theme.rule ? api.supprimerRegle(ecoleId, theme.rule.id) : api.supprimer(ecoleId, theme.reminder.id))
          .then(recharger)
          .catch((err) => setErreur(err.message)),
    )
  }

  const themes = (donnees?.topics ?? []).filter((t) => !caches.includes(t.key))
  const admins = donnees?.admins ?? []
  const caseOuverte = feuille?.topic && {
    theme: themes.find((t) => t.key === feuille.topic),
    admin: admins.find((a) => a.id === feuille.adminId),
  }

  return (
    <section className="alertes">
      <h3 className="section-label">
        <button type="button" className="section-label__depliant" aria-expanded={ouvert} onClick={() => setOuvert((o) => !o)}>
          <Icon name={ouvert ? 'chevronDown' : 'chevronRight'} size={14} />
          Alertes
        </button>
      </h3>
      {ouvert && decrire && (
        <Decrire
          ecoleId={ecoleId}
          onRetour={() => setDecrire(false)}
          onValider={validerRegle}
          onUneFois={() => {
            setDecrire(false)
            setFeuille({ nouvelle: { title: '', date: demain(), heure: '09:00', channels: ['app', 'push'], urgent: false } })
          }}
        />
      )}
      {ouvert && !decrire && (
        <>
          {erreur && <p className="admin-panel__erreur">{erreur}</p>}
          <p className="alertes__aide">Touchez une case pour choisir : mail, bandeau appli, notification.</p>
          {donnees && (
            <div className="alertes__grille">
              <table>
                <thead>
                  <tr>
                    <th />
                    {admins.map((a) => (
                      <th key={a.id}>{nomCourt(a, admins)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {themes.map((t) => (
                    <tr key={t.key}>
                      <td>
                        {t.label}
                        {t.reminder && <small>{quand(t.reminder.due_at)}</small>}
                        {t.urgent && <small className="alertes__niveau-rouge">Alerte</small>}
                      </td>
                      {admins.map((a) => {
                        const liste = canaux(t.key, a.id)
                        return (
                          <td key={a.id}>
                            {/* Les mêmes pastilles que la colonne Groupes d'Administrateurs (Seb, 10/12). */}
                            <button
                              type="button"
                              className="admin-groupes__case alertes__case"
                              aria-label={`${t.label}, ${a.first_name} ${a.last_name}`}
                              onClick={() => setFeuille({ topic: t.key, adminId: a.id })}
                            >
                              {CANAUX.filter((c) => liste.includes(c)).map((c) => (
                                <span key={c} className="admin-groupes__pastille">
                                  {LIBELLE[c]}
                                </span>
                              ))}
                              {!liste.length && <span className="admin-groupes__choisir">Choisir…</span>}
                            </button>
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <button
            type="button"
            className="alertes__plus"
            onClick={() => setDecrire(true)}
          >
            + Ajouter une alerte
          </button>

          {caseOuverte?.theme && caseOuverte?.admin && (
            <Feuille onClose={() => setFeuille(null)}>
              <h3>
                {caseOuverte.theme.label} · {caseOuverte.admin.first_name} {caseOuverte.admin.last_name}
              </h3>
              <p>{caseOuverte.theme.reminder ? quand(caseOuverte.theme.reminder.due_at) : caseOuverte.theme.when}</p>
              <Touches
                allumees={canaux(caseOuverte.theme.key, caseOuverte.admin.id)}
                sansPush={!caseOuverte.admin.push}
                lectureSeule={!peutRegler(caseOuverte.admin.id)}
                onToucher={(c) => basculer(caseOuverte.theme.key, caseOuverte.admin, c)}
              />
              <p className="alertes__note">
                {!peutRegler(caseOuverte.admin.id)
                    ? `Seul ${caseOuverte.admin.first_name} ou l’administrateur principal règle cette case.`
                    : ''}
              </p>
              {(caseOuverte.theme.reminder || caseOuverte.theme.rule) && (
                <button type="button" className="alertes__supprimer" onClick={() => supprimer(caseOuverte.theme)}>
                  Supprimer l’alerte
                </button>
              )}
            </Feuille>
          )}

          {feuille?.nouvelle && (
            <Feuille onClose={() => setFeuille(null)}>
              <NouvelleAlerte
                valeur={feuille.nouvelle}
                moi={admins.find((a) => a.id === donnees?.me)}
                onChange={(nouvelle) => setFeuille({ nouvelle })}
                onAjouter={() => ajouter(feuille.nouvelle)}
              />
            </Feuille>
          )}

          {toast && (
            // Feuille ouverte : en haut, pour ne pas cacher ses touches.
            <div className="admin-groupes__toast" role="status" style={feuille ? { top: 12, bottom: 'auto' } : undefined}>
              <span>{toast.texte}</span>
              {toast.annuler && (
                <button
                  type="button"
                  onClick={async () => {
                    const annuler = toast.annuler
                    clearTimeout(minuteur.current)
                    setToast(null)
                    try {
                      await annuler()
                    } catch (err) {
                      setErreur(err.message)
                    }
                  }}
                >
                  Annuler
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  )
}

// Feuille du bas de l'écran ; toucher à côté referme.
function Feuille({ onClose, children }) {
  return (
    <div className="alertes__fond" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="alertes__feuille" role="dialog">
        {children}
      </div>
    </div>
  )
}

// De simples coches (Seb, 12 décembre : pas de grosses touches).
function Touches({ allumees, sansPush, lectureSeule, onToucher }) {
  return (
    <div className="alertes__coches">
      {CANAUX.map((c) => {
        const sansNotif = c === 'push' && sansPush
        return (
          <label key={c} className="alertes__coche">
            <input
              type="checkbox"
              checked={allumees.includes(c)}
              disabled={lectureSeule || sansNotif}
              onChange={() => onToucher(c)}
            />
            <span>
              {LIBELLE[c]}
              {sansNotif && <small>pas activée sur son téléphone</small>}
            </span>
          </label>
        )
      })}
    </div>
  )
}

function NouvelleAlerte({ valeur, moi, onChange, onAjouter }) {
  const changer = (champ) => (e) => onChange({ ...valeur, [champ]: e.target.value })
  const basculer = (c) =>
    onChange({
      ...valeur,
      channels: valeur.channels.includes(c) ? valeur.channels.filter((x) => x !== c) : [...valeur.channels, c],
    })
  const pret = valeur.title.trim() && valeur.date && valeur.heure
  return (
    <>
      <h3>Nouvelle alerte</h3>
      <p>Tous les administrateurs la voient ; chacun choisit comment être prévenu.</p>
      <div className="alertes__champs">
        <label>
          Quoi
          <input autoFocus value={valeur.title} maxLength={200} placeholder="Ex. : payer la licence FFST" onChange={changer('title')} />
        </label>
        <div className="alertes__deux">
          <label>
            Jour
            <input type="date" value={valeur.date} onChange={changer('date')} />
          </label>
          <label>
            Heure
            <input type="time" value={valeur.heure} onChange={changer('heure')} />
          </label>
        </div>
      </div>
      {/* Deux niveaux (Seb, 12 décembre) : Info = bandeau jaune, Alerte = rouge. */}
      <div className="alertes__coches alertes__coches--ligne" role="radiogroup" aria-label="Niveau">
        {[
          [false, 'Info (jaune)'],
          [true, 'Alerte (rouge)'],
        ].map(([urgent, libelle]) => (
          <label key={libelle} className="alertes__coche">
            <input
              type="radio"
              name="niveau"
              checked={valeur.urgent === urgent}
              onChange={() => onChange({ ...valeur, urgent })}
            />
            <span>{libelle}</span>
          </label>
        ))}
      </div>
      <Touches allumees={valeur.channels} sansPush={moi ? !moi.push : false} onToucher={basculer} />
      <button type="button" className="alertes__ajouter" disabled={!pret} onClick={onAjouter}>
        Ajouter
      </button>
    </>
  )
}

const JOURS = ['dimanche', 'lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi']
const MOIS_LONGS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']

// « samedi 6 février 2027, 9 h ».
function jourLong({ date, heure }) {
  const [a, m, j] = date.split('-').map(Number)
  const [h, mi] = heure.split(':')
  const jour = JOURS[new Date(a, m - 1, j).getDay()]
  return `${jour} ${j} ${MOIS_LONGS[m - 1]} ${a}, ${Number(h)} h${mi === '00' ? '' : ` ${mi}`}`
}

// « + Ajouter une alerte » (spec §2.2, maquette https://claude.ai/artifact/MNVVDq25b34SBzkz44yHS6) :
// on décrit ce qu'on veut, l'appli répond ce qu'elle a compris (avec le coût de
// la demande), on corrige en répondant ou on valide. Validée, sa formule est
// rejouée chaque jour sans nouveau coût.
function Decrire({ ecoleId, onRetour, onValider, onUneFois }) {
  const [echanges, setEchanges] = useState([]) // [{ role, text, reponse? }]
  const [saisie, setSaisie] = useState('')
  const [occupe, setOccupe] = useState(false)
  const [erreur, setErreur] = useState(null)
  const [urgent, setUrgent] = useState(false)
  const [formule, setFormule] = useState(false)
  const derniere = [...echanges].reverse().find((e) => e.reponse)?.reponse

  async function envoyer() {
    const texte = saisie.trim()
    if (!texte || occupe) return
    const suite = [...echanges, { role: 'user', text: texte }]
    setEchanges(suite)
    setSaisie('')
    setErreur(null)
    setOccupe(true)
    try {
      const reponse = await api.comprendre(
        ecoleId,
        suite.map(({ role, text }) => ({ role, text })),
      )
      setEchanges([...suite, { role: 'assistant', text: reponse.understood, reponse }])
      setFormule(false)
    } catch (err) {
      setErreur(err.message)
      setEchanges(echanges)
      setSaisie(texte)
    } finally {
      setOccupe(false)
    }
  }

  async function valider() {
    setErreur(null)
    setOccupe(true)
    try {
      await onValider({
        title: derniere.title,
        description: echanges.filter((e) => e.role === 'user').map((e) => e.text).join('\n'),
        understood: derniere.understood,
        code: derniere.code,
        urgent,
        channels: ['app', 'push'],
      })
    } catch (err) {
      setErreur(err.message)
      setOccupe(false)
    }
  }

  return (
    <div className="alertes__decrire">
      <button type="button" className="btn btn--link nf-retour" onClick={onRetour}>
        ← Alertes
      </button>
      <h3>Nouvelle alerte</h3>
      {!echanges.length && <p className="alertes__aide">Décrivez quand prévenir, et de quoi.</p>}
      {echanges.map((e, i) =>
        e.role === 'user' ? (
          <p key={i} className="alertes__bulle alertes__bulle--moi">
            {e.text}
          </p>
        ) : (
          <div key={i} className="alertes__bulle alertes__bulle--appli">
            <b>J’ai compris :</b>
            <p>{e.text}</p>
            {e.reponse.next.length > 0 && (
              <ul>
                {e.reponse.next.map((n, k) => (
                  <li key={k}>
                    {k === 0 ? 'Prochaine' : 'Puis'} : {jourLong(n)} · {n.texte}
                  </li>
                ))}
              </ul>
            )}
            {e.reponse.code && !e.reponse.next.length && <p>Rien de prévu dans l’année qui vient.</p>}
            <small>Coût de cette demande : {enEuros(e.reponse.cost_usd)}</small>
            {e.reponse === derniere && e.reponse.code && (
              <>
                <button type="button" className="alertes__lien" onClick={() => setFormule((f) => !f)}>
                  {formule ? 'Cacher la formule' : 'Voir la formule'}
                </button>
                {formule && <pre className="alertes__formule">{e.reponse.code}</pre>}
              </>
            )}
          </div>
        ),
      )}
      {occupe && <p className="alertes__aide">L’appli lit votre demande…</p>}
      {erreur && <p className="admin-panel__erreur">{erreur}</p>}
      <textarea
        className="field-input alertes__texte"
        rows={derniere ? 2 : 4}
        value={saisie}
        disabled={occupe}
        placeholder={derniere ? 'Pas tout à fait ? Répondez ici.' : 'Ex. : avertis-moi 2 semaines avant les vacances scolaires'}
        onChange={(e) => setSaisie(e.target.value)}
      />
      {!derniere && (
        <p className="alertes__aide">
          Ex. : « Le 1er de chaque mois à 9 h, rappelle les factures à saisir » · « 2 semaines avant les vacances
          scolaires ».
        </p>
      )}
      {derniere ? (
        <>
          <button type="button" className="alertes__second" disabled={occupe || !saisie.trim()} onClick={envoyer}>
            Corriger
          </button>
          {derniere.code && (
            <>
              <div className="alertes__coches alertes__coches--ligne" role="radiogroup" aria-label="Niveau">
                {[
                  [false, 'Info (jaune)'],
                  [true, 'Alerte (rouge)'],
                ].map(([valeur, libelle]) => (
                  <label key={libelle} className="alertes__coche">
                    <input type="radio" name="niveau-regle" checked={urgent === valeur} onChange={() => setUrgent(valeur)} />
                    <span>{libelle}</span>
                  </label>
                ))}
              </div>
              <button type="button" className="alertes__ajouter" disabled={occupe} onClick={valider}>
                Valider
              </button>
            </>
          )}
        </>
      ) : (
        <>
          <button type="button" className="alertes__ajouter" disabled={occupe || !saisie.trim()} onClick={envoyer}>
            Envoyer
          </button>
          <button type="button" className="alertes__lien" onClick={onUneFois}>
            Ou une seule fois, à un jour et une heure
          </button>
        </>
      )}
    </div>
  )
}
