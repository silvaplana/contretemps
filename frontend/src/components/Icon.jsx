// Petite bibliothèque d'icônes en ligne (traits fins, façon Tabler Icons —
// voir spec/SPEC.md section 7 "Charte visuelle"). Pas de dépendance externe :
// juste du SVG inline, un nom suffit à choisir le tracé.
const paths = {
  admin: 'M4 20c0-4 3.5-6 8-6s8 2 8 6 M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z',
  presence: 'M5 5h14v14H5z M9 3v4 M15 3v4 M5 10h14 M9 14l2 2 4-4',
  choregraphie: 'M9 18V5l11-2v13 M9 18a3 3 0 1 1-3-3 3 3 0 0 1 3 3Z M20 16a3 3 0 1 1-3-3 3 3 0 0 1 3 3Z',
  video: 'M4 6h11v12H4z M15 10l5-3v10l-5-3',
  messagerie: 'M4 5h16v11H8l-4 4V5Z',
  profil: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z M4 20c0-4 3.5-6 8-6s8 2 8 6',
  // Bouton "Partager" de Safari (carré, flèche vers le haut) — pour
  // expliquer l'installation sur iPhone (voir InstructionsInstallation.jsx).
  partager: 'M12 3v12 M8 7l4-4 4 4 M6 11H5v9h14v-9h-1',
  // Écran de contrôle (onglet Supervision, Super User seulement).
  supervision: 'M3 5h18v11H3z M8 20h8 M12 16v4 M7 12l3-3 3 2 4-4',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14Z M16 16l5 5',
  // Repères du Financier (Seb, 17/12) : une pièce (document) et une transaction bancaire (banque).
  piece: 'M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z M14 3v5h5 M9 13h6 M9 17h4',
  banque: 'M3 10l9-6 9 6 M5 10v8 M9.5 10v8 M14.5 10v8 M19 10v8 M3 20h18',
  plus: 'M12 5v14 M5 12h14',
  minus: 'M5 12h14',
  // Actions sur un message (messagerie, spec/modules/messagerie-instantanee.md §4.2).
  reply: 'M9 14l-4-4 4-4 M5 10h11a4 4 0 0 1 4 4v4',
  forward: 'M15 14l4-4-4-4 M19 10H8a4 4 0 0 0-4 4v4',
  copy: 'M8 8h12v12H8z M16 8V4H4v12h4',
  paperclip: 'M15 7l-6.5 6.5a1.5 1.5 0 0 0 3 3L18 10a3 3 0 0 0-6-6l-6.5 6.5a4.5 4.5 0 0 0 9 9L21 13',
  trash: 'M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v6 M14 11v6',
  // Archiver (boîte mail, spec/modules/mail.md §5) : une boîte de rangement.
  archive: 'M3 4h18v5H3z M5 9v11h14V9 M10 13h4',
  chevronDown: 'M6 9l6 6 6-6',
  chevronRight: 'M9 6l6 6-6 6',
  chevronLeft: 'M15 6l-6 6 6 6',
  mail: 'M4 6h16v12H4z M4 7l8 6 8-6',
  check: 'M5 12l4 4 10-10',
  // Signalé : les 2 coches se chevauchaient trop, ressemblaient à une
  // seule coche épaisse plutôt qu'à 2 distinctes façon WhatsApp. La coche
  // de devant (complète) est bien séparée de celle de derrière (juste sa
  // pointe visible, décalée à gauche) — même tracé que l'icône "checks"
  // de Tabler Icons.
  checkCheck: 'M7 12l5 5l10 -10 M2 12l5 5m5 -5l5 -5',
  clock: 'M12 12V7 M12 12l4 2 M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z',
  x: 'M6 6l12 12 M18 6L6 18',
  maximize: 'M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5',
  lock: 'M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4',
  play: 'M8 5l11 7-11 7V5Z',
  music: 'M9 18V5l11-2v13 M9 18a3 3 0 1 1-3-3 3 3 0 0 1 3 3Z M20 16a3 3 0 1 1-3-3 3 3 0 0 1 3 3Z',
  users: 'M8 12a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z M17 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z M2 20c0-3.5 3-5.5 6-5.5s6 2 6 5.5 M15 14.5c2.6.2 5 2 5 5.5',
  logout: 'M9 4H5v16h4 M13 8l4 4-4 4 M17 12H9',
  download: 'M12 4v11 M7 10l5 5 5-5 M5 20h14',
  send: 'M4 12l16-8-6 16-3-6-7-2Z',
  edit: 'M4 20h4L18 10l-4-4L4 16v4Z',
  fileCheck: 'M6 3h9l3 3v15H6z M9 12l2 2 4-4',
  // Favoris (Sparring).
  star: 'M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9Z',
  // Micro : dire un nom (Sparring, « Filmer un combat »).
  micro: 'M9 6a3 3 0 0 1 6 0v5a3 3 0 0 1-6 0Z M5 11a7 7 0 0 0 14 0 M12 18v3',
  camera: 'M4 8h2l1.5-2h9L18 8h2a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1Z M12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z',
  folder: 'M4 6h6l2 2h8v11H4z',
  // Image (galerie de photos) : cadre, soleil, relief.
  image: 'M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z M8.5 11a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z M3.5 17l5-4.5 3.5 3 3.5-4 5 5.5',
  // Document (onglet Docs) : page au coin plié, avec des lignes de texte.
  docs: 'M6 3h8l4 4v14H6z M14 3v4h4 M9 12h6 M9 16h6',
  // Journal (onglet Actus, spec/modules/actualites.md §2).
  news: 'M4 5h13v14H6a2 2 0 0 1-2-2Z M17 9h3v8a2 2 0 0 1-2 2 M8 9h5 M8 13h5',
  // Logos au choix d'un blog (module Publications, §12.3).
  books: 'M4 4h4v16H4z M10 4h4v16h-4z M16 5l3.5-1 3 15.5-3.5 1z',
  cap: 'M2 9l10-5 10 5-10 5z M6 11.5V16c3 3 9 3 12 0v-4.5',
  cup: 'M7 4h10v5a5 5 0 0 1-10 0z M7 6H4a3 3 0 0 0 3 4 M17 6h3a3 3 0 0 1-3 4 M12 14v4 M8 20h8',
  // Calculatrice (comptage d'heures, voir AdminProfesseurs.jsx) : boîtier +
  // écran + 6 touches (touches en "h.01" pour dessiner de simples points,
  // le bout de trait rond fait le reste).
  calculator:
    'M6 3h12v18H6z M9 7h6 M9 12h.01 M12 12h.01 M15 12h.01 M9 16h.01 M12 16h.01 M15 16h.01',
  // Voir un mot de passe/code en clair (LoginScreen) : œil, et œil barré
  // pour l'état "affiché" (même œil + une diagonale).
  eye: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z',
  eyeOff:
    'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z M4 4l16 16',
  // "i" d'information dans un cercle (voir ProfilContactScreen.jsx) — le
  // point du "i" est un trait de longueur nulle (même trick que le
  // point-virgule des touches de "calculator" ci-dessus) : le bout de
  // trait rond en fait un point plein malgré `fill="none"`.
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z M12 11v5 M12 7.5h.01',
}

