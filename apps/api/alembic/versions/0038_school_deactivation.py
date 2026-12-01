"""désactivation d'une école par la plateforme (2026-12-01)

Strictement additive : aucune migration précédente modifiée, aucune donnée existante réécrite.

Choix de l'exploitant (2026-12-01) : « accès bloqué ». Une école désactivée n'est plus accessible
à ses comptes ; un compte rattaché seulement à elle ne peut plus se connecter ; un compte qui a aussi
un rôle dans une autre école garde l'accès à celle-ci. Les données restent, et l'école se réactive.

1. `schools.deactivated_at` (TIMESTAMPTZ, NULL = école en service).
2. `schools.deactivated_by` (UUID → users.id, ON DELETE SET NULL) : traçabilité.
3. Permission `platform.schools.manage` (SUPER_ADMIN, PLATFORM_OWNER).

Downgrade : permission, puis colonnes. Une école désactivée redevient alors accessible.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-01
"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.modules.rbac.seed import SCHOOLS_PLATFORM_PERMISSIONS, SCHOOLS_PLATFORM_ROLE_PERMISSIONS

revision: str = "0038"
down_revision: Union[str, None] = "0037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("schools", sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "schools",
        sa.Column(
            "deactivated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_schools_deactivated_by"),
            nullable=True,
        ),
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
            for code, text in SCHOOLS_PLATFORM_PERMISSIONS.items()
        ],
    )
    pairs = [
        f"('{role_code}', '{perm_code}')"
        for role_code, perm_codes in SCHOOLS_PLATFORM_ROLE_PERMISSIONS.items()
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
    codes_sql = ", ".join(f"'{code}'" for code in SCHOOLS_PLATFORM_PERMISSIONS)
    op.execute(
        "DELETE FROM role_permissions WHERE permission_id IN "
        f"(SELECT id FROM permissions WHERE code IN ({codes_sql}))"
    )
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes_sql})")
    op.drop_constraint("fk_schools_deactivated_by", "schools", type_="foreignkey")
    op.drop_column("schools", "deactivated_by")
    op.drop_column("schools", "deactivated_at")
