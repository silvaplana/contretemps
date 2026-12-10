import { useEffect, useState } from 'react'
import * as ecolesApi from '../../api/ecoles.js'
import Icon from '../../components/Icon.jsx'
import { useSaisonConsultee } from '../../api/saison.js'
import AdministrateursTableau from './AdministrateursTableau.jsx'
import * as sessionApi from '../../api/session.js'
import { isOwner, isSuperuser } from '../../data/roles.js'
import SaisonsSection from './SaisonsSection.jsx'
import Tarifs from './Tarifs.jsx'
import SauvegardeEcoleMenu from './SauvegardeEcoleMenu.jsx'
import PersonnalisationSection from './PersonnalisationSection.jsx'
import ConnexionsSection from './ConnexionsSection.jsx'
import UsageVideoSection from './UsageVideoSection.jsx'
import { mots } from '../../api/mots.js'
import { MODULES } from '../../app/modules.js'

// Onglet Admin > École (voir spec/SPEC.md §5.1.1 et §6.1) : nom de l'école
// et code postal, modifiables par tout admin (plus de codes d'accès depuis
// le 2026-10-01, §2.2). Premier sous-onglet, le plus à gauche.
// Le code postal distingue deux écoles qui porteraient le même nom (le
// couple nom + code postal doit être unique, pas le nom seul).
//
// Persisté via api/ecoles.js (voir api/README.md) — avant, `update` ne
// touchait qu'à l'état React local (setEcole), jamais sauvegardé : toute
// modif disparaissait à la fermeture de l'appli (bug signalé, ex. code
// postal). Chaque champ appelle l'API à chaque frappe, comme les autres
// écrans Admin (voir AdminEleves.jsx : EditableText/update) — mais MAJ
// locale immédiate (optimiste), sans attendre la réponse réseau pour
// mettre à jour l'affichage : sur ces champs texte, attendre la réponse
// avant de raffraîchir `ecole` peut faire résoudre les requêtes dans le
// désordre (une frappe rapide envoie plusieurs PUT qui ne reviennent pas
// forcément dans l'ordre d'envoi) et faire revenir l'affichage en
// arrière au milieu de la frappe. La persistance reste garantie : chaque
// requête envoie la valeur complète du champ à cet instant, la dernière
// envoyée finit par gagner côté serveur.
//
// Menu ⋮ dans l'en-tête, à droite du badge de l'utilisateur (demande du
// 2026-09-21, voir SauvegardeEcoleMenu.jsx) : sauvegarder/programmer/
// importer/supprimer les données de l'école, le téléchargement des
// nouvelles inscriptions et, pour un administrateur principal, "Ajouter un
// administrateur" (un seul ⋮ pour tout l'écran).
export default function AdminParametres({
  ecole,
  setEcole,
  choregraphies,
  setChoregraphies,
  cours,
  eleves,
  setEleves,
  activeUser,
  professeurs,
  onSaisonCreee,
  onSaisonSupprimee,
  onMonRoleTresorier,
  modules,
  onModulesChange,
  barre,
}) {
  const [creationAdminOuverte, setCreationAdminOuverte] = useState(false)
  const [coordonneesOuvertes, setCoordonneesOuvertes] = useState(false)
  const [tarifsOuverts, setTarifsOuverts] = useState(false)
  const saisonConsultee = useSaisonConsultee()

  // Réglages de sauvegarde : chargés ici, par la route réservée aux
  // admins (voir api/ecoles.js : obtenir). L'école reçue à la connexion
  // n'a que son nom et son code postal.
  useEffect(() => {
    let annule = false
    ecolesApi
      .obtenir(ecole.id)
      .then((complete) => {
        if (!annule) setEcole((e) => ({ ...e, ...complete }))
      })
      .catch((err) => console.error(err))
    return () => {
      annule = true
    }
  }, [ecole.id, setEcole])

  function update(patch) {
    setEcole((e) => ({ ...e, ...patch }))
    ecolesApi.modifier(ecole.id, patch).catch((err) => console.error(err))
  }

  // SIRET, IBAN : vérifiés par le serveur, enregistrés en quittant le champ
  // (pas à chaque touche, qui serait refusée tant que la saisie n'est pas
  // finie). Lève l'erreur du serveur, affichée sous le champ.
  async function enregistrerVerifie(patch) {
    const complete = await ecolesApi.modifier(ecole.id, patch)
    setEcole((e) => ({
      ...e,
      siret: complete.siret,
      iban: complete.iban,
      emailContact: complete.emailContact,
      emailTresorier: complete.emailTresorier,
    }))
  }

  return (
    <div className="admin-panel admin-panel--ecole">
      <SauvegardeEcoleMenu
        ecole={ecole}
        cours={cours}
        setEleves={setEleves}
        // Le Super User aussi (le serveur l'accepte) : sinon personne ne
        // pouvait ajouter le premier administrateur d'une école neuve.
        onAjouterAdministrateur={isOwner(activeUser) || isSuperuser(activeUser) ? () => setCreationAdminOuverte(true) : null}
      />
      <AccueilEcole ecole={ecole} />

      {/* Premier volet dépliable (demande du 2026-10-15) : nom, code
          postal et coordonnées imprimées sur les documents. */}
      <section className="admin-coordonnees">
        <h3 className="section-label">
          <button
            type="button"
            className="section-label__depliant"
            aria-expanded={coordonneesOuvertes}
            onClick={() => setCoordonneesOuvertes((o) => !o)}
          >
            <Icon name={coordonneesOuvertes ? 'chevronDown' : 'chevronRight'} size={14} />
            Coordonnées
          </button>
        </h3>
        {coordonneesOuvertes && (
          <div className="form-fields">
            <label htmlFor="ecole-param-nom">Nom {mots().deLEcole}</label>
            <input
              id="ecole-param-nom"
              className="field-input"
              value={ecole.nom}
              onChange={(e) => update({ nom: e.target.value })}
            />

            <label htmlFor="ecole-param-cp">Code postal</label>
            <input
              id="ecole-param-cp"
              className="field-input"
              value={ecole.codePostal}
              onChange={(e) => update({ codePostal: e.target.value })}
            />

            {/* Coordonnées (spec §6.1, demande du 2026-10-15) : imprimées sur la
                facture et le dossier d'inscription à la place des valeurs par
                défaut. */}
            <label htmlFor="ecole-param-adresse">Adresse</label>
            <textarea
              id="ecole-param-adresse"
              className="field-input"
              rows={2}
              value={ecole.adresse ?? ''}
              placeholder="Numéro et rue"
              onChange={(e) => update({ adresse: e.target.value })}
            />

            <label htmlFor="ecole-param-ville">Ville</label>
            <input
              id="ecole-param-ville"
              className="field-input"
              value={ecole.ville ?? ''}
              onChange={(e) => update({ ville: e.target.value })}
            />

            <ChampVerifie
              id="ecole-param-siret"
              label="SIRET"
              placeholder="123 456 789 00012"
              valeur={ecole.siret ?? ''}
              afficher={siretLisible}
              enregistrer={(siret) => enregistrerVerifie({ siret })}
            />

            <ChampVerifie
              id="ecole-param-iban"
              label="IBAN"
              placeholder="FR76 3000 6000 0112 3456 7890 189"
              valeur={ecole.iban ?? ''}
              afficher={ibanLisible}
              enregistrer={(iban) => enregistrerVerifie({ iban })}
            />

            <ChampVerifie
              id="ecole-param-email-contact"
              label="Adresse mail de contact"
              placeholder="contact@monecole.fr"
              valeur={ecole.emailContact ?? ''}
              afficher={(v) => v}
              enregistrer={(emailContact) => enregistrerVerifie({ emailContact })}
            />
            <ChampVerifie
              id="ecole-param-email-tresorier"
              label="Adresse mail de la trésorerie"
              placeholder="tresorerie@monecole.fr"
              valeur={ecole.emailTresorier ?? ''}
              afficher={(v) => v}
              enregistrer={(emailTresorier) => enregistrerVerifie({ emailTresorier })}
            />
            <p className="muted">
              Les notes de frais envoyées arrivent à l’adresse de la trésorerie (sinon à chaque trésorier) ; les réponses
              aux mails de l’appli vont à l’adresse de contact.
            </p>
          </div>
        )}
      </section>

      {/* Sections au même niveau, même format de titre (demande du
          2026-09-21) : Saisons (spec §2.6, entre les codes d'accès et les
          administrateurs), Administrateurs (spec §2.4), puis Usage vidéo. */}
      {/* Module Saisons éteint : section cachée (spec/modules/saisons.md §2). */}
      {!modules.some((m) => m.key === 'seasons' && !m.enabled) && (
        <SaisonsSection
          key={activeUser.id}
          ecoleId={ecole.id}
          documents={!modules.some((m) => m.key === 'documents' && !m.enabled)}
          peutOuvrir={isOwner(activeUser) || isSuperuser(activeUser)}
          onSaisonCreee={onSaisonCreee}
          onSaisonSupprimee={onSaisonSupprimee}
        />
      )}

      {/* Tarifs de la saison (spec/core.md §9) : un écran à part. */}
      <section className="admin-tarifs">
        <h3 className="section-label">
          <button type="button" className="section-label__depliant" onClick={() => setTarifsOuverts(true)}>
            <Icon name="chevronRight" size={14} />
            Tarifs
          </button>
        </h3>
      </section>
      {tarifsOuverts && <Tarifs ecoleId={ecole.id} onClose={() => setTarifsOuverts(false)} />}

      <AdministrateursTableau
        ecoleId={ecole.id}
        activeUser={activeUser}
        professeurs={professeurs}
        eleves={eleves}
        creationOuverte={creationAdminOuverte}
        onFermerCreation={() => setCreationAdminOuverte(false)}
        onMonRoleTresorier={onMonRoleTresorier}
      />

      {/* Sections des modules allumés, sous Administrateurs (ex. Alertes,
          spec/modules/alertes.md §2). */}
      {MODULES.filter((m) => m.ecoleSection && !modules.some((x) => x.key === m.key && !x.enabled)).map(
        ({ key, ecoleSection: Section }) => (
          <Section key={key} ecoleId={ecole.id} />
        ),
      )}

      {/* Avant « Usage des ressources & IA » (Seb, 24 octobre) : apparence de
          l'appli, adresse web de l'école et modules (spec §2.7, §5.1.1). */}
      <PersonnalisationSection
        ecole={ecole}
        activeUser={activeUser}
        modules={modules}
        onModulesChange={onModulesChange}
        barre={barre}
      />

      {/* Identifiants des modules (HelloAsso, FFST, Mail, banque ; spec/core.md,
          « Connexions ») : Super User et Administrateur principal. */}
      <ConnexionsSection ecole={ecole} activeUser={activeUser} modules={modules} onModulesChange={onModulesChange} />

      {/* `key` : recalculé quand la saison affichée change (spec §2.6). */}
      <UsageVideoSection key={saisonConsultee?.id ?? 'courante'} ecoleId={ecole.id}
        choregraphies={choregraphies}
        cours={cours}
        setChoregraphies={setChoregraphies}
      />
    </div>
  )
}

