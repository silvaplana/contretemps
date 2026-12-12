"""Les vacances scolaires de France métropolitaine, données aux formules des
alertes décrites (spec/modules/alertes.md §2.2), et la zone d'une école
d'après son code postal.

Dates : calendriers scolaires officiels 2026-2027 et 2027-2028 (arrêtés du
ministère de l'Éducation nationale) ; `debut` = premier jour de vacances
(le samedi), `reprise` = jour de reprise des cours. À compléter chaque année
quand le calendrier suivant paraît."""

ACADEMIES = {
    "Aix-Marseille": ("B", "04 05 13 84"),
    "Amiens": ("B", "02 60 80"),
    "Besançon": ("A", "25 39 70 90"),
    "Bordeaux": ("A", "24 33 40 47 64"),
    "Clermont-Ferrand": ("A", "03 15 43 63"),
    "Créteil": ("C", "77 93 94"),
    "Dijon": ("A", "21 58 71 89"),
    "Grenoble": ("A", "07 26 38 73 74"),
    "Lille": ("B", "59 62"),
    "Limoges": ("A", "19 23 87"),
    "Lyon": ("A", "01 42 69"),
    "Montpellier": ("C", "11 30 34 48 66"),
    "Nancy-Metz": ("B", "54 55 57 88"),
    "Nantes": ("B", "44 49 53 72 85"),
    "Nice": ("B", "06 83"),
    "Normandie": ("B", "14 27 50 61 76"),
    "Orléans-Tours": ("B", "18 28 36 37 41 45"),
    "Paris": ("C", "75"),
    "Poitiers": ("A", "16 17 79 86"),
    "Reims": ("B", "08 10 51 52"),
    "Rennes": ("B", "22 29 35 56"),
    "Strasbourg": ("B", "67 68"),
    "Toulouse": ("C", "09 12 31 32 46 65 81 82"),
    "Versailles": ("C", "78 91 92 95"),
}

# (nom, zones, premier jour, reprise ; None = pas encore publiée)
HOLIDAYS = [
    ("Vacances de la Toussaint", "ABC", "2026-10-17", "2026-11-02"),
    ("Vacances de Noël", "ABC", "2026-12-19", "2027-01-04"),
    ("Vacances d'hiver", "C", "2027-02-06", "2027-02-22"),
    ("Vacances d'hiver", "A", "2027-02-13", "2027-03-01"),
    ("Vacances d'hiver", "B", "2027-02-20", "2027-03-08"),
    ("Vacances de printemps", "C", "2027-04-03", "2027-04-19"),
    ("Vacances de printemps", "A", "2027-04-10", "2027-04-26"),
    ("Vacances de printemps", "B", "2027-04-17", "2027-05-03"),
    ("Vacances d'été", "ABC", "2027-07-03", "2027-09-02"),
    ("Vacances de la Toussaint", "ABC", "2027-10-23", "2027-11-08"),
    ("Vacances de Noël", "ABC", "2027-12-18", "2028-01-03"),
    ("Vacances d'hiver", "B", "2028-02-05", "2028-02-21"),
    ("Vacances d'hiver", "C", "2028-02-12", "2028-02-28"),
    ("Vacances d'hiver", "A", "2028-02-19", "2028-03-06"),
    ("Vacances de printemps", "B", "2028-04-08", "2028-04-24"),
    ("Vacances de printemps", "C", "2028-04-15", "2028-05-02"),
    ("Vacances de printemps", "A", "2028-04-22", "2028-05-09"),
    ("Vacances d'été", "ABC", "2028-07-04", None),  # rentrée 2028 pas encore publiée
]


def academy(postal_code: str | None) -> tuple[str, str] | None:
    """(académie, zone) d'après les deux premiers chiffres du code postal ;
    None hors métropole (Corse et outre-mer ont leur propre calendrier)."""
    dept = (postal_code or "").strip()[:2]
    for name, (zone, depts) in ACADEMIES.items():
        if dept in depts.split():
            return name, zone
    return None


def holidays() -> list[dict]:
    """Une entrée par vacances et par zone."""
    return [
        {"nom": name, "zone": zone, "debut": start, "reprise": back}
        for name, zones, start, back in HOLIDAYS
        for zone in zones
    ]
