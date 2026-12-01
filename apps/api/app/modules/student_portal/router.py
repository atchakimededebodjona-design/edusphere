"""Compte élève (administration de l'école) et espace élève (2026-12-01, migration 0039)."""

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.permissions import CurrentUser, DbSession, ensure_permission
from app.core.tenancy import apply_tenant_context
from app.modules.fees import service as fees_service
from app.modules.fees.schemas import FinancialSummaryOut
from app.modules.schools.models import School
from app.modules.student_portal import service
from app.modules.student_portal.schemas import (
    StudentAccountCreate,
    StudentAccountCreated,
    StudentAccountOut,
    StudentGradesOut,
    StudentProfileOut,
)
from app.modules.students.models import Student
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.modules.users.schemas import UserCreateRequest

router = APIRouter()

ALREADY_LINKED_DETAIL = "Cet élève a déjà un compte."
ACCOUNT_TAKEN_DETAIL = "Ce compte est déjà relié à la fiche d'un autre élève."


async def _student_and_school(db: DbSession, student_id: uuid.UUID) -> tuple[Student, School]:
    student = await db.get(Student, student_id)
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    school = await db.get(School, student.school_id)
    if school is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School not found")
    return student, school


def _account_out(user: User) -> StudentAccountOut:
    return StudentAccountOut(
        user_id=user.id, email=user.email, full_name=user.full_name, is_active=user.is_active
    )


# --- Administration : compte de l'élève, depuis sa fiche --------------------------------------------
@router.get("/students/{student_id}/account", response_model=StudentAccountOut | None)
async def get_student_account(
    student_id: uuid.UUID, db: DbSession, current_user: CurrentUser
) -> StudentAccountOut | None:
    student, school = await _student_and_school(db, student_id)
    await ensure_permission(
        db,
        current_user,
        "students.read",
        organization_id=school.organization_id,
        school_id=school.id,
    )
    if student.user_id is None:
        return None
    user = await db.get(User, student.user_id)
    return _account_out(user) if user is not None else None


@router.post(
    "/students/{student_id}/account",
    response_model=StudentAccountCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_student_account(
    student_id: uuid.UUID, payload: StudentAccountCreate, db: DbSession, current_user: CurrentUser
) -> StudentAccountCreated:
    """Crée le compte « Élève » (ou rattache une adresse qui a déjà un compte dans l'organisation) et
    le relie à la fiche. Mêmes règles que l'écran « Utilisateurs » : `users.manage` sur l'école, et
    administrateur de l'école seulement pour un rôle Élève (users/service.py)."""
    student, school = await _student_and_school(db, student_id)
    await ensure_permission(
        db,
        current_user,
        "users.manage",
        organization_id=school.organization_id,
        school_id=school.id,
    )
    if student.user_id is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ALREADY_LINKED_DETAIL)

    request = UserCreateRequest(
        email=payload.email,
        full_name=f"{student.first_name} {student.last_name}",
        phone=payload.phone,
        school_id=school.id,
        role_code="STUDENT",
    )
    user, _roles, dev_reset_token = await users_service.create_or_attach_user(
        db, school, request, current_user.id
    )
    # create_or_attach_user a validé sa transaction : le contexte tenant (SET LOCAL) a expiré avec
    # elle. Reposé avant de relire et de modifier la fiche, qui reste protégée par RLS.
    await apply_tenant_context(db, current_user.id)

    current = await db.get(Student, student_id)
    if current is None:  # supprimé entre-temps
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    if (
        await db.scalar(
            select(Student.id).where(Student.user_id == user.id, Student.id != current.id)
        )
        is not None
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ACCOUNT_TAKEN_DETAIL)
    current.user_id = user.id
    user_id = user.id
    try:
        await db.commit()
    except IntegrityError as exc:  # index unique partiel uq_students_user_id (course concurrente)
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=ACCOUNT_TAKEN_DETAIL
        ) from exc
    linked = await db.get(User, user_id)
    if linked is None:  # pragma: no cover — le compte vient d'être créé ou rattaché
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return StudentAccountCreated(account=_account_out(linked), dev_reset_token=dev_reset_token)


@router.delete("/students/{student_id}/account", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_student_account(
    student_id: uuid.UUID, db: DbSession, current_user: CurrentUser
) -> Response:
    """Retire le lien entre la fiche et le compte. Le compte existe toujours (le désactiver se fait
    dans « Utilisateurs ») mais n'ouvre plus rien."""
    student, school = await _student_and_school(db, student_id)
    await ensure_permission(
        db,
        current_user,
        "users.manage",
        organization_id=school.organization_id,
        school_id=school.id,
    )
    await users_service.ensure_school_admin_for_family_role(db, current_user.id, school, "STUDENT")
    if student.user_id is not None:
        student.user_id = None
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Espace élève ----------------------------------------------------------------------------------
@router.get("/student/me", response_model=StudentProfileOut)
async def get_my_profile(db: DbSession, current_user: CurrentUser) -> StudentProfileOut:
    student = await service.get_own_student(db, current_user.id)
    return await service.profile(db, student)


@router.get("/student/grades", response_model=StudentGradesOut)
async def get_my_grades(db: DbSession, current_user: CurrentUser) -> StudentGradesOut:
    student = await service.get_own_student(db, current_user.id)
    return await service.grades(db, student)


@router.get("/student/fees", response_model=FinancialSummaryOut)
async def get_my_fees(db: DbSession, current_user: CurrentUser) -> FinancialSummaryOut:
    student = await service.get_own_student(db, current_user.id)
    return await fees_service.compute_financial_summary(db, student)
