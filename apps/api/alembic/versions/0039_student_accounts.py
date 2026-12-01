"""compte élève relié à sa fiche (2026-12-01)

Strictement additive : aucune migration précédente modifiée, aucune donnée existante réécrite.

Le rôle STUDENT existe depuis la Phase 1, mais aucun compte n'était relié à une fiche d'élève : un
compte « Élève » n'ouvrait donc rien. Choix de l'exploitant (2026-12-01) : l'élève voit ses notes et
moyennes, et ses frais scolaires ; il reçoit les annonces qui lui sont destinées.

1. `students.user_id` (UUID → users.id, ON DELETE SET NULL, NULL = pas de compte).
2. Index unique partiel `uq_students_user_id` (WHERE user_id IS NOT NULL) : un compte = une fiche.

Le lien est posé par l'administrateur de l'école (POST /students/{id}/account), jamais par l'élève.
La table `students` garde sa policy RLS par organisation, inchangée.

Downgrade : index puis colonne (les comptes élèves restent, sans fiche reliée).

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0039"
down_revision: Union[str, None] = "0038"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "students",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_students_user_id"),
            nullable=True,
        ),
    )
    op.create_index(
        "uq_students_user_id",
        "students",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_students_user_id", table_name="students")
    op.drop_constraint("fk_students_user_id", "students", type_="foreignkey")
    op.drop_column("students", "user_id")
