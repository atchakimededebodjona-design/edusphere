"""Emploi du temps (2026-12-01, migration 0040) — semaine type par classe, répétée toute l'année.

Écriture : `timetable.manage` (administration, direction). Lecture d'ensemble : `timetable.read`.
Enseignant, parent et élève lisent seulement ce qui les concerne, par leurs propres contrôles
d'accès (teacher/service.py, parent/service.py, student_portal/service.py) — aucun n'a besoin d'une
permission scolaire. Toutes les lectures passent par le contexte tenant normal (RLS par
organisation, table `timetable_entries`).

Conflits refusés (409) : une classe, un enseignant ou une salle ne peuvent pas avoir deux cours qui
se chevauchent le même jour de la même année. Vérifiés sous un verrou par école, pour que deux
saisies simultanées ne créent pas de chevauchement.
"""

import uuid
from datetime import time

from fastapi import HTTPException, status
from sqlalchemy import and_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.tenancy import apply_tenant_context
from app.modules.academics.models import (
    AcademicYear,
    ClassSubject,
    Room,
    SchoolClass,
    Subject,
    TeacherAssignment,
)
from app.modules.schools.models import School
from app.modules.students.models import StudentEnrollment
from app.modules.timetable.models import TimetableEntry
from app.modules.timetable.schemas import TimetableEntryOut, TimetableEntryWrite, TimetableOut
from app.modules.users.models import User

DAY_NAMES = ("", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi")


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


def _select():
    return (
        select(TimetableEntry, SchoolClass.name, Subject.name, User.full_name, Room.name)
        .join(SchoolClass, SchoolClass.id == TimetableEntry.class_id)
        .join(ClassSubject, ClassSubject.id == TimetableEntry.class_subject_id)
        .join(Subject, Subject.id == ClassSubject.subject_id)
        .outerjoin(User, User.id == TimetableEntry.teacher_user_id)
        .outerjoin(Room, Room.id == TimetableEntry.room_id)
    )


async def _entries(db: AsyncSession, *conditions: ColumnElement[bool]) -> list[TimetableEntryOut]:
    rows = (
        await db.execute(
            _select()
            .where(*conditions)
            .order_by(TimetableEntry.day_of_week, TimetableEntry.start_time, SchoolClass.name)
        )
    ).all()
    return [
        TimetableEntryOut(
            id=entry.id,
            day_of_week=entry.day_of_week,
            start_time=_hhmm(entry.start_time),
            end_time=_hhmm(entry.end_time),
            academic_year_id=entry.academic_year_id,
            class_id=entry.class_id,
            class_name=class_name,
            class_subject_id=entry.class_subject_id,
            subject_name=subject_name,
            teacher_user_id=entry.teacher_user_id,
            teacher_name=teacher_name,
            room_id=entry.room_id,
            room_name=room_name,
        )
        for entry, class_name, subject_name, teacher_name, room_name in rows
    ]


async def current_year_id(db: AsyncSession, school_id: uuid.UUID) -> uuid.UUID | None:
    """Année marquée « en cours » ; à défaut, la plus récente de l'école."""
    year_id = await db.scalar(
        select(AcademicYear.id).where(
            AcademicYear.school_id == school_id, AcademicYear.is_current.is_(True)
        )
    )
    if year_id is None:
        year_id = await db.scalar(
            select(AcademicYear.id)
            .where(AcademicYear.school_id == school_id)
            .order_by(AcademicYear.start_date.desc())
            .limit(1)
        )
    return year_id


# --- Lectures ----------------------------------------------------------------------------------------
async def school_timetable(
    db: AsyncSession,
    school_id: uuid.UUID,
    academic_year_id: uuid.UUID | None,
    class_id: uuid.UUID | None = None,
    teacher_user_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
) -> TimetableOut:
    year_id = academic_year_id or await current_year_id(db, school_id)
    if year_id is None:
        return TimetableOut(academic_year_id=None, entries=[])
    conditions = [TimetableEntry.school_id == school_id, TimetableEntry.academic_year_id == year_id]
    if class_id is not None:
        conditions.append(TimetableEntry.class_id == class_id)
    if teacher_user_id is not None:
        conditions.append(TimetableEntry.teacher_user_id == teacher_user_id)
    if room_id is not None:
        conditions.append(TimetableEntry.room_id == room_id)
    return TimetableOut(academic_year_id=year_id, entries=await _entries(db, *conditions))


async def student_timetable(db: AsyncSession, student_id: uuid.UUID) -> TimetableOut:
    """Semaine type de la classe où l'élève est inscrit (inscription active la plus récente)."""
    school_class = await db.scalar(
        select(SchoolClass)
        .join(StudentEnrollment, StudentEnrollment.class_id == SchoolClass.id)
        .where(StudentEnrollment.student_id == student_id, StudentEnrollment.status == "ACTIVE")
        .order_by(StudentEnrollment.enrollment_date.desc())
        .limit(1)
    )
    if school_class is None:
        return TimetableOut(academic_year_id=None, entries=[])
    return TimetableOut(
        academic_year_id=school_class.academic_year_id,
        entries=await _entries(db, TimetableEntry.class_id == school_class.id),
    )


async def teacher_timetable(
    db: AsyncSession, user_id: uuid.UUID, school_ids: set[uuid.UUID]
) -> TimetableOut:
    """Cours de l'enseignant dans ses écoles (périmètre de teacher/service.py), année en cours."""
    year_ids = [
        year_id for school_id in school_ids if (year_id := await current_year_id(db, school_id))
    ]
    if not year_ids:
        return TimetableOut(academic_year_id=None, entries=[])
    entries = await _entries(
        db,
        TimetableEntry.teacher_user_id == user_id,
        TimetableEntry.school_id.in_(school_ids),
        TimetableEntry.academic_year_id.in_(year_ids),
    )
    return TimetableOut(
        academic_year_id=year_ids[0] if len(year_ids) == 1 else None, entries=entries
    )


# --- Écritures ---------------------------------------------------------------------------------------
async def _validate(
    db: AsyncSession, school: School, payload: TimetableEntryWrite
) -> tuple[SchoolClass, uuid.UUID | None]:
    class_subject = await db.get(ClassSubject, payload.class_subject_id)
    if class_subject is None or class_subject.school_id != school.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cette matière n'appartient à aucune classe de cette école.",
        )
    school_class = await db.get(SchoolClass, class_subject.class_id)
    if school_class is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Classe introuvable.")

    assigned = list(
        (
            await db.execute(
                select(TeacherAssignment.user_id).where(
                    TeacherAssignment.class_subject_id == class_subject.id
                )
            )
        )
        .scalars()
        .all()
    )
    teacher_id = payload.teacher_user_id
    if teacher_id is not None and teacher_id not in assigned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cet enseignant n'est pas affecté à cette matière dans cette classe (Mise en place, affectations).",
        )
    if teacher_id is None and len(assigned) == 1:
        teacher_id = assigned[0]  # un seul enseignant affecté : il est pris par défaut

    if payload.room_id is not None:
        room = await db.get(Room, payload.room_id)
        if room is None or room.school_id != school.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cette salle n'appartient pas à cette école.",
            )
    return school_class, teacher_id