// Icônes faites de points pleins plutôt que d'un tracé (menu "3 points").
// Chaque icône est une liste de coordonnées x,y (une paire par point) — pas
// forcément 3 points, voir "grip" ci-dessous (6 points, 2 colonnes).
const dotIcons = {
  moreVertical: [12, 5, 12, 12, 12, 19],
  // "Autres moyens d'envoi" (mail/WhatsApp, voir ConversationThreadScreen.jsx)
  // — même idée que moreVertical, juste à l'horizontale.
  moreHorizontal: [5, 12, 12, 12, 19, 12],
  // Poignée de glisser-déposer (réordonner une liste, voir AdminCours.jsx)
  // — 2 colonnes de 3 points, le classique "⠿".
  grip: [9, 6, 9, 12, 9, 18, 15, 6, 15, 12, 15, 18],
}

export default function Icon({ name, size = 20, className = '', strokeWidth = 1.8 }) {
  const dots = dotIcons[name]
  if (dots) {
    return (
      <svg
        viewBox="0 0 24 24"
        width={size}
        height={size}
        fill="currentColor"
        className={`icon icon--${name} ${className}`}
        aria-hidden="true"
      >
        {dots
          .filter((_, i) => i % 2 === 0)
          .map((cx, i) => (
            <circle key={i} cx={cx} cy={dots[i * 2 + 1]} r="1.8" />
          ))}
      </svg>
    )
  }

  const d = paths[name]
  if (!d) return null
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`icon icon--${name} ${className}`}
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  )
}
