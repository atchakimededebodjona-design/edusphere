"""suspension d'un partenaire par la plateforme : traçabilité (2026-12-01)

Strictement additive : aucune migration précédente modifiée, aucune donnée existante réécrite.

`partners.status` (ACTIVE / SUSPENDED, migration 0023) existait déjà, et la règle aussi : un
partenaire suspendu ne peut plus utiliser son espace (partners/service.py::get_own_partner) et
aucune commission n'est créée pendant la suspension (commissions/service.py). Il manquait le moyen de
suspendre depuis la plateforme. Comme pour le taux de commission (0031), la fiche d'un partenaire n'a
pas d'école, donc pas d'entrée possible dans `audit_logs` : le changement est tracé sur la fiche.

1. `partners.status_updated_at` (TIMESTAMPTZ, NULL tant que le statut n'a jamais changé).
2. `partners.status_updated_by` (UUID → users.id, ON DELETE SET NULL).

Downgrade : suppression des deux colonnes (le statut lui-même reste).

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0037"
down_revision: Union[str, None] = "0036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "partners", sa.Column("status_updated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "partners",
        sa.Column(
            "status_updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("partners", "status_updated_by")
    op.drop_column("partners", "status_updated_at")
