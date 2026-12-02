import io
import re
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import safe_filename
from app.modules.academics.models import SchoolClass
from app.modules.audit import service as audit_service
from app.modules.students.import_files import (
    FIELD_LABELS,
    REQUIRED_FIELDS,
    Cell,
    ImportFile,
    ImportFileError,
    clean_text,
    comparison_key,
    matricule_text,
    missing_columns_reason,
    parse_date,
    parse_sex,
    read_import_file,
)
from app.modules.students.models import Student, StudentEnrollment, StudentExit
from app.modules.students.schemas import (
    ClassMapping,
    StudentBulkEnrollmentOut,
    StudentBulkPromotionOut,
    StudentExitDisposition,
    StudentImportColumn,
    StudentImportMatriculeDifference,
    StudentImportReport,
    StudentImportRowError,
    StudentImportSample,
    StudentOut,
    TargetClassPreview,
)

_DIGIT_RUN = re.compile(r"(\d+)")


def natural_sort_key(value: str) -> tuple[object, ...]:
    """Clé de tri "naturel" pour un matricule : les suites de chiffres sont comparées comme des
    nombres, pas caractère par caractère — EL-CM1-002 avant EL-CM1-010, jamais 010 avant 002 ni
    010 avant 2 (ce qu'un simple tri lexical produirait). Insensible à la casse pour la partie
    non numérique. Fonctionne quel que soit le format exact du matricule (pas de format imposé)."""
    parts = _DIGIT_RUN.split(value)
    return tuple((1, int(part)) if part.isdigit() else (0, part.lower()) for part in parts)


# --- Import CSV / Excel ----------------------------------------------------------------------------
# Longueurs de la table students : une valeur trop longue refuse sa ligne, pas tout le fichier.
_IMPORT_MAX_LENGTHS = {"matricule": 64, "last_name": 128, "first_name": 128, "place_of_birth": 255, "address": 500}
_IMPORT_SAMPLE_ROWS = 5


@dataclass(frozen=True)
class _ImportRow:
    row: int
    matricule: str
    first_name: str
    last_name: str
    date_of_birth: date
    sex: str
    place_of_birth: str | None
    address: str | None

    @property
    def key(self) -> str:
        return comparison_key(self.matricule)

    @property
    def identity(self) -> tuple[str, str, date]:
        return (comparison_key(self.first_name), comparison_key(self.last_name), self.date_of_birth)

    @property
    def full_name(self) -> str:
        return f"{self.last_name} {self.first_name}"


@dataclass(frozen=True)
class _RegisteredStudent:
    id: uuid.UUID
    matricule: str
    key: str
    full_name: str


def _parse_import_row(table: ImportFile, row: int, cells: list[Cell]) -> _ImportRow:
    """Lève ImportFileError avec le motif affiché à l'utilisateur."""
    texts = {
        field: clean_text(table.cell(cells, field)[0])
        for field in ("last_name", "first_name", "date_of_birth", "sex", "place_of_birth", "address")
    }
    texts["matricule"] = matricule_text(table.cell(cells, "matricule"))
    missing = [FIELD_LABELS[field] for field in REQUIRED_FIELDS if not texts[field]]
    if missing:
        raise ImportFileError(f"Champs requis manquants : {', '.join(missing)}")
    for field, max_length in _IMPORT_MAX_LENGTHS.items():
        if len(texts[field]) > max_length:
            raise ImportFileError(f"Valeur trop longue ({FIELD_LABELS[field]}) : {max_length} caractères au maximum.")

    sex = parse_sex(texts["sex"])
    if sex is None:
        raise ImportFileError(f"Sexe non reconnu : « {texts['sex']} » (M ou F attendu).")
    try:
        date_of_birth = parse_date(table.cell(cells, "date_of_birth")[0])
    except ValueError as exc:
        raise ImportFileError(
            f"Date de naissance invalide : « {texts['date_of_birth']} » (JJ/MM/AAAA attendu)."
        ) from exc

    return _ImportRow(
        row=row,
        matricule=texts["matricule"],
        first_name=texts["first_name"],
        last_name=texts["last_name"],
        date_of_birth=date_of_birth,
        sex=sex,
        place_of_birth=texts["place_of_birth"] or None,
        address=texts["address"] or None,
    )


def _number_taken(row: _ImportRow, holder: str) -> StudentImportRowError:
    return StudentImportRowError(
        row=row.row,
        reason=f"Le matricule {row.matricule} est déjà celui de {holder} : {row.full_name} n'est pas pris en compte.",
    )


def _blocked_renumberings(
    renumberings: dict[uuid.UUID, _ImportRow], registered_by_key: dict[str, _RegisteredStudent]
) -> set[uuid.UUID]:
    """Élèves dont le nouveau matricule appartient à un élève qui, lui, garde le sien. Un échange
    complet (1 -> 2 et 2 -> 1) n'est donc pas bloqué. Répété jusqu'à stabilité : un élève bloqué garde
    son numéro, ce qui peut en bloquer un autre."""
    blocked: set[uuid.UUID] = set()
    while True:
        newly_blocked = {
            student_id
            for student_id, row in renumberings.items()
            if student_id not in blocked
            and (holder := registered_by_key.get(row.key)) is not None
            and (holder.id not in renumberings or holder.id in blocked)
        }
        if not newly_blocked:
            return blocked
        blocked |= newly_blocked


