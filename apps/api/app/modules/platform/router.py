import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from app.core.permissions import DbSession, require_permission, require_platform_admin
from app.core.tenancy import set_platform_wide_context
from app.modules.auth.schemas import UserOut
from app.modules.organizations.schemas import OrganizationOut
from app.modules.partners.models import ACQUISITION_SOURCE_PLATFORM_OWNER, Partner, PartnerSchoolEnrollment
from app.modules.platform import accounts, school_status, service
from app.modules.platform.schemas import (
    PlatformAccountDelete,
    PlatformAccountOut,
    PlatformAccountsPage,
    PlatformDashboardOut,
    PlatformOrganizationCreate,
    PlatformOrganizationCreated,
    PlatformOrganizationListItem,
    PlatformOrganizationSchoolsOut,
    PlatformOrganizationsPage,
    PlatformPartnerCreate,
    PlatformPartnerCreated,
    PlatformPartnerOut,
    PlatformPartnersPage,
    PlatformSchoolAdd,
    PlatformSchoolAdded,
    PlatformSchoolListItem,
    PlatformSchoolsPage,
)
from app.modules.schools.models import School
from app.modules.schools.schemas import SchoolOut
from app.modules.users.models import User

router = APIRouter()

PlatformAdmin = Annotated[User, Depends(require_platform_admin)]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


