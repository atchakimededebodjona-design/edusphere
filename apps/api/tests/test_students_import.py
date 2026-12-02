"""Import des listes d'élèves avec le matricule propre à chaque école (2026-12-02).

Reconnaissance de la colonne, numéro gardé tel que l'école le voit, aucun numéro perdu en silence."""

import io
from datetime import date, datetime

import openpyxl
import pytest
from httpx import AsyncClient

from app.modules.students.import_files import (
    ImportFileError,
    matricule_text,
    missing_columns_reason,
    normalize_header,
    read_import_file,
)
from tests.conftest import assign_role, register_school
from tests.test_students import _create_student, _login

SCHOOL_HEADERS = ["N°", "N° Matricule", "Nom", "Prénoms", "Né(e) le", "Lieu de naissance", "Sexe", "Classe"]


def _xlsx(rows: list[list], *, matricule_format: str | None = None, column: int = 1) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    if matricule_format is not None:
        for line in sheet.iter_rows(min_row=2, min_col=column, max_col=column):
            line[0].number_format = matricule_format
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def _setup(client: AsyncClient, prefix: str) -> tuple[dict, str, dict]:
    data = await register_school(client, prefix)
    token = await _login(client, data["user"]["email"])
    return {"Authorization": f"Bearer {token}"}, data["school"]["id"], data