// « 12345678900012 » -> « 123 456 789 00012 » (spec §6.1).
function siretLisible(siret) {
  return siret.length === 14 ? `${siret.slice(0, 3)} ${siret.slice(3, 6)} ${siret.slice(6, 9)} ${siret.slice(9)}` : siret
}

// IBAN par groupes de 4.
function ibanLisible(iban) {
  return iban.replace(/(.{4})/g, '$1 ').trim()
}

// Champ vérifié par le serveur (SIRET, IBAN) : saisie libre, enregistrée en
// quittant le champ ; l'erreur éventuelle reste affichée dessous.
function ChampVerifie({ id, label, placeholder, valeur, afficher, enregistrer }) {
  const [saisie, setSaisie] = useState(null) // null : pas en cours de saisie
  const [erreur, setErreur] = useState('')

  async function quitter() {
    if (saisie === null) return
    if (saisie.replace(/\s/g, '').toUpperCase() === valeur) {
      setSaisie(null)
      return
    }
    try {
      await enregistrer(saisie)
      setErreur('')
      setSaisie(null)
    } catch (err) {
      setErreur(err.message)
    }
  }

  return (
    <>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        className="field-input"
        value={saisie ?? afficher(valeur)}
        placeholder={placeholder}
        onChange={(e) => setSaisie(e.target.value)}
        onBlur={quitter}
      />
      {erreur && <p className="login-screen__erreur">{erreur}</p>}
    </>
  )
}