async def import_students(
    db: AsyncSession,
    school_id: uuid.UUID,
    organization_id: uuid.UUID,
    file: UploadFile,
    *,
    actor_user_id: uuid.UUID | None = None,
    matricule_column: int | None = None,
    replace_matricules: bool = False,
    dry_run: bool = False,
) -> StudentImportReport:
    """Importe des élèves depuis un CSV ou Excel, avec le matricule que l'école leur a donné.

    Les colonnes sont reconnues par leur en-tête (voir import_files.py) : matricule, nom, prénom, date
    de naissance et sexe obligatoires ; lieu de naissance et adresse facultatifs. `matricule_column` :
    colonne choisie par l'utilisateur quand l'en-tête de l'école n'est pas reconnu.

    Chaque ligne est traitée séparément, avec un motif par ligne refusée :
    - même élève (prénom, nom, date de naissance), même matricule : déjà présent, ignoré ;
    - même élève, AUTRE matricule : le numéro enregistré est gardé et la différence signalée ;
      `replace_matricules=True` le remplace par celui du fichier (tracé au journal) ;
    - matricule déjà attribué à un AUTRE élève : ligne refusée, jamais ignorée en silence.

    `dry_run=True` : même rapport, aucune écriture — aperçu avant import."""
    content = await file.read()
    try:
        table = read_import_file(file.filename or "", content, matricule_column)
    except ImportFileError as exc:
        return StudentImportReport(
            dry_run=dry_run,
            total_rows=0,
            created=0,
            duplicates_skipped=0,
            errors=[StudentImportRowError(row=0, reason=str(exc))],
        )

    other_columns = {index for field, index in table.columns.items() if field != "matricule"}
    report = StudentImportReport(
        dry_run=dry_run,
        total_rows=len(table.rows),
        created=0,
        duplicates_skipped=0,
        errors=[],
        matricule_column=table.columns.get("matricule"),
        available_columns=[
            StudentImportColumn(index=index, label=label)
            for index, label in table.headers.items()
            if index not in other_columns
        ],
    )
    missing_columns = missing_columns_reason(table)
    if missing_columns:
        report.errors.append(StudentImportRowError(row=0, reason=missing_columns))
        return report

    # --- Lecture des lignes et doublons à l'intérieur du fichier -----------------------------------
    rows: list[_ImportRow] = []
    rows_by_key: dict[str, _ImportRow] = {}
    rows_by_identity: dict[tuple[str, str, date], _ImportRow] = {}
    for number, cells in table.rows:
        try:
            row = _parse_import_row(table, number, cells)
        except ImportFileError as exc:
            report.errors.append(StudentImportRowError(row=number, reason=str(exc)))
            continue
        same_number = rows_by_key.get(row.key)
        same_person = rows_by_identity.get(row.identity)
        if same_number is not None and same_number.identity == row.identity:
            report.duplicates_skipped += 1
        elif same_number is not None:
            report.errors.append(_number_taken(row, f"{same_number.full_name} (ligne {same_number.row})"))
        elif same_person is not None:
            reason = f"{row.full_name} figure déjà à la ligne {same_person.row} avec le matricule {same_person.matricule}."
            report.errors.append(StudentImportRowError(row=number, reason=reason))
        else:
            rows.append(row)
            rows_by_key[row.key] = row
            rows_by_identity[row.identity] = row
    report.sample = [
        StudentImportSample(row=row.row, matricule=row.matricule, full_name=row.full_name)
        for row in rows[:_IMPORT_SAMPLE_ROWS]
    ]

    # --- Comparaison avec les élèves déjà enregistrés ----------------------------------------------
    result = await db.execute(
        select(Student.id, Student.matricule, Student.first_name, Student.last_name, Student.date_of_birth).where(
            Student.school_id == school_id
        )
    )
    registered_by_key: dict[str, _RegisteredStudent] = {}
    registered_by_identity: dict[tuple[str, str, date], list[_RegisteredStudent]] = {}
    for student_id, matricule, first_name, last_name, date_of_birth in result.all():
        registered = _RegisteredStudent(
            id=student_id,
            matricule=matricule,
            key=comparison_key(matricule),
            full_name=f"{last_name} {first_name}",
        )
        registered_by_key[registered.key] = registered
        identity = (comparison_key(first_name), comparison_key(last_name), date_of_birth)
        registered_by_identity.setdefault(identity, []).append(registered)

    new_rows: list[_ImportRow] = []
    renumberings: dict[uuid.UUID, _ImportRow] = {}
    for row in rows:
        same_students = registered_by_identity.get(row.identity, [])
        if not same_students:
            new_rows.append(row)
        elif any(student.key == row.key for student in same_students):
            report.duplicates_skipped += 1
        elif len(same_students) > 1:
            reason = f"Plusieurs élèves déjà enregistrés s'appellent {row.full_name} avec cette date de naissance."
            report.errors.append(StudentImportRowError(row=row.row, reason=reason))
        else:
            renumberings[same_students[0].id] = row
            report.matricule_differences.append(
                StudentImportMatriculeDifference(
                    row=row.row,
                    full_name=row.full_name,
                    current_matricule=same_students[0].matricule,
                    file_matricule=row.matricule,
                )
            )

    if replace_matricules:
        for student_id in _blocked_renumberings(renumberings, registered_by_key):
            blocked_row = renumberings.pop(student_id)
            report.errors.append(_number_taken(blocked_row, registered_by_key[blocked_row.key].full_name))
    else:
        report.duplicates_skipped += len(renumberings)
        renumberings = {}

    to_create: list[_ImportRow] = []
    for row in new_rows:
        holder = registered_by_key.get(row.key)
        if holder is not None and holder.id not in renumberings:
            report.errors.append(_number_taken(row, holder.full_name))
        else:
            to_create.append(row)

    report.created = len(to_create)
    report.matricules_replaced = len(renumberings)
    report.errors.sort(key=lambda error: error.row)
    if dry_run or not (to_create or renumberings):
        return report

    # --- Écriture : une seule transaction ----------------------------------------------------------
    try:
        if renumberings:
            students_result = await db.execute(select(Student).where(Student.id.in_(list(renumberings))))
            students = list(students_result.scalars().all())
            previous = {student.id: student.matricule for student in students}
            # Numéro provisoire d'abord : deux élèves peuvent échanger leurs numéros sans heurter
            # l'unicité (école, matricule), vérifiée à chaque ligne écrite.
            for student in students:
                student.matricule = f"~{student.id}"
            await db.flush()
            for student in students:
                student.matricule = renumberings[student.id].matricule
            await db.flush()
            await audit_service.record_audit_event(
                db,
                school_id=school_id,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action=audit_service.ACTION_STUDENT_MATRICULES_REPLACED,
                entity_type=audit_service.ENTITY_STUDENT,
                entity_id=None,
                summary=f"Import d'élèves : {len(students)} matricule(s) remplacé(s) par ceux du fichier",
                metadata={
                    "replaced_count": len(students),
                    "replaced": [
                        {
                            "student_id": str(student.id),
                            "from": previous[student.id],
                            "to": renumberings[student.id].matricule,
                        }
                        for student in students
                    ],
                },
            )
        for row in to_create:
            db.add(
                Student(
                    id=uuid.uuid4(),
                    school_id=school_id,
                    organization_id=organization_id,
                    matricule=row.matricule,
                    first_name=row.first_name,
                    last_name=row.last_name,
                    date_of_birth=row.date_of_birth,
                    sex=row.sex,
                    place_of_birth=row.place_of_birth,
                    address=row.address,
                )
            )
        await db.commit()
    except IntegrityError as exc:
        # Un autre ajout a pris l'un de ces numéros entre la lecture et l'écriture : rien n'est gardé.
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La liste des élèves a changé pendant l'import : rien n'a été enregistré. Relancez l'import.",
        ) from exc
    return report


