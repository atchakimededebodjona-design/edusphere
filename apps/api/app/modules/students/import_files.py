"""Lecture des listes d'élèves (CSV, Excel) telles que les écoles les ont déjà.

2026-12-02 — chaque école a sa manière d'immatriculer : l'en-tête de la colonne, le format du numéro
et la mise en page du fichier varient. Ce module reconnaît les colonnes par leur en-tête et rend le
matricule tel que l'école le voit dans son fichier (zéros de tête compris). Il n'invente et ne
reformate jamais un numéro : un numéro qu'Excel a déjà abîmé est signalé, pas deviné.

Aucun accès à la base ici : voir service.py::import_students pour les règles de doublons."""

import csv
import io
import re
import unicodedata
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

REQUIRED_FIELDS = ("matricule", "last_name", "first_name", "date_of_birth", "sex")
FIELD_LABELS = {
    "matricule": "matricule",
    "last_name": "nom",
    "first_name": "prénom",
    "date_of_birth": "date de naissance",
    "sex": "sexe",
    "place_of_birth": "lieu de naissance",
    "address": "adresse",
}

# En-têtes reconnus, APRÈS normalize_header (sans accents ni ponctuation, « N° » -> « numero »).
_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "last_name": ("last name", "nom", "noms", "nom de famille", "nom eleve", "nom de l eleve", "surname", "family name"),
    "first_name": ("first name", "prenom", "prenoms", "prenom s", "prenom eleve", "prenom de l eleve", "given name"),
    "date_of_birth": (
        "date of birth", "date de naissance", "date naissance", "date naiss", "date de naiss", "ne le", "nee le",
        "ne e le", "naissance", "ddn", "dob", "birth date",
    ),
    "sex": ("sex", "sexe", "genre", "gender"),
    "place_of_birth": ("place of birth", "lieu de naissance", "lieu naissance", "lieu naiss", "lieu de naiss", "ne a", "nee a", "ne e a"),
    "address": ("address", "adresse", "domicile", "quartier", "residence"),
}
_COMBINED_NAME_HEADERS = {
    "nom et prenom", "nom et prenoms", "noms et prenoms", "noms et prenom", "nom prenom", "nom prenoms",
    "noms prenoms", "nom et prenom s", "nom s et prenom s", "nom complet", "full name",
}

# Autres appellations du numéro de l'élève. Un en-tête contenant « matricule » est reconnu sans liste.
_STUDENT_NUMBER_HEADERS = {
    "identifiant", "identifiant eleve", "id eleve", "code eleve", "reference eleve", "numero eleve",
    "numero de l eleve", "numero inscription", "numero d inscription", "numero dossier", "numero de dossier",
    "numero identification", "numero d identification", "student id", "student number", "admission number",
    "registration number",
}
# « N° » seul est le plus souvent un numéro d'ordre : accepté seulement si les valeurs n'en sont pas un.
_AMBIGUOUS_NUMBER_HEADERS = {"numero", "id", "code", "reference", "ref"}
_OTHER_PERSON_WORDS = {"pere", "mere", "parent", "parents", "tuteur", "tutrice", "enseignant", "professeur", "ordre"}

_HEADER_SEARCH_ROWS = 20
_CSV_DELIMITERS = (",", ";", "\t", "|")
_INVISIBLE = re.compile("[\u200b-\u200f\u2060\ufeff]")
_SCIENTIFIC = re.compile(r"^\d+([.,]\d+)?E\+\d+$", re.IGNORECASE)
_EXCEL_ERRORS = {"#N/A", "#REF!", "#NAME?", "#VALUE!", "#DIV/0!", "#NULL!", "#NUM!"}
_FORMAT_TOKEN = re.compile(r'"([^"]*)"|\\(.)|\[[^\]]*\]|([0#])|(.)')

Cell = tuple[Any, str | None]  # (valeur, format d'affichage Excel)
Row = tuple[int, list[Cell]]  # (numéro de ligne réel dans le fichier, cellules) — lignes vides exclues


class ImportFileError(ValueError):
    """Fichier illisible ou inexploitable — message destiné à l'utilisateur."""


@dataclass(frozen=True)
class ImportFile:
    """Tableau trouvé dans le fichier."""

    header_row: int
    headers: dict[int, str]  # position de la colonne -> en-tête lisible
    columns: dict[str, int]  # champ EduLinkage -> position de la colonne
    rows: list[Row]
    order_number_header: str | None  # « N° » écarté parce que c'est un numéro d'ordre

    def cell(self, cells: list[Cell], field: str) -> Cell:
        index = self.columns.get(field)
        return cells[index] if index is not None and index < len(cells) else (None, None)


def clean_text(value: object) -> str:
    """Texte sans espaces superflus (insécables compris) ni caractères invisibles. Casse conservée."""
    if value is None:
        return ""
    return " ".join(_INVISIBLE.sub("", unicodedata.normalize("NFC", str(value))).split())