// Mot d'accueil juste après la création de l'école (ChoixEcoleScreen.jsx) :
// où en est le premier administrateur, et inviter à renseigner les
// premières informations de l'école ci-dessous. Fermé par « Compris ».
function AccueilEcole({ ecole }) {
  const [accueil, setAccueil] = useState(() => {
    try {
      const a = JSON.parse(sessionApi.lireEcran('accueil-ecole') || 'null')
      return a && a.ecoleId === ecole?.id ? a : null
    } catch {
      return null
    }
  })
  if (!accueil) return null
  const fermer = () => {
    sessionApi.sauvegarderEcran('accueil-ecole', '')
    setAccueil(null)
  }
  return (
    <div className="accueil-ecole" role="status">
      <p>
        <strong>
          {mots().LEcole} {ecole.nom} est créé{mots().eEcole}.
        </strong>
      </p>
      {accueil.admin && accueil.invite && (
        <p>
          {accueil.admin} en est l’administrateur principal : son invitation est partie à {accueil.email}.
        </p>
      )}
      {accueil.admin && !accueil.invite && (
        <p>
          {accueil.admin} en est l’administrateur principal, mais l’invitation n’est pas partie ({accueil.erreur}) :
          renvoyez-la depuis la liste des administrateurs ci-dessous (Inviter).
        </p>
      )}
      {!accueil.admin && (
        <p>
          Le premier administrateur n’a pas pu être créé ({accueil.erreur}) : menu ⋮ en haut à droite › Ajouter un
          administrateur.
        </p>
      )}
      <p>Renseignez maintenant les premières informations {mots().deLEcole} ci-dessous : adresse, email de contact…</p>
      <button type="button" className="btn btn--primary" onClick={fermer}>
        Compris
      </button>
    </div>
  )
}
