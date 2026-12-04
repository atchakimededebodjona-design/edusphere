"""date du choix du mot de passe, pour distinguer « En attente » et « Actif » (2026-12-04)

Strictement additive : aucune migration précédente modifiée.

Un compte créé par invitation reçoit un mot de passe aléatoire que personne ne connaît, et un lien par
e-mail. Tant que le titulaire n'a pas choisi le sien, le compte existe mais ne peut pas servir. Rien ne
permettait de le voir : la plateforme affichait « Actif » dès la création.

1. `users.password_set_at` (TIMESTAMPTZ, NULL = jamais de mot de passe connu de quelqu'un). Renseignée quand
   le titulaire choisit son mot de passe par un lien (auth/service.py::reset_password), ou à la création
   quand la plateforme en donne un.
2. Comptes existants, par ordre de preuve : dernier lien utilisé, sinon dernière connexion, sinon date de
   création si le compte n'a jamais reçu de lien (mot de passe donné à la création). Sinon NULL.

Downgrade : suppression de la colonne.

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: Union[str, None] = "0040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_set_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE users u SET password_set_at = COALESCE(
            (SELECT max(t.used_at) FROM password_reset_tokens t WHERE t.user_id = u.id),
            u.last_login_at,
            CASE WHEN NOT EXISTS (SELECT 1 FROM password_reset_tokens t WHERE t.user_id = u.id) THEN u.created_at END
        )
        WHERE u.deleted_at IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("users", "password_set_at")
