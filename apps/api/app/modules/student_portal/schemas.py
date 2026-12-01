"""Espace élève et compte élève (2026-12-01, migration 0039)."""

import uuid

from pydantic import BaseModel, EmailStr


class StudentAccountCreate(BaseModel):
    """Compte « Élève » créé (ou rattaché, si l'adresse a déjà un compte dans cette organisation)
    depuis la fiche de l'élève. Le nom du compte est celui de la fiche."""

    email: EmailStr
    phone: str | None = None


class StudentAccountOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    is_active: bool


class StudentAccountCreated(BaseModel):
    account: StudentAccountOut
    # Hors production seulement (même règle que POST /users) : lien de définition du mot de passe.
    dev_reset_token: str | None = None


class StudentProfileOut(BaseModel):
    student_id: uuid.UUID
    first_name: str
    last_name: str
    matricule: str
    school_name: str
    class_name: str | None


class StudentSubjectGradeOut(BaseModel):
    academic_term_id: uuid.UUID
    term_name: str
    subject_name: str
    average: float | None
    rank: int | None
    appreciation: str | None


class StudentTermGradeOut(BaseModel):
    academic_term_id: uuid.UUID
    term_name: str
    average: float | None
    rank: int | None


class StudentGradesOut(BaseModel):
    """Moyennes de l'élève, période la plus récente en premier, avec le nom des matières et des
    périodes (contrairement à la vue parent, qui ne renvoie que des identifiants)."""

    terms: list[StudentTermGradeOut]
    subjects: list[StudentSubjectGradeOut]
