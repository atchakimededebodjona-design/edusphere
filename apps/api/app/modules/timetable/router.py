"""Emploi du temps (2026-12-01, migration 0040) : vue d'ensemble et saisie pour l'école, lecture pour
l'enseignant (ses cours), le parent (chaque enfant) et l'élève (sa classe)."""

import uuid

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.core.permissions import CurrentUser, DbSession, ensure_permission
from app.modules.academics.models import ClassSubject
from app.modules.parent import service as parent_service
from app.modules.schools.models import School
from app.modules.student_portal import service as student_service
from app.modules.teacher import service as teacher_service
from app.modules.timetable import service
from app.modules.timetable.models import TimetableEntry
from app.modules.timetable.schemas import TimetableEntryOut, TimetableEntryWrite, TimetableOut

router = APIRouter()


async def _school(db: DbSession, school_id: uuid.UUID) -> School:
    school = await db.get(School, school_id)
    if school is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School not found")
    return school


# --- École : vue d'ensemble et saisie -----------------------------------------------------------------
@router.get("/timetable", response_model=TimetableOut)
async def get_school_timetable(
    db: DbSession,
    current_user: CurrentUser,
    school_id: uuid.UUID = Query(...),
    academic_year_id: uuid.UUID | None = Query(None),
    class_id: uuid.UUID | None = Query(None),
    teacher_user_id: uuid.UUID | None = Query(None),
    room_id: uuid.UUID | None = Query(None),
) -> TimetableOut:
    """Sans filtre : toute l'école (vue d'ensemble). Année par défaut : l'année en cours."""
    school = await _school(db, school_id)
    await ensure_permission(
        db,
        current_user,
        "timetable.read",
        organization_id=school.organization_id,
        school_id=school.id,
    )
    return await service.school_timetable(
        db, school.id, academic_year_id, class_id, teacher_user_id, room_id
    )


@router.post(
    "/timetable-entries", response_model=TimetableEntryOut, status_code=status.HTTP_201_CREATED
)
async def create_timetable_entry(
    payload: TimetableEntryWrite, db: DbSession, current_user: CurrentUser
) -> TimetableEntryOut:
    class_subject = await db.get(ClassSubject, payload.class_subject_id)
    if class_subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class subject not found")
    school = await _school(db, class_subject.school_id)
    await ensure_permission(
        db,
        current_user,
        "timetable.manage",
        organization_id=school.organization_id,
        school_id=school.id,
    )
    return await service.create_entry(db, school, payload, current_user.id)


async def _entry_for_manage(
    db: DbSession, current_user: CurrentUser, entry_id: uuid.UUID
) -> tuple[TimetableEntry, School]:
    entry = await db.get(TimetableEntry, entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Timetable entry not found"
        )
    school = await _school(db, entry.school_id)
    await ensure_permission(
        db,
        current_user,
        "timetable.manage",
        organization_id=school.organization_id,
        school_id=school.id,
    )
    return entry, school


@router.patch("/timetable-entries/{entry_id}", response_model=TimetableEntryOut)
async def update_timetable_entry(
    entry_id: uuid.UUID, payload: TimetableEntryWrite, db: DbSession, current_user: CurrentUser
) -> TimetableEntryOut:
    entry, school = await _entry_for_manage(db, current_user, entry_id)
    return await service.update_entry(db, school, entry, payload, current_user.id)


@router.delete("/timetable-entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_timetable_entry(
    entry_id: uuid.UUID, db: DbSession, current_user: CurrentUser
) -> Response:
    entry, _school_row = await _entry_for_manage(db, current_user, entry_id)
    await db.delete(entry)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Espaces enseignant, parent et élève ---------------------------------------------------------------
@router.get("/teacher/timetable", response_model=TimetableOut)
async def get_teacher_timetable(db: DbSession, current_user: CurrentUser) -> TimetableOut:
    """Ses propres heures de cours, dans les écoles de son périmètre (teacher/service.py)."""
    scope = await teacher_service.ensure_teacher(db, current_user)
    return await service.teacher_timetable(db, current_user.id, scope.school_ids)


@router.get("/parent/children/{student_id}/timetable", response_model=TimetableOut)
async def get_child_timetable(
    student_id: uuid.UUID, db: DbSession, current_user: CurrentUser
) -> TimetableOut:
    """Même contrôle que toutes les routes parent : l'élève doit être un de ses enfants, sinon 404."""
    student = await parent_service.get_child(db, current_user.id, student_id)
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    return await service.student_timetable(db, student.id)


@router.get("/student/timetable", response_model=TimetableOut)
async def get_my_timetable(db: DbSession, current_user: CurrentUser) -> TimetableOut:
    student = await student_service.get_own_student(db, current_user.id)
    return await service.student_timetable(db, student.id)
