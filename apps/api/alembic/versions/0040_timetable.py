"""emploi du temps : semaine type par classe (2026-12-01)

Strictement additive : aucune migration précédente modifiée, aucune donnée existante réécrite.

Choix de l'exploitant (2026-12-01) :
- une semaine type par classe, répétée toute l'année scolaire ;
- saisie par l'administration et la direction ;
- heures libres (début et fin de chaque cours) ;
- du lundi (1) au samedi (6).
L'élève voit l'emploi du temps de sa classe, le parent celui de chaque enfant, l'enseignant ses
propres cours, l'administration la vue d'ensemble.

1. Table `timetable_entries` (RLS `timetable_entries_tenant_isolation`, identique aux tables tenant) :
   un cours = une matière d'une classe (`class_subject_id`), un jour, une heure de début et de fin,
   l'enseignant (facultatif) et la salle (facultative, table `rooms` existante).
   - CHECK : jour entre 1 et 6, début avant la fin.
   - Les conflits (classe, enseignant ou salle déjà occupés) sont refusés par le service, sous un
     verrou par école (`pg_advisory_xact_lock`).
2. Permissions `timetable.read` (SCHOOL_ADMIN, DIRECTOR, STAFF, SUPER_ADMIN) et `timetable.manage`
   (SCHOOL_ADMIN, DIRECTOR, SUPER_ADMIN).

Downgrade : permissions, puis table.

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-01
"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.modules.rbac.seed import TIMETABLE_PERMISSIONS, TIMETABLE_ROLE_PERMISSIONS

revision: str = "0040"
down_revision: Union[str, None] = "0039"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "timetable_entries"


def _fk(name: str, target: str, ondelete: str, nullable: bool) -> sa.Column:
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _fk("school_id", "schools.id", "CASCADE", False),
        _fk("organization_id", "organizations.id", "CASCADE", False),
        _fk("academic_year_id", "academic_years.id", "CASCADE", False),
        _fk("class_id", "classes.id", "CASCADE", False),
        _fk("class_subject_id", "class_subjects.id", "CASCADE", False),
        _fk("teacher_user_id", "users.id", "SET NULL", True),
        _fk("room_id", "rooms.id", "SET NULL", True),
        sa.Column("day_of_week", sa.SmallInteger(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        _fk("created_by", "users.id", "SET NULL", True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("day_of_week BETWEEN 1 AND 6", name="ck_timetable_entries_day_of_week"),
        sa.CheckConstraint("start_time < end_time", name="ck_timetable_entries_time_order"),
    )
    op.create_index(
        "ix_timetable_entries_school_year_day",
        TABLE,
        ["school_id", "academic_year_id", "day_of_week"],
    )
    op.create_index("ix_timetable_entries_class_day", TABLE, ["class_id", "day_of_week"])
    op.create_index("ix_timetable_entries_teacher_day", TABLE, ["teacher_user_id", "day_of_week"])
    op.create_index("ix_timetable_entries_room_day", TABLE, ["room_id", "day_of_week"])

    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY {TABLE}_tenant_isolation ON {TABLE}
        USING (
            current_setting('app.is_platform_wide', true) = 'true'
            OR (
                COALESCE(current_setting('app.tenant_org_ids', true), '') <> ''
                AND organization_id = ANY(
                    string_to_array(current_setting('app.tenant_org_ids', true), ',')::uuid[]
                )
            )
        )
        """
    )

    permissions_table = sa.table(
        "permissions",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("code", sa.String),
        sa.column("description", sa.String),
    )
    op.bulk_insert(
        permissions_table,
        [
            {"id": uuid.uuid4(), "code": code, "description": text}
            for code, text in TIMETABLE_PERMISSIONS.items()
        ],
    )
    pairs = [
        f"('{role_code}', '{perm_code}')"
        for role_code, perm_codes in TIMETABLE_ROLE_PERMISSIONS.items()
        for perm_code in perm_codes
    ]
    op.execute(
        f"""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT roles.id, permissions.id
        FROM (VALUES {", ".join(pairs)}) AS pairs(role_code, perm_code)
        JOIN roles ON roles.code = pairs.role_code
        JOIN permissions ON permissions.code = pairs.perm_code
        """
    )


def downgrade() -> None:
    codes_sql = ", ".join(f"'{code}'" for code in TIMETABLE_PERMISSIONS)
    op.execute(
        "DELETE FROM role_permissions WHERE permission_id IN "
        f"(SELECT id FROM permissions WHERE code IN ({codes_sql}))"
    )
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes_sql})")
    op.execute(f"DROP POLICY IF EXISTS {TABLE}_tenant_isolation ON {TABLE}")
    op.drop_table(TABLE)
