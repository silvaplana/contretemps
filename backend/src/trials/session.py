"""Inscription à la séance (spec/modules/essai.md §4 bis) : lire la ligne
qu'un élève tape lui-même (« Prénom, Nom, 06 ou mail ») et retrouver, à peu
près, quelqu'un déjà dans les élèves à l'essai.

Liste des prénoms : `first_names.tsv` (prénom en minuscules sans accent,
fréquence par million), tirée de la liste officielle des prénoms publiée sur
data.gouv.fr (via le paquet @socialgouv/match-entities, licence Apache 2.0).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .trials import normalize

EMAIL = re.compile(r"[^\s,;]+@[^\s,;]+\.[^\s,;]+")
PHONE = re.compile(r"\+?\d[\d .\-/]{6,}\d")
# Un prénom en fin de ligne ne l'emporte que s'il est bien plus courant que
# le premier mot (« Thomas Bernard » : Thomas reste le prénom).
SUFFIX_RATIO = 10


@dataclass
class Line:
    first_name: str
    last_name: str
    email: str = ""
    phone: str = ""


@cache
def first_names() -> dict[str, int]:
    rows = (Path(__file__).with_name("first_names.tsv")).read_text(encoding="utf-8").splitlines()
    return {name: int(freq) for name, freq in (row.split("\t") for row in rows if row)}


def _frequency(word: str) -> int:
    """Fréquence d'un mot comme prénom ; 0 s'il n'en est pas un. Un prénom
    composé (« Pierre-Henri ») est un prénom si chaque morceau l'est."""
    names = first_names()
    parts = [p for p in normalize(word).replace("'", "-").split("-") if p]
    if not parts or any(p not in names for p in parts):
        return 0
    return min(names[p] for p in parts)


def _tidy(text: str) -> str:
    """« paul » ou « PAUL » -> « Paul » ; une casse mixte reste telle quelle."""
    text = " ".join(text.split())
    if text == text.lower() or text == text.upper():
        return re.sub(r"[^\W\d_]+", lambda m: m.group(0).capitalize(), text.lower())
    return text


def _shouting(word: str) -> bool:
    letters = [c for c in word if c.isalpha()]
    return len(letters) > 1 and all(c.isupper() for c in letters)


def _split_names(words: list[str]) -> tuple[str, str]:
    if len(words) == 1:
        return words[0], ""
    # Un mot tout en MAJUSCULES est le nom (si tout n'est pas en majuscules).
    caps = [w for w in words if _shouting(w)]
    if caps and len(caps) < len(words):
        return " ".join(w for w in words if not _shouting(w)), " ".join(caps)
    freqs = [_frequency(w) for w in words]
    prefix = 0
    while prefix < len(words) - 1 and freqs[prefix]:
        prefix += 1
    suffix = 0
    while suffix < len(words) - 1 and freqs[len(words) - 1 - suffix]:
        suffix += 1
    if suffix and (not prefix or freqs[-1] > SUFFIX_RATIO * freqs[0]):
        return " ".join(words[-suffix:]), " ".join(words[:-suffix])
    prefix = prefix or 1
    return " ".join(words[:prefix]), " ".join(words[prefix:])


def parse_line(text: str) -> Line:
    """« Paul, Durand, 06 45 78 12 90 », « Dupont Pierre-Henri p@x.fr »…"""
    rest = text or ""
    email = ""
    if m := EMAIL.search(rest):
        email = m.group(0).lower()
        rest = rest[: m.start()] + " " + rest[m.end() :]
    phone = ""
    for m in PHONE.finditer(rest):
        # 8 chiffres et plus : un 06, même mal tapé (Seb, 4 décembre : « Seb Ri 066043332 »).
        if len(re.sub(r"\D", "", m.group(0))) >= 8:
            phone = " ".join(m.group(0).split())
            rest = rest[: m.start()] + " " + rest[m.end() :]
            break
    parts = [p.strip() for p in re.split(r"[,;]", rest) if p.strip()]
    if len(parts) >= 2:
        first, last = parts[0], " ".join(parts[1:])
    else:
        first, last = _split_names(parts[0].split()) if parts else ("", "")
    return Line(first_name=_tidy(first), last_name=_tidy(last), email=email, phone=phone)


def _close(a: str, b: str) -> bool:
    """Au plus une lettre de différence (ajoutée, retirée ou changée)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1 :] == b[i + 1 :] or a[i + 1 :] == b[i:] or a[i:] == b[i + 1 :]


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z]+", normalize(text)) if len(w) > 1]


def same_person(typed: str, known: str) -> bool:
    """Chaque mot du nom connu se retrouve, à une lettre près, dans ce qui a
    été tapé ; ni l'ordre, ni les accents, ni les majuscules ne comptent."""
    typed_words, known_words = _words(typed), _words(known)
    return bool(known_words) and all(any(_close(t, k) for t in typed_words) for k in known_words)