# --- Validation des uploads (photo / documents) ---------------------------------
# Le Content-Type envoyé par le navigateur n'est qu'une déclaration — jamais fiable seul. On
# détecte le type réel depuis le contenu (Pillow pour les images, signature de fichier pour le
# PDF) et on vérifie que l'extension déclarée est cohérente avec ce type détecté.
PHOTO_MAX_BYTES = 5 * 1024 * 1024  # 5 MiB
DOCUMENT_MAX_BYTES = 10 * 1024 * 1024  # 10 MiB

_PHOTO_MIME_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "image/jpeg": (".jpg", ".jpeg"),
    "image/png": (".png",),
    "image/webp": (".webp",),
}
_DOCUMENT_MIME_EXTENSIONS: dict[str, tuple[str, ...]] = {
    **_PHOTO_MIME_EXTENSIONS,
    "application/pdf": (".pdf",),
}

_IMAGE_FORMAT_TO_MIME = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def _sniff_image_mime(content: bytes) -> str | None:
    try:
        with Image.open(io.BytesIO(content)) as img:
            img.verify()
            fmt = (img.format or "").upper()
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    return _IMAGE_FORMAT_TO_MIME.get(fmt)


def _sniff_mime(content: bytes, *, allow_pdf: bool) -> str | None:
    if allow_pdf and content[:5] == b"%PDF-":
        return "application/pdf"
    return _sniff_image_mime(content)


