import { forwardRef, useImperativeHandle, useLayoutEffect, useRef } from 'react'

// Un texte modèle où les mots remplis pour chaque personne ({montant}…)
// s'affichent comme les badges des boutons « Insérer » (Seb, 1er décembre
// 2026 : « faut que ce soit les mêmes »). La valeur reste le texte avec ses
// accolades ; un badge s'efface d'un coup, comme une lettre.

const echapper = (t) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')

function versHtml(texte, mots) {
  const motif = new RegExp(`(${Object.keys(mots).map((m) => m.replace(/[{}]/g, '\\$&')).join('|')})`, 'g')
  return texte
    .split(motif)
    .map((morceau) =>
      mots[morceau]
        ? `<span class="relance__mot relance__mot--texte" contenteditable="false" data-mot="${echapper(morceau)}">${echapper(mots[morceau])}</span>`
        : echapper(morceau),
    )
    .join('')
}

// Le DOM du champ redevient du texte : badge -> {mot}, retour à la ligne -> \n.
function versTexte(noeud) {
  let texte = ''
  noeud.childNodes.forEach((n, i) => {
    if (n.nodeType === Node.TEXT_NODE) texte += n.textContent
    else if (n.dataset?.mot) texte += n.dataset.mot
    else if (n.nodeName === 'BR') texte += '\n'
    else {
      // Chrome entoure parfois une nouvelle ligne d'un <div>.
      if (i > 0 && !texte.endsWith('\n')) texte += '\n'
      texte += versTexte(n)
    }
  })
  return texte
}

const TexteAMots = forwardRef(function TexteAMots({ id, value, onChange, onFocus, mots, unLigne, lignes = 4 }, ref) {
  const champ = useRef(null)
  const dernier = useRef(null)
  const plage = useRef(null)

  // Le DOM n'est réécrit que si la valeur vient d'ailleurs (chargement,
  // badge inséré) : pendant la frappe, le curseur ne bouge pas.
  useLayoutEffect(() => {
    if (champ.current && value !== dernier.current) {
      champ.current.innerHTML = versHtml(value, mots)
      dernier.current = value
    }
  }, [value, mots])

  function lire() {
    const texte = versTexte(champ.current)
    const propre = unLigne ? texte.replace(/\n/g, ' ') : texte
    dernier.current = propre
    onChange(propre)
  }

  function garderCurseur() {
    const sel = window.getSelection()
    if (sel?.rangeCount && champ.current?.contains(sel.anchorNode)) plage.current = sel.getRangeAt(0).cloneRange()
  }

  useImperativeHandle(ref, () => ({
    inserer(mot) {
      const el = champ.current
      const badge = document.createElement('span')
      badge.className = 'relance__mot relance__mot--texte'
      badge.contentEditable = 'false'
      badge.dataset.mot = mot
      badge.textContent = mots[mot] ?? mot
      let r = plage.current
      if (!r || !el.contains(r.startContainer)) {
        r = document.createRange()
        r.selectNodeContents(el)
        r.collapse(false)
      }
      r.deleteContents()
      r.insertNode(badge)
      const apres = document.createRange()
      apres.setStartAfter(badge)
      apres.collapse(true)
      const sel = window.getSelection()
      sel.removeAllRanges()
      sel.addRange(apres)
      plage.current = apres.cloneRange()
      el.focus()
      lire()
    },
  }))

  return (
    <div
      id={id}
      ref={champ}
      role="textbox"
      aria-multiline={!unLigne}
      contentEditable
      suppressContentEditableWarning
      className={`field-input relance__editeur${unLigne ? ' relance__editeur--ligne' : ''}`}
      style={unLigne ? undefined : { minHeight: `${lignes * 1.5}em` }}
      onInput={lire}
      onFocus={onFocus}
      onKeyUp={garderCurseur}
      onMouseUp={garderCurseur}
      onTouchEnd={garderCurseur}
      onBlur={garderCurseur}
      onKeyDown={(e) => {
        if (e.key === 'Enter') {
          e.preventDefault()
          if (!unLigne) document.execCommand('insertText', false, '\n')
        }
      }}
      onPaste={(e) => {
        e.preventDefault()
        const texte = e.clipboardData.getData('text/plain')
        document.execCommand('insertText', false, unLigne ? texte.replace(/\s*\n\s*/g, ' ') : texte)
      }}
    />
  )
})

export default TexteAMots
