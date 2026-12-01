"""Emploi du temps (2026-12-01, migration 0040)."""

import uuid
from datetime import time

from pydantic import BaseModel, Field, model_validator


class TimetableEntryWrite(BaseModel):
    """Un cours de la semaine type. Jour : 1 = lundi … 6 = samedi. Heures au format HH:MM."""

    class_subject_id: uuid.UUID
    teacher_user_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    day_of_week: int = Field(ge=1, le=6)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def _ordered(self) -> "TimetableEntryWrite":
        if self.start_time >= self.end_time:
            raise ValueError("L'heure de fin doit être après l'heure de début.")
        return self


class TimetableEntryOut(BaseModel):
    id: uuid.UUID
    day_of_week: int
    start_time: str  # HH:MM
    end_time: str  # HH:MM
    academic_year_id: uuid.UUID
    class_id: uuid.UUID
    class_name: str
    class_subject_id: uuid.UUID
    subject_name: str
    teacher_user_id: uuid.UUID | None
    teacher_name: str | None
    room_id: uuid.UUID | None
    room_name: str | None


class TimetableOut(BaseModel):
    """Cours triés par jour puis par heure. `academic_year_id` : l'année affichée (None si l'école
    n'a encore aucune année scolaire)."""

    academic_year_id: uuid.UUID | None
    entries: list[TimetableEntryOut]