def _validate_upload(
    content: bytes,
    filename: str | None,
    *,
    allowed_mimes: dict[str, tuple[str, ...]],
    max_bytes: int,
    label: str,
) -> str:
    """Valide un fichier uploadé (photo ou document) et retourne son type MIME réel détecté.

    Lève HTTPException(422) avec un message précis si : fichier vide, trop volumineux, type non
    autorisé (détecté réellement, pas depuis le Content-Type déclaré), ou extension incohérente
    avec le type détecté (ex. un .png renommé en .pdf).
    """
    if not content:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{label} vide.")
    if len(content) > max_bytes:
        max_mib = max_bytes // (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{label} trop volumineux (maximum {max_mib} Mio).",
        )

    detected_mime = _sniff_mime(content, allow_pdf="application/pdf" in allowed_mimes)
    if detected_mime is None or detected_mime not in allowed_mimes:
        allowed_list = ", ".join(sorted(allowed_mimes))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{label} : type de fichier non autorisé (formats acceptés : {allowed_list}).",
        )

    extension = Path(safe_filename(filename or "")).suffix.lower()
    if extension and extension not in allowed_mimes[detected_mime]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{label} : l'extension du fichier ne correspond pas à son contenu réel.",
        )

    return detected_mime


def validate_photo_upload(content: bytes, filename: str | None) -> str:
    return _validate_upload(
        content, filename, allowed_mimes=_PHOTO_MIME_EXTENSIONS, max_bytes=PHOTO_MAX_BYTES, label="Photo"
    )


def validate_document_upload(content: bytes, filename: str | None) -> str:
    return _validate_upload(
        content, filename, allowed_mimes=_DOCUMENT_MIME_EXTENSIONS, max_bytes=DOCUMENT_MAX_BYTES, label="Document"
    )


# 2026-11-16 — logo d'école (POST /schools/{id}/logo, jusqu'ici sans aucun contrôle) : mêmes formats
# réels que la photo d'élève, plafond plus bas. Le logo s'affiche en petit dans les menus et y est
# téléchargé à chaque ouverture d'un espace : un fichier lourd y retardait son affichage.
LOGO_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB


def validate_logo_upload(content: bytes, filename: str | None) -> str:
    return _validate_upload(
        content, filename, allowed_mimes=_PHOTO_MIME_EXTENSIONS, max_bytes=LOGO_MAX_BYTES, label="Logo"
    )


# --- Affectation en masse à une classe -------------------------------------------------------------
class BulkEnrollmentError(HTTPException):
    """Erreur de validation métier (élève hors école, capacité insuffisante...) levée AVANT toute
    mutation — voir bulk_assign_students_to_class. Une sous-classe dédiée (plutôt que HTTPException
    nue) pour que le routeur n'ait besoin d'attraper qu'un seul type d'erreur attendue."""