async def _lock_school(db: AsyncSession, school_id: uuid.UUID) -> None:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"timetable:{school_id}"}
    )


async def _ensure_no_conflict(
    db: AsyncSession,
    school_class: SchoolClass,
    teacher_id: uuid.UUID | None,
    payload: TimetableEntryWrite,
    exclude_id: uuid.UUID | None,
) -> None:
    overlap = and_(
        TimetableEntry.school_id == school_class.school_id,
        TimetableEntry.academic_year_id == school_class.academic_year_id,
        TimetableEntry.day_of_week == payload.day_of_week,
        TimetableEntry.start_time < payload.end_time,
        TimetableEntry.end_time > payload.start_time,
    )
    if exclude_id is not None:
        overlap = and_(overlap, TimetableEntry.id != exclude_id)
    day = DAY_NAMES[payload.day_of_week]

    for clash in await _entries(db, overlap, TimetableEntry.class_id == school_class.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La classe {clash.class_name} a déjà {clash.subject_name} le {day} de {clash.start_time} à {clash.end_time}.",
        )
    if teacher_id is not None:
        for clash in await _entries(db, overlap, TimetableEntry.teacher_user_id == teacher_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{clash.teacher_name} a déjà cours avec la classe {clash.class_name} le {day} de {clash.start_time} à {clash.end_time}.",
            )
    if payload.room_id is not None:
        for clash in await _entries(db, overlap, TimetableEntry.room_id == payload.room_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"La salle {clash.room_name} est déjà occupée par la classe {clash.class_name} le {day} de {clash.start_time} à {clash.end_time}.",
            )


async def create_entry(
    db: AsyncSession, school: School, payload: TimetableEntryWrite, actor_id: uuid.UUID
) -> TimetableEntryOut:
    await _lock_school(db, school.id)
    school_class, teacher_id = await _validate(db, school, payload)
    await _ensure_no_conflict(db, school_class, teacher_id, payload, exclude_id=None)
    entry = TimetableEntry(
        id=uuid.uuid4(),
        school_id=school.id,
        organization_id=school.organization_id,
        academic_year_id=school_class.academic_year_id,
        class_id=school_class.id,
        class_subject_id=payload.class_subject_id,
        teacher_user_id=teacher_id,
        room_id=payload.room_id,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
        created_by=actor_id,
    )
    db.add(entry)
    await db.commit()
    await apply_tenant_context(db, actor_id)  # le contexte (SET LOCAL) a expiré avec la transaction
    return (await _entries(db, TimetableEntry.id == entry.id))[0]


async def update_entry(
    db: AsyncSession,
    school: School,
    entry: TimetableEntry,
    payload: TimetableEntryWrite,
    actor_id: uuid.UUID,
) -> TimetableEntryOut:
    await _lock_school(db, school.id)
    school_class, teacher_id = await _validate(db, school, payload)
    await _ensure_no_conflict(db, school_class, teacher_id, payload, exclude_id=entry.id)
    entry.academic_year_id = school_class.academic_year_id
    entry.class_id = school_class.id
    entry.class_subject_id = payload.class_subject_id
    entry.teacher_user_id = teacher_id
    entry.room_id = payload.room_id
    entry.day_of_week = payload.day_of_week
    entry.start_time = payload.start_time
    entry.end_time = payload.end_time
    entry_id = entry.id
    await db.commit()
    await apply_tenant_context(db, actor_id)
    return (await _entries(db, TimetableEntry.id == entry_id))[0]