async def _import(
    client: AsyncClient, headers: dict, school_id: str, content: bytes | str, *,
    filename: str = "eleves.csv", dry_run: bool = False, **form: str,
) -> dict:
    payload = content.encode("utf-8") if isinstance(content, str) else content
    response = await client.post(
        f"/api/v1/students/import?dry_run={'true' if dry_run else 'false'}",
        headers=headers,
        data={"school_id": school_id, **form},
        files={"file": (filename, io.BytesIO(payload), "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _matricules(client: AsyncClient, headers: dict, school_id: str) -> dict[str, str]:
    response = await client.get(f"/api/v1/students?school_id={school_id}", headers=headers)
    return {f"{s['last_name']} {s['first_name']}": s["matricule"] for s in response.json()}


# --- Lecture du fichier (sans base) ----------------------------------------------------------------
@pytest.mark.parametrize(
    "header",
    [
        "matricule", "MATRICULE", "N° Matricule", "Nº matricule", "N° Mle", "N.Mle", "Mle", "Matr.", "Matricule élève",
        "Matricule national", "N° d'immatriculation", "Identifiant", "Code élève", "N° d'inscription", "N° de l'élève",
        "student_id", "Numéro",
    ],
)
def test_matricule_column_is_recognized_whatever_its_name(header: str) -> None:
    csv_text = f"{header};Nom;Prénoms;Date de naissance;Sexe\nEL-0042;KOFFI;Ama;12/03/2015;F\n"
    table = read_import_file("liste.csv", csv_text.encode("utf-8"))
    assert missing_columns_reason(table) is None
    assert matricule_text(table.cell(table.rows[0][1], "matricule")) == "EL-0042"


@pytest.mark.parametrize("header", ["Matricule du père", "N° d'ordre", "Matière", "Code école", "Téléphone"])
def test_other_columns_are_never_taken_for_the_matricule(header: str) -> None:
    csv_text = f"{header};Nom;Prénoms;Date de naissance;Sexe\nEL-0042;KOFFI;Ama;12/03/2015;F\n"
    table = read_import_file("liste.csv", csv_text.encode("utf-8"))
    assert "matricule" not in table.columns


def test_real_matricule_column_wins_over_the_order_number() -> None:
    content = _xlsx([SCHOOL_HEADERS, [1, "LC/2024/017", "KOFFI", "Ama", date(2015, 3, 12), "Lomé", "F", "CM1"]])
    table = read_import_file("liste.xlsx", content)
    assert table.headers[table.columns["matricule"]] == "N° Matricule"


def test_order_number_alone_is_refused_with_an_explanation() -> None:
    rows = "".join(f"{i};NOM{i};Prénom{i};12/03/2015;F\n" for i in range(1, 6))
    table = read_import_file("liste.csv", ("N°;Nom;Prénoms;Né le;Sexe\n" + rows).encode("utf-8"))
    assert "matricule" not in table.columns
    reason = missing_columns_reason(table)
    assert reason is not None and "« N° » contient un numéro d'ordre" in reason


def test_number_column_with_real_numbers_is_accepted() -> None:
    csv_text = "N°;Nom;Prénoms;Né le;Sexe\n2041;A;B;12/03/2015;F\n1987;C;D;12/03/2014;M\n"
    table = read_import_file("liste.csv", csv_text.encode("utf-8"))
    assert table.headers[table.columns["matricule"]] == "N°"


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ((12, "General"), "12"),
        ((12.0, "General"), "12"),
        ((12, "0000"), "0012"),
        ((12345, "0000"), "12345"),
        ((7, '"EL-"000'), "EL-007"),
        ((240012, "00-0000"), "24-0012"),
        ((1200, "#,##0"), "1200"),
        ((12, "0.00"), "12"),
        (("0012", "@"), "0012"),
        (("'0012", "@"), "0012"),
        (("  LC\u00a0/ 2024  ", "@"), "LC / 2024"),
        (("el-001\u200b", None), "el-001"),
        ((None, None), ""),
    ],
)
def test_matricule_is_kept_as_the_school_sees_it(cell: tuple, expected: str) -> None:
    assert matricule_text(cell) == expected


@pytest.mark.parametrize("cell", [(datetime(2024, 1, 12), "d-mmm"), ("1,23E+11", None), (1234567890123456789, "0"), ("#N/A", "0")])
def test_matricule_already_damaged_by_excel_is_reported_not_guessed(cell: tuple) -> None:
    with pytest.raises(ImportFileError, match="Excel"):
        matricule_text(cell)


def test_title_rows_before_the_header_and_blank_rows_keep_real_row_numbers() -> None:
    content = _xlsx(
        [
            ["COMPLEXE SCOLAIRE LA LUMIÈRE"],
            [],
            ["Liste des élèves — matricules 2026-2027"],
            SCHOOL_HEADERS,
            [1, "A1", "KOFFI", "Ama", date(2015, 3, 12), "Lomé", "F", "CM1"],
            [],
            [2, "A2", "MENSAH", "Yao", date(2014, 3, 12), "Kara", "M", "CM1"],
        ]
    )
    table = read_import_file("liste.xlsx", content)
    assert table.header_row == 4
    assert [number for number, _ in table.rows] == [5, 7]


def test_single_column_for_full_name_is_explained() -> None:
    csv_text = "Matricule;Nom et prénoms;Date de naissance;Sexe\nA1;KOFFI Ama;12/03/2015;F\n"
    reason = missing_columns_reason(read_import_file("liste.csv", csv_text.encode("utf-8")))
    assert reason is not None and "même colonne" in reason


def test_header_normalization() -> None:
    assert normalize_header("N° Matricule") == "numero matricule"
    assert normalize_header("Né(e) le") == "ne e le"
    assert normalize_header("first_name") == "first name"


# --- Import par l'API ------------------------------------------------------------------------------
async def test_school_excel_list_is_imported_with_its_own_numbers(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "impschool")
    content = _xlsx(
        [
            SCHOOL_HEADERS,
            [1, 12, "KOFFI", "Ama", date(2015, 3, 12), "Lomé", "Féminin", "CM1"],
            [2, 13, "MENSAH", "Yao", "01/09/2014", "Kara", "Garçon", "CM1"],
        ],
        matricule_format="0000", column=2,
    )
    report = await _import(client, headers, school_id, content, filename="liste.xlsx")
    assert report["errors"] == []
    assert report["created"] == 2
    assert await _matricules(client, headers, school_id) == {"KOFFI Ama": "0012", "MENSAH Yao": "0013"}

    listed = (await client.get(f"/api/v1/students?school_id={school_id}", headers=headers)).json()
    assert [(s["date_of_birth"], s["sex"], s["place_of_birth"]) for s in listed] == [
        ("2015-03-12", "F", "Lomé"), ("2014-09-01", "M", "Kara"),
    ]


async def test_french_excel_csv_with_accents_is_imported(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "impcp1252")
    content = "N° Mle;Nom;Prénoms;Né(e) le;Sexe\n00071;AGBÉKO;Béa;2/1/2015;F\n".encode("cp1252")
    report = await _import(client, headers, school_id, content)
    assert report["errors"] == [] and report["created"] == 1
    assert await _matricules(client, headers, school_id) == {"AGBÉKO Béa": "00071"}


async def test_preview_writes_nothing_and_shows_the_numbers_read(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "imppreview")
    csv_text = "Réf. interne;Nom;Prénoms;Né le;Sexe\nZ-9;KOFFI;Ama;12/03/2015;F\n"

    unknown = await _import(client, headers, school_id, csv_text, dry_run=True)
    assert unknown["matricule_column"] is None and unknown["created"] == 0
    assert [e["row"] for e in unknown["errors"]] == [0]
    # Seules les colonnes non utilisées ailleurs sont proposées.
    assert unknown["available_columns"] == [{"index": 0, "label": "Réf. interne"}]

    chosen = await _import(client, headers, school_id, csv_text, dry_run=True, matricule_column="0")
    assert chosen["dry_run"] is True and chosen["created"] == 1 and chosen["errors"] == []
    assert chosen["sample"] == [{"row": 2, "matricule": "Z-9", "full_name": "KOFFI Ama"}]
    assert await _matricules(client, headers, school_id) == {}

    done = await _import(client, headers, school_id, csv_text, matricule_column="0")
    assert done["dry_run"] is False and done["created"] == 1
    assert await _matricules(client, headers, school_id) == {"KOFFI Ama": "Z-9"}


async def test_column_out_of_the_file_is_refused(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "impbadcol")
    csv_text = "Matricule;Nom;Prénoms;Né le;Sexe\nZ-9;KOFFI;Ama;12/03/2015;F\n"
    report = await _import(client, headers, school_id, csv_text, matricule_column="42")
    assert report["created"] == 0 and "n'existe pas" in report["errors"][0]["reason"]


async def test_number_of_another_student_is_never_skipped_silently(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "imptaken")
    await _create_student(client, headers, school_id, matricule="EL-001")  # KOFFI Awa, 2015-03-12
    csv_text = (
        "Matricule;Nom;Prénoms;Né le;Sexe\n"
        "el-001;MENSAH;Yao;01/09/2014;M\n"  # numéro de KOFFI Awa, casse différente
        "EL-002;DOGBE;Afi;01/09/2013;F\n"
        "EL-002;AGBO;Komi;01/09/2012;M\n"  # même numéro que la ligne 3
        "EL-003;DOGBE;Afi;01/09/2013;F\n"  # même élève que la ligne 3
    )
    report = await _import(client, headers, school_id, csv_text)
    assert report["created"] == 1 and report["duplicates_skipped"] == 0
    reasons = {e["row"]: e["reason"] for e in report["errors"]}
    assert set(reasons) == {2, 4, 5}
    assert "Koffi Awa" in reasons[2] and "MENSAH Yao" in reasons[2]
    assert "DOGBE Afi (ligne 3)" in reasons[4]
    assert "ligne 3 avec le matricule EL-002" in reasons[5]
    assert await _matricules(client, headers, school_id) == {"Koffi Awa": "EL-001", "DOGBE Afi": "EL-002"}


async def test_registered_student_with_another_number(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "impdiff")
    student = await _create_student(client, headers, school_id, matricule="PROV-1")
    csv_text = "Matricule;Nom;Prénoms;Né le;Sexe\n2024-118;KOFFI;Awa;12/03/2015;F\n"

    kept = await _import(client, headers, school_id, csv_text)
    assert kept["created"] == 0 and kept["duplicates_skipped"] == 1 and kept["matricules_replaced"] == 0
    assert kept["matricule_differences"] == [
        {"row": 2, "full_name": "KOFFI Awa", "current_matricule": "PROV-1", "file_matricule": "2024-118"}
    ]
    assert await _matricules(client, headers, school_id) == {"Koffi Awa": "PROV-1"}

    preview = await _import(client, headers, school_id, csv_text, dry_run=True, replace_matricules="true")
    assert preview["matricules_replaced"] == 1
    assert await _matricules(client, headers, school_id) == {"Koffi Awa": "PROV-1"}

    replaced = await _import(client, headers, school_id, csv_text, replace_matricules="true")
    assert replaced["matricules_replaced"] == 1 and replaced["created"] == 0 and replaced["duplicates_skipped"] == 0
    updated = (await client.get(f"/api/v1/students/{student['id']}", headers=headers)).json()
    assert updated["matricule"] == "2024-118" and updated["last_name"] == "Koffi"

    logs = (
        await client.get(
            f"/api/v1/audit-logs?school_id={school_id}&action=students.matricules_replaced", headers=headers
        )
    ).json()
    entries = logs["items"] if isinstance(logs, dict) else logs
    assert len(entries) == 1 and "1 matricule(s) remplacé(s)" in entries[0]["summary"]


async def test_numbers_can_be_swapped_but_never_taken_from_a_student_who_keeps_theirs(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "impswap")
    for matricule, first_name in [("1", "Ama"), ("2", "Yao"), ("3", "Afi"), ("4", "Komi"), ("5", "Edem")]:
        await _create_student(client, headers, school_id, matricule=matricule, first_name=first_name)
    csv_text = (
        "Matricule;Nom;Prénoms;Né le;Sexe\n"
        "2;Koffi;Ama;12/03/2015;F\n"  # échange avec Yao
        "1;Koffi;Yao;12/03/2015;F\n"
        "4;Koffi;Afi;12/03/2015;F\n"  # bloqué : Komi ne peut pas changer, donc garde le 4
        "5;Koffi;Komi;12/03/2015;F\n"  # bloqué : Edem n'est pas dans le fichier, garde le 5
        "3;Nouveau;Élève;12/03/2015;F\n"  # bloqué : Afi garde finalement le 3
        "6;Autre;Élève;12/03/2015;F\n"
    )
    report = await _import(client, headers, school_id, csv_text, replace_matricules="true")
    assert report["matricules_replaced"] == 2 and report["created"] == 1
    assert [e["row"] for e in report["errors"]] == [4, 5, 6]
    assert await _matricules(client, headers, school_id) == {
        "Koffi Ama": "2", "Koffi Yao": "1", "Koffi Afi": "3", "Koffi Komi": "4", "Koffi Edem": "5", "Autre Élève": "6",
    }


async def test_unreadable_lines_do_not_stop_the_others(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "implines")
    csv_text = (
        "Matricule;Nom;Prénoms;Né le;Sexe\n"
        ";SANS;Numéro;12/03/2015;F\n"
        f"{'9' * 65};TROP;Long;12/03/2015;F\n"
        "1,2E+10;ABREGE;Excel;12/03/2015;F\n"
        "A4;DATE;Fausse;31/02/2015;F\n"
        "A5;SEXE;Inconnu;12/03/2015;X\n"
        "A6;KOFFI;Ama;12/03/2015;F\n"
    )
    report = await _import(client, headers, school_id, csv_text)
    assert report["created"] == 1 and report["total_rows"] == 6
    reasons = [e["reason"] for e in report["errors"]]
    assert "matricule" in reasons[0] and "65" not in reasons[1] and "64 caractères" in reasons[1]
    assert "Excel a abrégé" in reasons[2] and "31/02/2015" in reasons[3] and "Sexe" in reasons[4]


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("liste.xls", b"ancien format", ".xlsx"),
        ("liste.xlsx", b"pas un classeur", "illisible"),
        ("liste.csv", b"", "vide"),
    ],
)
async def test_unusable_files_give_a_clear_message(
    client: AsyncClient, filename: str, content: bytes, expected: str
) -> None:
    headers, school_id, _ = await _setup(client, "impfile")
    report = await _import(client, headers, school_id, content, filename=filename)
    assert report["created"] == 0 and len(report["errors"]) == 1
    assert report["errors"][0]["row"] == 0 and expected in report["errors"][0]["reason"]


