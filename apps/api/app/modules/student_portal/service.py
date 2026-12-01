"""Espace élève (2026-12-01, migration 0039).

Choix de l'exploitant : l'élève voit ses notes et moyennes, et ses frais scolaires (pas ses
présences ni ses bulletins) ; il reçoit les annonces qui lui sont destinées.

Seul point de contrôle d'accès de l'espace : `get_own_student`. L'élève n'accède qu'à LA fiche
reliée à son compte (`students.user_id`), posée par l'administrateur de son école. La lecture passe
par le contexte tenant normal du compte : son rôle STUDENT lui donne l'organisation de son école, et
la policy RLS des tables scolaires reste appliquée. Une école désactivée par la plateforme
(schools/status.py) ne sert plus rien.
"""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academics.models import AcademicTerm, ClassSubject, SchoolClass, Subject
from app.modules.grades.models import StudentSubjectAverage, StudentTermAverage
from app.modules.schools.models import School
from app.modules.student_portal.schemas import (
    StudentGradesOut,
    StudentProfileOut,
    StudentSubjectGradeOut,
    StudentTermGradeOut,
)
from app.modules.students.models import Student, StudentEnrollment

NO_STUDENT_DETAIL = (
    "Aucune fiche d'élève n'est reliée à ce compte. Contactez l'administration de votre école."
)


async def get_own_student(db: AsyncSession, user_id: uuid.UUID) -> Student:
    student = await db.scalar(
        select(Student)
        .join(School, School.id == Student.school_id)
        .where(Student.user_id == user_id, School.deactivated_at.is_(None))
    )
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NO_STUDENT_DETAIL)
    return student


async def profile(db: AsyncSession, student: Student) -> StudentProfileOut:
    school_name = await db.scalar(select(School.name).where(School.id == student.school_id))
    class_name = await db.scalar(
        select(SchoolClass.name)
        .join(StudentEnrollment, StudentEnrollment.class_id == SchoolClass.id)
        .where(StudentEnrollment.student_id == student.id, StudentEnrollment.status == "ACTIVE")
        .order_by(StudentEnrollment.enrollment_date.desc())
        .limit(1)
    )
    return StudentProfileOut(
        student_id=student.id,
        first_name=student.first_name,
        last_name=student.last_name,
        matricule=student.matricule,
        school_name=school_name or "",
        class_name=class_name,
    )


async def grades(db: AsyncSession, student: Student) -> StudentGradesOut:
    """Mêmes moyennes que la vue parent (grades, Phase 4 — aucun recalcul), avec les noms."""
    term_rows = (
        await db.execute(
            select(StudentTermAverage, AcademicTerm.name)
            .join(AcademicTerm, AcademicTerm.id == StudentTermAverage.academic_term_id)
            .where(StudentTermAverage.student_id == student.id)
            .order_by(AcademicTerm.start_date.desc())
        )
    ).all()
    subject_rows = (
        await db.execute(
            select(StudentSubjectAverage, Subject.name, AcademicTerm.name)
            .join(ClassSubject, ClassSubject.id == StudentSubjectAverage.class_subject_id)
            .join(Subject, Subject.id == ClassSubject.subject_id)
            .join(AcademicTerm, AcademicTerm.id == StudentSubjectAverage.academic_term_id)
            .where(StudentSubjectAverage.student_id == student.id)
            .order_by(AcademicTerm.start_date.desc(), Subject.name)
        )
    ).all()
    return StudentGradesOut(
        terms=[
            StudentTermGradeOut(
                academic_term_id=row.academic_term_id,
                term_name=term_name,
                average=row.average,
                rank=row.rank,
            )
            for row, term_name in term_rows
        ],
        subjects=[
            StudentSubjectGradeOut(
                academic_term_id=row.academic_term_id,
                term_name=term_name,
                subject_name=subject_name,
                average=row.average,
                rank=row.rank,
                appreciation=row.appreciation,
            )
            for row, subject_name, term_name in subject_rows
        ],
    )
