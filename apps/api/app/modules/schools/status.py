"""Désactivation d'une école par la plateforme (2026-12-01, migration 0038) — règles communes.

Choix de l'exploitant : « accès bloqué ». Une école désactivée (`schools.deactivated_at` renseigné)
n'est plus accessible à ses comptes ; ses données restent et elle se réactive. Les contrôles :

- **droits** (`app/core/permissions.py`) : aucune permission ni aucun rôle ne s'applique plus à cette
  école, sauf les rôles globaux de la plateforme ;
- **connexion et renouvellement de session** (`auth/service.py`) : refusés à un compte dont aucun rôle
  n'est encore utilisable (`has_usable_role`) ; un compte qui a aussi un rôle dans une école en service
  garde l'accès à celle-ci ;
- **/auth/me, liste des écoles, espaces parent et enseignant** : l'école n'y apparaît plus ;
- **relances automatiques** (frais en retard, abonnement) : l'école est ignorée.

Ce contrôle RESTREINT l'accès et ne remplace rien : l'isolation par organisation (RLS) et les
contrôles par école restent appliqués tels quels.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.rbac.models import UserRole
from app.modules.schools.models import School

# Annoncé seulement avec le BON mot de passe, comme un compte désactivé (auth/service.py).
DEACTIVATED_SCHOOL_DETAIL = "L'accès à votre école est suspendu sur EduLinkage. Contactez l'administration de votre école ou EduLinkage."


async def is_school_deactivated(db: AsyncSession, school_id: uuid.UUID) -> bool:
    """True si l'école existe, est visible dans le contexte courant, et a été désactivée."""
    return await db.scalar(select(School.deactivated_at).where(School.id == school_id)) is not None


async def has_usable_role(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """True si au moins un rôle du compte reste utilisable :
    - un rôle global (plateforme, partenaire) ;
    - un rôle scopé à une école en service ;
    - un rôle couvrant toute une organisation qui a encore une école en service (ou aucune école).

    Un compte sans aucun rôle garde le comportement d'avant (rien n'est refusé ici). À appeler dans
    un contexte où les rôles et les écoles du compte sont lisibles (contexte tenant du compte, ou
    contexte plateforme)."""
    rows = (
        await db.execute(
            select(UserRole.organization_id, UserRole.school_id).where(UserRole.user_id == user_id)
        )
    ).all()
    if not rows:
        return True
    if any(org_id is None and school_id is None for org_id, school_id in rows):
        return True

    school_ids = {school_id for _, school_id in rows if school_id is not None}
    if school_ids:
        active = await db.scalar(
            select(func.count())
            .select_from(School)
            .where(School.id.in_(school_ids), School.deactivated_at.is_(None))
        )
        if active:
            return True

    org_ids = {org_id for org_id, school_id in rows if org_id is not None and school_id is None}
    if org_ids:
        counts = (
            await db.execute(
                select(
                    func.count(School.id),
                    func.count(School.id).filter(School.deactivated_at.is_(None)),
                ).where(School.organization_id.in_(org_ids))
            )
        ).one()
        total, active = int(counts[0]), int(counts[1])
        if active > 0 or total == 0:
            return True
    return False