def comparison_key(value: str) -> str:
    """Clé de comparaison : « el-001 » = « EL-001 », « Béa » = « BEA »."""
    decomposed = unicodedata.normalize("NFKD", clean_text(value))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def normalize_header(value: object) -> str:
    text = re.sub(r"(?i)\bn\s*[°º]|№", " numero ", clean_text(value))
    words = re.sub(r"[^a-z0-9]+", " ", comparison_key(text)).split()
    synonyms = {"no": "numero", "num": "numero", "nr": "numero", "n": "numero",
                "mle": "matricule", "mat": "matricule", "matr": "matricule", "matricules": "matricule"}
    return " ".join(synonyms.get(word, word) for word in words)


# --- Matricule -----------------------------------------------------------------------------------
def _apply_number_format(value: int, number_format: str) -> str:
    """Nombre tel qu'Excel l'affiche, pour les formats qui servent à numéroter : `00000`,
    `"EL-"0000`, `00-0000`. Tout autre format (Standard, milliers, décimales) : le nombre seul."""
    parts: list[tuple[str, bool]] = []  # (texte littéral ou 0/#, est-ce un chiffre)
    for match in _FORMAT_TOKEN.finditer(number_format.split(";")[0]):
        quoted, escaped, digit, other = match.groups()
        if digit:
            parts.append((digit, True))
        elif quoted is not None or escaped is not None:
            parts.append((quoted if quoted is not None else escaped, False))
        elif other is not None:
            if other not in " -/()":
                return str(value)
            parts.append((other, False))
    slots = [i for i, (_, is_digit) in enumerate(parts) if is_digit]
    if value < 0 or not slots:
        return str(value)

    digits = list(str(value))
    rendered = {i: parts[i][0] for i in range(len(parts)) if i not in slots}
    for slot in reversed(slots):
        rendered[slot] = digits.pop() if digits else ("0" if parts[slot][0] == "0" else "")
    rendered[slots[0]] = "".join(digits) + rendered[slots[0]]
    return "".join(rendered[i] for i in range(len(parts)))


def matricule_text(cell: Cell) -> str:
    """Le matricule tel que l'école le voit dans son fichier. Lève ImportFileError si Excel l'a
    déjà transformé (date, nombre abrégé ou arrondi) : le vrai numéro n'est alors plus dans le fichier."""
    value, number_format = cell
    if isinstance(value, (datetime, date, time)):
        raise ImportFileError(
            "Excel a transformé ce matricule en date : mettez la colonne au format Texte et ressaisissez-le."
        )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if abs(value) >= 1e15:
            raise ImportFileError(
                "Excel a arrondi ce matricule trop long : mettez la colonne au format Texte et ressaisissez-le."
            )
        if value == int(value):
            return clean_text(_apply_number_format(int(value), number_format or ""))
    text = clean_text(value).lstrip("'")  # apostrophe Excel « à garder en texte »
    if text in _EXCEL_ERRORS:
        raise ImportFileError(f"La formule Excel de ce matricule est en erreur ({text}).")
    if _SCIENTIFIC.match(text):
        raise ImportFileError(
            f"Excel a abrégé ce matricule ({text}) : mettez la colonne au format Texte avant d'enregistrer le fichier."
        )
    return text


def _is_order_number(rows: list[Row], index: int) -> bool:
    """1, 2, 3… dans l'ordre des lignes : un numéro d'ordre, qui recommence dans chaque classe."""
    values = [clean_text(cells[index][0]) for _, cells in rows if index < len(cells)]
    numbers = [value.removesuffix(".0").rstrip(".)") for value in values if value]
    return bool(numbers) and numbers[0].lstrip("0") in ("", "1") and all(
        number.isdecimal() and int(number) == int(numbers[0]) + offset for offset, number in enumerate(numbers)
    )


def _matricule_rank(header: str) -> int | None:
    words = set(header.split())
    if not words or words & _OTHER_PERSON_WORDS:
        return None
    if header in ("matricule", "numero matricule", "matricule eleve", "matricule de l eleve"):
        return 0
    if words & {"matricule", "immatriculation"}:
        return 1
    if header in _STUDENT_NUMBER_HEADERS:
        return 2
    return 3 if header in _AMBIGUOUS_NUMBER_HEADERS else None


