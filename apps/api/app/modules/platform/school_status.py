"""Désactivation et réactivation d'une école par la plateforme (2026-12-01, migration 0038).

Les règles d'accès d'une école désactivée sont dans app/modules/schools/status.py. Ici : l'action
elle-même. À la désactivation, les comptes qui n'ont plus AUCUN rôle utilisable (rattachés seulement
à cette école, ou à son organisation sans autre école en service) perdent aussitôt leurs sessions et
leurs appareils de notification, comme un compte désactivé (platform/accounts.py). Les autres comptes
gardent leurs sessions : seule cette école leur devient inaccessible.
"""

import logging
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import set_platform_wide_context
from app.modules.audit.service import (
    ACTION_SCHOOL_DEACTIVATED,
    ACTION_SCHOOL_REACTIVATED,
    ENTITY_SCHOOL,
    record_audit_event,
)
from app.modules.platform.accounts import close_sessions_and_devices
from app.modules.rbac.models import UserRole
from app.modules.schools.models import School
from app.modules.schools.status import has_usable_role

logger = logging.getLogger(__name__)


async def set_school_deactivated(
    db: AsyncSession, actor_id: uuid.UUID, school_id: uuid.UUID, deactivated: bool
) -> tuple[School, int]:
    """Désactive ou réactive `school_id`. Répéter l'action est sans effet. Renvoie l'école et le
    nombre de comptes dont les sessions ont été fermées (0 à la réactivation)."""
    await set_platform_wide_context(db)
    school = (
        await db.execute(select(School).where(School.id == school_id).with_for_update())
    ).scalar_one_or_none()
    if school is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School not found")

    closed = 0
    now = datetime.now(timezone.utc)
    if deactivated and school.deactivated_at is None:
        school.deactivated_at = now
        school.deactivated_by = actor_id
        await db.flush()
        user_ids = (
            (
                await db.execute(
                    select(UserRole.user_id)
                    .where(
                        or_(
                            UserRole.school_id == school.id,
                            (UserRole.organization_id == school.organization_id)
                            & UserRole.school_id.is_(None),
                        )
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        for user_id in user_ids:
            if not await has_usable_role(db, user_id):
                await close_sessions_and_devices(db, user_id, now)
                closed += 1
        await record_audit_event(
            db,
            school_id=school.id,
            organization_id=school.organization_id,
            actor_user_id=actor_id,
            action=ACTION_SCHOOL_DEACTIVATED,
            entity_type=ENTITY_SCHOOL,
            entity_id=school.id,
            summary=f"École désactivée par la plateforme ; {closed} compte(s) déconnecté(s).",
        )
    elif not deactivated and school.deactivated_at is not None:
        school.deactivated_at = None
        school.deactivated_by = None
        await record_audit_event(
            db,
            school_id=school.id,
            organization_id=school.organization_id,
            actor_user_id=actor_id,
            action=ACTION_SCHOOL_REACTIVATED,
            entity_type=ENTITY_SCHOOL,
            entity_id=school.id,
            summary="École réactivée par la plateforme.",
        )
    await db.commit()
    await set_platform_wide_context(db)
    await db.refresh(school)
    logger.info(
        "École %s %s par la plateforme (par %s, %s compte(s) déconnecté(s)).",
        school.id,
        "désactivée" if deactivated else "réactivée",
        actor_id,
        closed,
    )
    return school, closed