async def bulk_assign_students_to_class(
    db: AsyncSession,
    *,
    school_id: uuid.UUID,
    organization_id: uuid.UUID,
    student_ids: list[uuid.UUID],
    school_class: SchoolClass,
    enrollment_date: date,
    actor_user_id: uuid.UUID,
    dry_run: bool,
) -> StudentBulkEnrollmentOut:
    """Affecte (ou réaffecte) une liste d'élèves à `school_class`, pour l'année scolaire de cette
    classe (`school_class.academic_year_id`).

    Respecte la contrainte UNIQUE(student_id, academic_year_id) de StudentEnrollment : jamais de
    nouvelle ligne pour un élève déjà inscrit cette année-là, seulement une mise à jour de la ligne
    existante (class_id + status). Catégorisation (3 catégories disjointes, jamais mélangées) :

    - created    : aucune inscription existante pour cette année -> nouvelle ligne.
    - reassigned : inscription existante mais class_id différent, OU statut non-ACTIVE (quel que
                   soit le class_id) -> ligne existante mise à jour (réactivation incluse).
    - unchanged  : déjà dans CETTE classe avec le statut ACTIVE -> rien touché.

    Toute la validation (existence, école, capacité) est faite AVANT la moindre mutation ; la
    moindre erreur laisse la session intacte (atomicité — voir router.py pour le commit unique).
    `dry_run=True` : calcule et retourne exactement la même réponse (capacité, répartition) sans
    toucher à la session — utilisé par le panneau d'affectation pour afficher un aperçu avant
    confirmation, sans dupliquer cette logique côté frontend ou dans un second endpoint.
    """
    unique_ids = list(dict.fromkeys(student_ids))

    result = await db.execute(select(Student).where(Student.id.in_(unique_ids)))
    found = {student.id: student for student in result.scalars().all()}
    missing = [student_id for student_id in unique_ids if student_id not in found]
    if missing:
        raise BulkEnrollmentError(status_code=404, detail="One or more students were not found")

    students = [found[student_id] for student_id in unique_ids]
    wrong_school = [s.id for s in students if s.school_id != school_id]
    if wrong_school:
        raise BulkEnrollmentError(
            status_code=400, detail="All students must belong to the same school as the target class"
        )

    enrollment_result = await db.execute(
        select(StudentEnrollment).where(
            StudentEnrollment.student_id.in_(unique_ids),
            StudentEnrollment.academic_year_id == school_class.academic_year_id,
        )
    )
    existing_by_student = {e.student_id: e for e in enrollment_result.scalars().all()}

    to_create: list[Student] = []
    to_reassign: list[StudentEnrollment] = []
    unchanged_count = 0
    for student in students:
        existing = existing_by_student.get(student.id)
        if existing is None:
            to_create.append(student)
        elif existing.class_id == school_class.id and existing.status == "ACTIVE":
            unchanged_count += 1
        else:
            to_reassign.append(existing)

    # --- Capacité ------------------------------------------------------------------------------
    if not dry_run:
        # Verrouille la ligne SchoolClass pour toute la durée de CETTE transaction (jusqu'au
        # commit/rollback plus bas) : deux affectations concurrentes sur la même classe ne peuvent
        # plus lire le même effectif "avant" puis la dépasser ensemble — la seconde attend que la
        # première committe (ou échoue) avant de relire l'effectif à son tour, qui est alors à
        # jour. Jamais de verrou en dry_run : un aperçu ne modifie rien et ne doit ni bloquer une
        # affectation réelle en cours, ni en être bloqué.
        await db.execute(select(SchoolClass.id).where(SchoolClass.id == school_class.id).with_for_update())

    active_count_result = await db.execute(
        select(func.count()).select_from(StudentEnrollment).where(
            StudentEnrollment.class_id == school_class.id, StudentEnrollment.status == "ACTIVE"
        )
    )
    active_enrollment_count = active_count_result.scalar_one()

    students_needing_new_seat = len(to_create) + len(to_reassign)
    available_places: int | None = None
    capacity = school_class.capacity
    if capacity is not None:
        # Les élèves déjà ACTIVE dans CETTE classe (unchanged_count) sont déjà comptés dans
        # active_enrollment_count et ne doivent pas consommer une place supplémentaire.
        computed_available_places = capacity - active_enrollment_count + unchanged_count
        available_places = computed_available_places
        if students_needing_new_seat > computed_available_places:
            raise BulkEnrollmentError(
                status_code=409,
                detail=(
                    f"La classe {school_class.name} ne dispose que de {computed_available_places} "
                    f"place(s) disponible(s) pour {students_needing_new_seat} élève(s)."
                ),
            )

    if dry_run:
        return StudentBulkEnrollmentOut(
            target_class_id=school_class.id,
            target_class_name=school_class.name,
            academic_year_id=school_class.academic_year_id,
            capacity=school_class.capacity,
            active_enrollment_count=active_enrollment_count,
            available_places=available_places,
            selected_count=len(unique_ids),
            created_count=len(to_create),
            reassigned_count=len(to_reassign),
            unchanged_count=unchanged_count,
            students=[],
        )

    for student in to_create:
        db.add(
            StudentEnrollment(
                id=uuid.uuid4(),
                school_id=school_id,
                organization_id=organization_id,
                student_id=student.id,
                class_id=school_class.id,
                academic_year_id=school_class.academic_year_id,
                enrollment_date=enrollment_date,
            )
        )
    for enrollment in to_reassign:
        # L'enrollment_date existante n'est JAMAIS modifiée ici (seule une action explicite sur la
        # fiche élève le ferait) — seule la classe cible et la réactivation sont de cette action.
        enrollment.class_id = school_class.id
        enrollment.status = "ACTIVE"

    # PR #14 — jamais en dry_run (déjà retourné plus haut) ; même transaction que les mutations
    # ci-dessus.
    await audit_service.record_audit_event(
        db,
        school_id=school_id,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=audit_service.ACTION_STUDENTS_BULK_ASSIGNED,
        entity_type=audit_service.ENTITY_STUDENT_ASSIGNMENT,
        entity_id=school_class.id,
        summary=(
            f"Affectation en masse vers {school_class.name} : {len(to_create)} nouveau(x), "
            f"{len(to_reassign)} réaffecté(s), {unchanged_count} inchangé(s)"
        ),
        metadata={
            "target_class_id": str(school_class.id),
            "created_count": len(to_create),
            "reassigned_count": len(to_reassign),
            "unchanged_count": unchanged_count,
        },
    )

    await db.flush()
    for student in students:
        await db.refresh(student)
    await db.commit()

    return StudentBulkEnrollmentOut(
        target_class_id=school_class.id,
        target_class_name=school_class.name,
        academic_year_id=school_class.academic_year_id,
        capacity=school_class.capacity,
        # Effectif ACTIVE mesuré avant cette opération (cohérent avec la réponse dry_run — c'est
        # ce chiffre que l'aperçu affiche comme "effectif actuel").
        active_enrollment_count=active_enrollment_count,
        available_places=available_places,
        selected_count=len(unique_ids),
        created_count=len(to_create),
        reassigned_count=len(to_reassign),
        unchanged_count=unchanged_count,
        students=[StudentOut.model_validate(student) for student in students],
    )