# --- Autres champs -------------------------------------------------------------------------------
def parse_date(value: object) -> date:
    """AAAA-MM-JJ, ou l'usage local JJ/MM/AAAA (aussi avec - ou .)."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = clean_text(value)
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    match = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", text)
    if match is None:
        raise ValueError(text)
    day, month, year = (int(part) for part in match.groups())
    return date(year, month, day)


def parse_sex(value: object) -> str | None:
    key = comparison_key(str(value))
    if key in ("f", "feminin", "fille", "femme", "female"):
        return "F"
    if key in ("m", "masculin", "garcon", "g", "homme", "h", "male"):
        return "M"
    return None


# --- Fichier -------------------------------------------------------------------------------------
def _filled_rows(rows: Iterable[list[Cell]]) -> list[Row]:
    return [(number, cells) for number, cells in enumerate(rows, start=1) if any(clean_text(v) for v, _ in cells)]


def _recognized_fields(cells: list[Cell]) -> dict[str, int]:
    headers = {i: normalize_header(value) for i, (value, _) in enumerate(cells)}
    columns: dict[str, int] = {}
    for field, aliases in _HEADER_ALIASES.items():
        found = next((i for alias in aliases for i, header in headers.items() if header == alias), None)
        if found is not None:
            columns[field] = found
    return columns


def _header_score(cells: list[Cell]) -> int:
    has_number = any(_matricule_rank(normalize_header(value)) is not None for value, _ in cells)
    has_combined_name = any(normalize_header(value) in _COMBINED_NAME_HEADERS for value, _ in cells)
    return len(_recognized_fields(cells)) + has_number + has_combined_name


def _read_csv(content: bytes) -> list[Row]:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    else:
        try:
            content.decode("utf-8-sig")
            encoding = "utf-8-sig"
        except UnicodeDecodeError:
            encoding = "cp1252"  # « CSV (séparateur : point-virgule) » d'Excel en français
    text = content.decode(encoding, errors="replace")

    def read(delimiter: str) -> list[Row]:
        try:
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
            return _filled_rows([(value, None) for value in row] for row in reader)
        except csv.Error as exc:
            raise ImportFileError("Ce fichier CSV est illisible. Enregistrez-le de nouveau depuis Excel.") from exc

    candidates = [read(delimiter) for delimiter in _CSV_DELIMITERS]
    return max(
        candidates, key=lambda rows: max((_header_score(cells) for _, cells in rows[:_HEADER_SEARCH_ROWS]), default=0)
    )


def _read_xlsx(content: bytes) -> list[Row]:
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet = workbook.active
        # Certains logiciels écrivent une taille de feuille fausse : on lit ce qui est réellement là.
        sheet.reset_dimensions()
        return _filled_rows(
            [(cell.value, getattr(cell, "number_format", None)) for cell in row] for row in sheet.iter_rows()
        )
    except (zipfile.BadZipFile, InvalidFileException, SyntaxError, KeyError, ValueError, AttributeError, OSError) as exc:
        raise ImportFileError("Ce fichier Excel est illisible. Ouvrez-le dans Excel et enregistrez-le en .xlsx.") from exc


def read_import_file(filename: str, content: bytes, matricule_column: int | None = None) -> ImportFile:
    """Lit le fichier, trouve la ligne d'en-tête (un titre peut la précéder) et associe les colonnes.

    `matricule_column` : position choisie par l'utilisateur, prioritaire sur la reconnaissance."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        table = _read_csv(content)
    elif lower.endswith((".xlsx", ".xlsm")):
        table = _read_xlsx(content)
    else:
        raise ImportFileError("Format de fichier non pris en charge : enregistrez la liste en .xlsx ou en .csv.")

    if not table:
        raise ImportFileError("Le fichier est vide.")
    # À égalité, la première ligne.
    header_index = max(range(min(len(table), _HEADER_SEARCH_ROWS)), key=lambda i: _header_score(table[i][1]))
    header_row, header_cells = table[header_index]
    rows = table[header_index + 1 :]

    width = max(len(cells) for cells in [header_cells, *(cells for _, cells in rows)])
    headers = {}
    for index in range(width):
        label = clean_text(header_cells[index][0]) if index < len(header_cells) else ""
        if label or any(index < len(cells) and clean_text(cells[index][0]) for _, cells in rows):
            headers[index] = label or f"Colonne {get_column_letter(index + 1)}"

    columns = _recognized_fields(header_cells)
    order_number_header = None
    if matricule_column is not None:
        if matricule_column not in headers:
            raise ImportFileError("La colonne choisie pour le matricule n'existe pas dans ce fichier.")
        columns = {field: index for field, index in columns.items() if index != matricule_column}
        columns["matricule"] = matricule_column
    else:
        ranked = sorted(
            (rank, index)
            for index, label in headers.items()
            if (rank := _matricule_rank(normalize_header(label))) is not None
        )
        for rank, index in ranked:
            if rank == 3 and _is_order_number(rows, index):
                order_number_header = order_number_header or headers[index]
                continue
            columns["matricule"] = index
            break

    return ImportFile(
        header_row=header_row,
        headers=headers,
        columns=columns,
        rows=rows,
        order_number_header=order_number_header,
    )


def missing_columns_reason(table: ImportFile) -> str | None:
    """Message unique pour tout le fichier quand une colonne obligatoire est introuvable."""
    missing = [field for field in REQUIRED_FIELDS if field not in table.columns]
    if not missing:
        return None
    normalized = {normalize_header(label) for label in table.headers.values()}
    if {"last_name", "first_name"} & set(missing) and normalized & _COMBINED_NAME_HEADERS:
        return "Le nom et le prénom sont dans la même colonne : séparez-les en deux colonnes, « Nom » et « Prénoms »."
    if missing == ["matricule"]:
        if table.order_number_header:
            return (
                f"La colonne « {table.order_number_header} » contient un numéro d'ordre (1, 2, 3…), pas un matricule. "
                "Choisissez la colonne du matricule."
            )
        return "Aucune colonne de matricule reconnue. Choisissez la colonne qui contient le numéro des élèves."
    return f"Colonnes introuvables dans le fichier : {', '.join(FIELD_LABELS[field] for field in missing)}."