def _page_meta(page: int, page_size: int, total: int) -> dict[str, int]:
    return {"page": page, "page_size": page_size, "total": total, "total_pages": (total + page_size - 1) // page_size}


@router.get(
    "/platform/dashboard",
    response_model=PlatformDashboardOut,
    dependencies=[Depends(require_platform_admin)],
)
async def get_platform_dashboard(db: DbSession) -> PlatformDashboardOut:
    summary = await service.get_platform_dashboard_summary(db)
    return PlatformDashboardOut(**summary)


# Seul point d'entrée de création d'une organisation (remplace l'ancien POST /auth/register public).
# Contrôle d'autorisation côté backend via require_platform_admin : 401 sans token, 403 pour tout
# compte non plateforme (School Admin, Teacher, Parent...), 201 pour un platform admin.
# PR #17 — trace aussi la source d'acquisition (partner_school_enrollments, source "PLATFORM_OWNER").
@router.post(
    "/platform/organizations",
    response_model=PlatformOrganizationCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_platform_organization(
    payload: PlatformOrganizationCreate, db: DbSession, current_user: PlatformAdmin
) -> PlatformOrganizationCreated:
    organization, school, admin = await service.create_organization_with_admin(db, payload, current_user.id)
    return PlatformOrganizationCreated(
        organization=OrganizationOut.model_validate(organization),
        school=SchoolOut.model_validate(school),
        admin=UserOut.model_validate(admin),
    )


# --- PR #17 — endpoints plateforme granulaires (RBAC d'abord, jamais require_platform_admin) ------
# Métadonnées uniquement. Chaque route exige un code `platform.*` précis, détenu seulement par
# SUPER_ADMIN/PLATFORM_OWNER (rbac/seed.py::PR17_PLATFORM_ROLE_PERMISSIONS) : 403 pour tout
# SCHOOL_ADMIN/DIRECTOR/TEACHER/PARTNER_ADMIN, indépendamment de ce que le frontend affiche.


@router.get(
    "/platform/organizations",
    response_model=PlatformOrganizationsPage,
    dependencies=[Depends(require_permission("platform.organizations.read"))],
)
async def list_platform_organizations(
    db: DbSession,
    page: Page = 1,
    page_size: PageSize = 20,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> PlatformOrganizationsPage:
    # PR #19 — `q` optionnel (recherche nom/slug) pour choisir une organisation existante.
    organizations, total = await service.list_organizations(db, page, page_size, q)
    return PlatformOrganizationsPage(
        items=[PlatformOrganizationListItem.model_validate(org) for org in organizations],
        **_page_meta(page, page_size, total),
    )


def _school_item(school: School, source: str | None, student_count: int, active_student_count: int) -> PlatformSchoolListItem:
    return PlatformSchoolListItem(
        id=school.id,
        name=school.name,
        organization_id=school.organization_id,
        slug=school.slug,
        created_at=school.created_at,
        deactivated_at=school.deactivated_at,
        acquisition_source=source,
        student_count=student_count,
        active_student_count=active_student_count,
    )


# --- PR #19 — plusieurs établissements par organisation (parcours PLATFORM_OWNER) ---------------
@router.get(
    "/platform/organizations/{organization_id}/schools",
    response_model=PlatformOrganizationSchoolsOut,
    dependencies=[Depends(require_permission("platform.schools.read"))],
)
async def list_platform_organization_schools(organization_id: uuid.UUID, db: DbSession) -> PlatformOrganizationSchoolsOut:
    organization, rows = await service.list_organization_schools(db, organization_id)
    return PlatformOrganizationSchoolsOut(
        organization=PlatformOrganizationListItem.model_validate(organization),
        schools=[_school_item(*row) for row in rows],
    )


# Permission `platform.schools.enroll` (catalogue PR #17, jusqu'ici sans route) : SUPER_ADMIN et
# PLATFORM_OWNER uniquement. N'a jamais créé ni ne crée d'organisation (404 si inconnue).
@router.post(
    "/platform/organizations/{organization_id}/schools",
    response_model=PlatformSchoolAdded,
    status_code=status.HTTP_201_CREATED,
)
async def add_platform_school(
    organization_id: uuid.UUID,
    payload: PlatformSchoolAdd,
    db: DbSession,
    current_user: Annotated[User, Depends(require_permission("platform.schools.enroll"))],
) -> PlatformSchoolAdded:
    organization, school, resolution = await service.add_school_to_organization(
        db,
        organization_id,
        payload,
        enrolled_by_user_id=current_user.id,
        partner_id=None,
        acquisition_source=ACQUISITION_SOURCE_PLATFORM_OWNER,
    )
    return PlatformSchoolAdded(
        organization=OrganizationOut.model_validate(organization),
        school=SchoolOut.model_validate(school),
        admin=UserOut.model_validate(resolution.user),
        acquisition_source=ACQUISITION_SOURCE_PLATFORM_OWNER,
        commission_eligible=False,
        admin_account_reused=resolution.reused,
        admin_access=resolution.access,
    )


@router.get(
    "/platform/schools",
    response_model=PlatformSchoolsPage,
    dependencies=[Depends(require_permission("platform.schools.read"))],
)
async def list_platform_schools(db: DbSession, page: Page = 1, page_size: PageSize = 20) -> PlatformSchoolsPage:
    rows, total = await service.list_schools(db, page, page_size)
    return PlatformSchoolsPage(
        items=[_school_item(*row) for row in rows],
        **_page_meta(page, page_size, total),
    )


def _account_out(user: User, role_codes: list[str]) -> PlatformAccountOut:
    return PlatformAccountOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        created_at=user.created_at,
        role_codes=role_codes,
        deleted_at=user.deleted_at,
        has_chosen_password=user.has_chosen_password,
    )


@router.get(
    "/platform/accounts",
    response_model=PlatformAccountsPage,
    dependencies=[Depends(require_permission("platform.accounts.read"))],
)
async def list_platform_accounts(
    db: DbSession, page: Page = 1, page_size: PageSize = 20, q: Annotated[str | None, Query(max_length=100)] = None
) -> PlatformAccountsPage:
    users, total = await accounts.search_accounts(db, page, page_size, q)
    codes = await service.role_codes_by_user(db, [user.id for user in users])
    return PlatformAccountsPage(
        items=[_account_out(user, codes.get(user.id, [])) for user in users],
        **_page_meta(page, page_size, total),
    )


# --- Retrait des comptes (2026-11-18, migration 0035) — voir platform/accounts.py ----------------
AccountManager = Annotated[User, Depends(require_permission("platform.accounts.manage"))]


async def _account_after(db: DbSession, user: User) -> PlatformAccountOut:
    # Le contexte RLS plateforme ne survit pas au commit de l'action : reposé avant de relire les rôles.
    await set_platform_wide_context(db)
    codes = await service.role_codes_by_user(db, [user.id])
    return _account_out(user, codes.get(user.id, []))


@router.post("/platform/accounts/{user_id}/deactivate", response_model=PlatformAccountOut)
async def deactivate_platform_account(user_id: uuid.UUID, db: DbSession, actor: AccountManager) -> PlatformAccountOut:
    user = await accounts.set_account_active(db, actor.id, user_id, active=False)
    return await _account_after(db, user)


@router.post("/platform/accounts/{user_id}/reactivate", response_model=PlatformAccountOut)
async def reactivate_platform_account(user_id: uuid.UUID, db: DbSession, actor: AccountManager) -> PlatformAccountOut:
    user = await accounts.set_account_active(db, actor.id, user_id, active=True)
    return await _account_after(db, user)


@router.post("/platform/accounts/{user_id}/delete", response_model=PlatformAccountOut)
async def delete_platform_account(
    user_id: uuid.UUID, payload: PlatformAccountDelete, db: DbSession, actor: AccountManager
) -> PlatformAccountOut:
    user = await accounts.delete_account(db, actor.id, user_id, payload.confirm_email)
    return await _account_after(db, user)


def _partner_out(partner: Partner, user: User, enrollment_count: int) -> PlatformPartnerOut:
    return PlatformPartnerOut(
        id=partner.id,
        user_id=partner.user_id,
        display_name=partner.display_name,
        phone=partner.phone,
        email=partner.email,
        status=partner.status,
        created_at=partner.created_at,
        enrollment_count=enrollment_count,
        commission_rate=partner.commission_rate,
        status_updated_at=partner.status_updated_at,
        has_chosen_password=user.has_chosen_password,
    )


@router.get(
    "/platform/partners",
    response_model=PlatformPartnersPage,
    dependencies=[Depends(require_permission("platform.partners.read"))],
)
async def list_platform_partners(db: DbSession, page: Page = 1, page_size: PageSize = 20) -> PlatformPartnersPage:
    rows, total = await service.list_partners(db, page, page_size)
    return PlatformPartnersPage(
        items=[_partner_out(partner, user, count) for partner, user, count in rows], **_page_meta(page, page_size, total)
    )


# --- Désactivation d'une école (2026-12-01, migration 0038) — voir platform/school_status.py -------
SchoolManager = Annotated[User, Depends(require_permission("platform.schools.manage"))]


async def _school_after(db: DbSession, school: School) -> PlatformSchoolListItem:
    source = await db.scalar(
        select(PartnerSchoolEnrollment.acquisition_source).where(PartnerSchoolEnrollment.school_id == school.id)
    )
    total, active = (await service.student_counts_by_school(db, [school.id])).get(school.id, (0, 0))
    return _school_item(school, source, total, active)


@router.post("/platform/schools/{school_id}/deactivate", response_model=PlatformSchoolListItem)
async def deactivate_platform_school(school_id: uuid.UUID, db: DbSession, actor: SchoolManager) -> PlatformSchoolListItem:
    school, _closed = await school_status.set_school_deactivated(db, actor.id, school_id, deactivated=True)
    return await _school_after(db, school)


@router.post("/platform/schools/{school_id}/reactivate", response_model=PlatformSchoolListItem)
async def reactivate_platform_school(school_id: uuid.UUID, db: DbSession, actor: SchoolManager) -> PlatformSchoolListItem:
    school, _closed = await school_status.set_school_deactivated(db, actor.id, school_id, deactivated=False)
    return await _school_after(db, school)


# --- Suspension d'un partenaire (2026-12-01, migration 0037) ---------------------------------------
PartnerManager = Annotated[User, Depends(require_permission("platform.partners.manage"))]


@router.post("/platform/partners/{partner_id}/suspend", response_model=PlatformPartnerOut)
async def suspend_platform_partner(partner_id: uuid.UUID, db: DbSession, actor: PartnerManager) -> PlatformPartnerOut:
    return _partner_out(*await service.set_partner_suspended(db, actor.id, partner_id, suspended=True))


@router.post("/platform/partners/{partner_id}/reactivate", response_model=PlatformPartnerOut)
async def reactivate_platform_partner(partner_id: uuid.UUID, db: DbSession, actor: PartnerManager) -> PlatformPartnerOut:
    return _partner_out(*await service.set_partner_suspended(db, actor.id, partner_id, suspended=False))


@router.post("/platform/partners/{partner_id}/resend-activation", response_model=PlatformPartnerCreated)
async def resend_platform_partner_activation(
    partner_id: uuid.UUID, db: DbSession, actor: PartnerManager
) -> PlatformPartnerCreated:
    partner, user, count, dev_reset_token = await service.resend_partner_activation(db, actor.id, partner_id)
    return PlatformPartnerCreated(partner=_partner_out(partner, user, count), dev_reset_token=dev_reset_token)


@router.post(
    "/platform/partners",
    response_model=PlatformPartnerCreated,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("platform.partners.manage"))],
)
async def create_platform_partner(payload: PlatformPartnerCreate, db: DbSession) -> PlatformPartnerCreated:
    partner, user, dev_reset_token = await service.create_partner(db, payload)
    return PlatformPartnerCreated(partner=_partner_out(partner, user, 0), dev_reset_token=dev_reset_token)