async def test_same_number_in_two_schools_stays_independent(client: AsyncClient) -> None:
    headers_a, school_a, data_a = await _setup(client, "impisoa")
    headers_b, school_b, _ = await _setup(client, "impisob")
    csv_text = "Matricule;Nom;Prénoms;Né le;Sexe\n0001;KOFFI;Ama;12/03/2015;F\n"
    assert (await _import(client, headers_a, school_a, csv_text))["created"] == 1
    assert (await _import(client, headers_b, school_b, csv_text))["created"] == 1

    # Une autre école ne peut ni importer ni même prévisualiser chez sa voisine.
    for dry_run in ("true", "false"):
        refused = await client.post(
            f"/api/v1/students/import?dry_run={dry_run}",
            headers=headers_b,
            data={"school_id": school_a, "replace_matricules": "true"},
            files={"file": ("eleves.csv", io.BytesIO(csv_text.encode()), "text/csv")},
        )
        assert refused.status_code in (403, 404)

    teacher = await register_school(client, "impteacher")
    await assign_role(
        teacher["user"]["id"], "TEACHER", organization_id=data_a["organization"]["id"], school_id=school_a
    )
    teacher_headers = {"Authorization": f"Bearer {await _login(client, teacher['user']['email'])}"}
    forbidden = await client.post(
        "/api/v1/students/import?dry_run=true",
        headers=teacher_headers,
        data={"school_id": school_a},
        files={"file": ("eleves.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert forbidden.status_code == 403


# --- Fiche élève -----------------------------------------------------------------------------------
async def test_matricule_on_the_student_record(client: AsyncClient) -> None:
    headers, school_id, _ = await _setup(client, "matfiche")
    await _create_student(client, headers, school_id, matricule="A-1")
    student = await _create_student(client, headers, school_id, matricule="  A-2 ", first_name="Yao")
    assert student["matricule"] == "A-2"

    url = f"/api/v1/students/{student['id']}"
    taken = await client.patch(url, json={"matricule": "A-1"}, headers=headers)
    assert taken.status_code == 409 and "déjà attribué" in taken.json()["detail"]
    for invalid in ("   ", "9" * 65):
        assert (await client.patch(url, json={"matricule": invalid}, headers=headers)).status_code == 422
    changed = await client.patch(url, json={"matricule": "LC/2024/017"}, headers=headers)
    assert changed.status_code == 200 and changed.json()["matricule"] == "LC/2024/017"