# --- Réinscription / promotion en masse ------------------------------------------------------------
async def bulk_promote_students(
    db: AsyncSession,
    *,
    school_id: uuid.UUID,
    organization_id: uuid.UUID,
    source_year_id: uuid.UUID,
    target_year_id: uuid.UUID,
    class_mappings: list[ClassMapping],
    exit_dispositions: list[StudentExitDisposition],
    student_ids: list[uuid.UUID],
    enrollment_date: date,
    created_by: uuid.UUID,
    dry_run: bool,
) -> StudentBulkPromotionOut:
    """Réinscrit/promeut une liste d'élèves de leur classe de l'année SOURCE vers la classe
    correspondante de l'année CIBLE, d'après un mapping classe source -> classe cible fourni par
    l'appelant (jamais déduit automatiquement).

    Catégories (jamais mélangées, jamais de double comptage) :
    - promoted         : classe cible de niveau (education_level_id) différent de la classe source.
    - repeated         : classe cible de MÊME niveau que la classe source (redoublement).
    - already_enrolled : l'élève a DÉJÀ une inscription pour l'année cible (quelle que soit la
                         classe) -> jamais touchée par cette opération, jamais de StudentExit non
                         plus (c'est le rôle de l'affectation en masse ou de la fiche élève).
    - exit             : la classe source de l'élève n'a AUCUNE correspondance dans class_mappings
                         MAIS une disposition de sortie explicite a été déclarée pour cette classe
                         (ex. CM2 dans une école qui s'arrête là) -> StudentExit créé, AUCUNE
                         inscription cible, JAMAIS de classe fictive.
    - unprocessed      : la classe source n'a ni correspondance ni disposition de sortie —
                         l'élève doit être explicitement traité avant de pouvoir confirmer
                         (bloquant sur l'appel réel, voir plus bas).

    Seules une capacité insuffisante sur une classe cible OU des élèves "unprocessed" sont
    bloquants (`blocking_errors` non vide), auquel cas AUCUNE mutation n'a lieu — pour dry_run ET
    pour l'appel réel (jamais de confiance aveugle en un aperçu côté frontend).

    Respecte UNIQUE(student_id, academic_year_id) sur StudentEnrollment ET sur StudentExit : un
    élève "already_enrolled" n'est jamais touché ; un StudentExit déjà existant pour (élève, année
    source) n'est jamais dupliqué, simplement reconnu comme déjà traité. Aucune ligne de l'année
    SOURCE n'est jamais modifiée ni supprimée : l'historique académique reste intact par
    construction (chaque année/sortie a sa propre ligne, jamais de classe fictive créée).
    """
    # --- Validation des mappings de classes ------------------------------------------------------
    source_ids_in_mappings = [m.source_class_id for m in class_mappings]
    if len(set(source_ids_in_mappings)) != len(source_ids_in_mappings):
        raise BulkEnrollmentError(
            status_code=400, detail="class_mappings contains duplicate source_class_id entries"
        )

    source_ids_in_exits = [d.source_class_id for d in exit_dispositions]
    if len(set(source_ids_in_exits)) != len(source_ids_in_exits):
        raise BulkEnrollmentError(
            status_code=400, detail="exit_dispositions contains duplicate source_class_id entries"
        )

    overlap = set(source_ids_in_mappings) & set(source_ids_in_exits)
    if overlap:
        raise BulkEnrollmentError(
            status_code=400,
            detail="A source class cannot have both a class_mapping and an exit_disposition",
        )

    all_mapping_class_ids = (
        {m.source_class_id for m in class_mappings}
        | {m.target_class_id for m in class_mappings}
        | {d.source_class_id for d in exit_dispositions}
    )
    classes_result = await db.execute(select(SchoolClass).where(SchoolClass.id.in_(all_mapping_class_ids)))
    classes_by_id = {c.id: c for c in classes_result.scalars().all()}
    missing_classes = [cid for cid in all_mapping_class_ids if cid not in classes_by_id]
    if missing_classes:
        raise BulkEnrollmentError(
            status_code=404, detail="One or more classes in class_mappings/exit_dispositions were not found"
        )

    mapping_by_source_class: dict[uuid.UUID, SchoolClass] = {}
    for mapping in class_mappings:
        source_class = classes_by_id[mapping.source_class_id]
        target_class = classes_by_id[mapping.target_class_id]
        if source_class.school_id != school_id or source_class.academic_year_id != source_year_id:
            raise BulkEnrollmentError(
                status_code=400, detail="A source class in class_mappings does not belong to the source academic year"
            )
        if target_class.school_id != school_id or target_class.academic_year_id != target_year_id:
            raise BulkEnrollmentError(
                status_code=400, detail="A target class in class_mappings does not belong to the target academic year"
            )
        mapping_by_source_class[source_class.id] = target_class

    exit_disposition_by_source_class: dict[uuid.UUID, StudentExitDisposition] = {}
    for disposition in exit_dispositions:
        source_class = classes_by_id[disposition.source_class_id]
        if source_class.school_id != school_id or source_class.academic_year_id != source_year_id:
            raise BulkEnrollmentError(
                status_code=400,
                detail="A source class in exit_dispositions does not belong to the source academic year",
            )
        exit_disposition_by_source_class[source_class.id] = disposition

    # --- Élèves sélectionnés ----------------------------------------------------------------------
    unique_student_ids = list(dict.fromkeys(student_ids))
    students_result = await db.execute(select(Student).where(Student.id.in_(unique_student_ids)))
    found_students = {s.id: s for s in students_result.scalars().all()}
    missing_students = [sid for sid in unique_student_ids if sid not in found_students]
    if missing_students:
        raise BulkEnrollmentError(status_code=404, detail="One or more students were not found")

    students = [found_students[sid] for sid in unique_student_ids]
    wrong_school = [s.id for s in students if s.school_id != school_id]
    if wrong_school:
        raise BulkEnrollmentError(
            status_code=400, detail="All students must belong to the school of the source/target academic years"
        )

    # --- Inscriptions SOURCE (doivent exister et être ACTIVE) -------------------------------------
    source_enroll_result = await db.execute(
        select(StudentEnrollment).where(
            StudentEnrollment.student_id.in_(unique_student_ids),
            StudentEnrollment.academic_year_id == source_year_id,
        )
    )
    source_enrollment_by_student = {e.student_id: e for e in source_enroll_result.scalars().all()}
    not_actively_enrolled = [
        s.id
        for s in students
        if source_enrollment_by_student.get(s.id) is None or source_enrollment_by_student[s.id].status != "ACTIVE"
    ]
    if not_actively_enrolled:
        raise BulkEnrollmentError(
            status_code=400,
            detail="One or more students are not actively enrolled in the source academic year",
        )

    # --- Inscriptions CIBLE déjà existantes (jamais touchées par cette opération) -----------------
    target_enroll_result = await db.execute(
        select(StudentEnrollment.student_id).where(
            StudentEnrollment.student_id.in_(unique_student_ids),
            StudentEnrollment.academic_year_id == target_year_id,
        )
    )
    already_enrolled_ids = {row[0] for row in target_enroll_result.all()}

    # --- Sorties déjà existantes (jamais dupliquées — UNIQUE(student_id, academic_year_id)) -------
    existing_exit_result = await db.execute(
        select(StudentExit.student_id).where(
            StudentExit.student_id.in_(unique_student_ids), StudentExit.academic_year_id == source_year_id
        )
    )
    already_exited_ids = {row[0] for row in existing_exit_result.all()}

    # --- Catégorisation ---------------------------------------------------------------------------
    to_create: list[tuple[Student, SchoolClass, str]] = []
    to_create_exits: list[tuple[Student, StudentExitDisposition]] = []
    already_enrolled_count = 0
    exit_count = 0
    unprocessed_no_target_class_count = 0
    exit_counts_by_type: dict[str, int] = {}
    incoming_by_target_class: dict[uuid.UUID, int] = {}

    for student in students:
        if student.id in already_enrolled_ids:
            already_enrolled_count += 1
            continue
        source_enrollment = source_enrollment_by_student[student.id]
        mapped_target_class = mapping_by_source_class.get(source_enrollment.class_id)
        if mapped_target_class is not None:
            source_class = classes_by_id[source_enrollment.class_id]
            promotion_type = (
                "REPEATED" if mapped_target_class.education_level_id == source_class.education_level_id else "PROMOTED"
            )
            to_create.append((student, mapped_target_class, promotion_type))
            incoming_by_target_class[mapped_target_class.id] = (
                incoming_by_target_class.get(mapped_target_class.id, 0) + 1
            )
            continue

        matched_disposition = exit_disposition_by_source_class.get(source_enrollment.class_id)
        if matched_disposition is not None:
            exit_count += 1
            exit_counts_by_type[matched_disposition.exit_type] = (
                exit_counts_by_type.get(matched_disposition.exit_type, 0) + 1
            )
            if student.id not in already_exited_ids:
                to_create_exits.append((student, matched_disposition))
            continue

        unprocessed_no_target_class_count += 1

    promoted_count = sum(1 for _, _, promotion_type in to_create if promotion_type == "PROMOTED")
    repeated_count = sum(1 for _, _, promotion_type in to_create if promotion_type == "REPEATED")
    no_target_class_count = exit_count + unprocessed_no_target_class_count

    # --- Verrouillage + capacité, PAR classe cible concernée --------------------------------------
    # Ordre trié stable (UUID) : plusieurs classes cibles sont verrouillées dans CETTE opération —
    # un ordre cohérent entre toutes les transactions concurrentes évite les interblocages, même
    # principe que le verrou mono-classe de l'affectation en masse (Sprint précédent).
    target_class_ids_involved = sorted(incoming_by_target_class.keys())
    if not dry_run and target_class_ids_involved:
        await db.execute(
            select(SchoolClass.id)
            .where(SchoolClass.id.in_(target_class_ids_involved))
            .order_by(SchoolClass.id)
            .with_for_update()
        )

    class_previews: list[TargetClassPreview] = []
    blocking_errors: list[str] = []
    for target_class_id in target_class_ids_involved:
        preview_class = classes_by_id[target_class_id]
        active_count_result = await db.execute(
            select(func.count()).select_from(StudentEnrollment).where(
                StudentEnrollment.class_id == target_class_id, StudentEnrollment.status == "ACTIVE"
            )
        )
        active_enrollment_count = active_count_result.scalar_one()
        incoming_count = incoming_by_target_class[target_class_id]

        available_places: int | None = None
        if preview_class.capacity is not None:
            computed_available_places = preview_class.capacity - active_enrollment_count
            available_places = computed_available_places
            if incoming_count > computed_available_places:
                blocking_errors.append(
                    f"La classe {preview_class.name} ne dispose que de {computed_available_places} "
                    f"place(s) disponible(s) pour {incoming_count} élève(s)."
                )
        class_previews.append(
            TargetClassPreview(
                target_class_id=target_class_id,
                target_class_name=preview_class.name,
                capacity=preview_class.capacity,
                active_enrollment_count=active_enrollment_count,
                incoming_count=incoming_count,
                available_places=available_places,
            )
        )

    if unprocessed_no_target_class_count > 0:
        # Bloquant — section 5/11 : confirmer doit rester impossible tant qu'un élève sélectionné
        # n'a ni classe cible ni disposition de sortie explicite (jamais un "oubli" silencieux).
        blocking_errors.append(
            f"{unprocessed_no_target_class_count} élève(s) n'ont ni classe cible ni disposition de sortie."
        )

    if dry_run:
        # Aperçu : la liste `blocking_errors` est affichée telle quelle par le frontend (une entrée
        # par classe cible en déficit de capacité, ou pour les élèves non traités) — jamais une
        # exception, c'est le but même de l'aperçu. Aucune mutation dans tous les cas (dry_run).
        return StudentBulkPromotionOut(
            source_academic_year_id=source_year_id,
            target_academic_year_id=target_year_id,
            selected_count=len(unique_student_ids),
            promoted_count=promoted_count,
            repeated_count=repeated_count,
            already_enrolled_count=already_enrolled_count,
            no_target_class_count=no_target_class_count,
            exit_count=exit_count,
            unprocessed_no_target_class_count=unprocessed_no_target_class_count,
            exit_counts_by_type=exit_counts_by_type,
            class_previews=class_previews,
            blocking_errors=blocking_errors,
            students=[],
        )

    if blocking_errors:
        # Appel réel : jamais de mutation partielle. Le backend revalide systématiquement la
        # capacité et le traitement complet de la sélection (jamais de confiance aveugle en un
        # aperçu côté frontend potentiellement obsolète) — cohérent avec le 409 de l'affectation
        # en masse mono-classe (Sprint précédent).
        raise BulkEnrollmentError(status_code=409, detail="; ".join(blocking_errors))

    for student, enrollment_target_class, promotion_type in to_create:
        db.add(
            StudentEnrollment(
                id=uuid.uuid4(),
                school_id=school_id,
                organization_id=organization_id,
                student_id=student.id,
                class_id=enrollment_target_class.id,
                academic_year_id=target_year_id,
                enrollment_date=enrollment_date,
                status="ACTIVE",
                promotion_type=promotion_type,
            )
        )
    for student, disposition in to_create_exits:
        db.add(
            StudentExit(
                id=uuid.uuid4(),
                school_id=school_id,
                organization_id=organization_id,
                student_id=student.id,
                academic_year_id=source_year_id,
                exit_type=disposition.exit_type,
                reason=disposition.reason,
                exit_date=enrollment_date,
                created_by=created_by,
            )
        )

    # PR #14 — jamais en dry_run (déjà retourné plus haut) ni sur un commit bloqué (l'exception
    # ci-dessus a déjà levé avant ce point) ; même transaction que les mutations ci-dessus.
    await audit_service.record_audit_event(
        db,
        school_id=school_id,
        organization_id=organization_id,
        actor_user_id=created_by,
        action=audit_service.ACTION_STUDENTS_BULK_PROMOTED,
        entity_type=audit_service.ENTITY_STUDENT_PROMOTION,
        entity_id=source_year_id,
        summary=(
            f"Promotion en masse : {promoted_count} promu(s), {repeated_count} redoublant(s), "
            f"{exit_count} sortant(s), {already_enrolled_count} déjà inscrit(s)"
        ),
        metadata={
            "source_academic_year_id": str(source_year_id),
            "target_academic_year_id": str(target_year_id),
            "promoted_count": promoted_count,
            "repeated_count": repeated_count,
            "already_enrolled_count": already_enrolled_count,
            "exit_count": exit_count,
            "exit_counts_by_type": exit_counts_by_type,
        },
    )

    await db.flush()
    for student, _, _ in to_create:
        await db.refresh(student)
    await db.commit()

    return StudentBulkPromotionOut(
        source_academic_year_id=source_year_id,
        target_academic_year_id=target_year_id,
        selected_count=len(unique_student_ids),
        promoted_count=promoted_count,
        repeated_count=repeated_count,
        already_enrolled_count=already_enrolled_count,
        no_target_class_count=no_target_class_count,
        exit_count=exit_count,
        unprocessed_no_target_class_count=unprocessed_no_target_class_count,
        exit_counts_by_type=exit_counts_by_type,
        class_previews=class_previews,
        blocking_errors=blocking_errors,
        students=[StudentOut.model_validate(student) for student, _, _ in to_create],
    )
