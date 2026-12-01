"""2026-12-01 — désactivation d'une école par la plateforme (migration 0038), choix « accès bloqué ».

- Un compte rattaché seulement à l'école désactivée ne se connecte plus (message clair, annoncé
  seulement avec le bon mot de passe) et sa session en cours ne se renouvelle plus.
- Un compte qui a aussi un rôle dans une école en service garde l'accès à celle-ci, et à elle seule.
- Parents et enseignants : l'école disparaît de leur espace.
- Réactivation : tout revient. Seule la plateforme (`platform.schools.manage`) agit.
"""

import uuid
from datetime import date, timedelta

from httpx import AsyncClient
from sqlalchemy import select

from app.core.tenancy import set_platform_wide_context
from app.db.session import AsyncSessionLocal
from app.modules.audit.models import AuditLog
from app.modules.fees.overdue_reminders import _list_eligible_overdue_fees
from app.modules.schools.status import DEACTIVATED_SCHOOL_DETAIL
from tests.conftest import add_school_to_organization, assign_role, unique_slug
from tests.pr17_helpers import create_partner, create_platform_owner
from tests.test_notifications import (
    _create_class,
    _create_student_in_class,
    _create_user_with_role,
    _link_parent,
    _setup_school,
)
from tests.test_overdue_fee_reminders import _create_student_fee, _setup_student

API = "/api/v1"
OTHER_PASSWORD = "OtherPass123"


async def _deactivate(client: AsyncClient, owner: dict, school_id: str, verb: str = "deactivate") -> dict:
    response = await client.post(f"{API}/platform/schools/{school_id}/{verb}", headers=owner["headers"])
    assert response.status_code == 200, response.text
    return response.json()


async def _login(client: AsyncClient, email: str, password: str = OTHER_PASSWORD):
    return await client.post(f"{API}/auth/login", json={"email": email, "password": password})


async def test_deactivated_school_blocks_its_accounts_and_keeps_other_schools(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "deact-owner")
    ctx = await _setup_school(client, "deacta")  # organisation, école A, administrateur org-wide
    org_id, school_a = ctx["org"]["id"], ctx["school"]["id"]
    school_b = (await add_school_to_organization(client, org_id, "Deact B", unique_slug("deactb"), ctx["admin_headers"]))[
        "id"
    ]

    teacher_a = await _create_user_with_role(client, ctx["admin_headers"], school_a, "TEACHER", "deact.teacher")
    multi = await _create_user_with_role(client, ctx["admin_headers"], school_a, "STAFF", "deact.multi")
    await assign_role(multi["user"]["id"], "STAFF", org_id, school_b)

    teacher_login = await _login(client, teacher_a["user"]["email"])
    multi_login = await _login(client, multi["user"]["email"])
    assert teacher_login.status_code == 200 and multi_login.status_code == 200

    body = await _deactivate(client, owner, school_a)
    assert body["deactivated_at"] is not None and body["id"] == school_a
    again = await _deactivate(client, owner, school_a)
    assert again["deactivated_at"] == body["deactivated_at"]  # répéter est sans effet

    # Compte rattaché seulement à A : connexion refusée avec le motif, mais seulement avec le bon mot
    # de passe ; sa session en cours ne se renouvelle plus.
    refused = await _login(client, teacher_a["user"]["email"])
    assert refused.status_code == 401 and refused.json()["detail"] == DEACTIVATED_SCHOOL_DETAIL
    wrong = await _login(client, teacher_a["user"]["email"], "WrongPass123")
    assert wrong.status_code == 401 and wrong.json()["detail"] != DEACTIVATED_SCHOOL_DETAIL
    refresh = await client.post(f"{API}/auth/refresh", json={"refresh_token": teacher_login.json()["refresh_token"]})
    assert refresh.status_code == 401

    # Compte présent dans A et B : connexion et session gardées, A seule devient inaccessible.
    multi_refresh = await client.post(f"{API}/auth/refresh", json={"refresh_token": multi_login.json()["refresh_token"]})
    assert multi_refresh.status_code == 200, multi_refresh.text
    multi_headers = {"Authorization": f"Bearer {multi_refresh.json()['access_token']}"}
    me = (await client.get(f"{API}/auth/me", headers=multi_headers)).json()
    assert {role["school_id"] for role in me["roles"]} == {school_b}
    assert (await client.get(f"{API}/schools/{school_a}", headers=multi_headers)).status_code == 403
    assert (await client.get(f"{API}/schools/{school_b}", headers=multi_headers)).status_code == 200

    # Administrateur de toute l'organisation : garde B, perd A.
    admin = ctx["admin_headers"]
    assert (await client.get(f"{API}/students", params={"school_id": school_a}, headers=admin)).status_code == 403
    assert (await client.get(f"{API}/students", params={"school_id": school_b}, headers=admin)).status_code == 200
    schools = (await client.get(f"{API}/schools", params={"organization_id": org_id}, headers=admin)).json()
    assert [school["id"] for school in schools] == [school_b]

    listed = await client.get(f"{API}/platform/schools", params={"page_size": 100}, headers=owner["headers"])
    assert any(item["id"] == school_a and item["deactivated_at"] for item in listed.json()["items"])

    # Réactivation : tout revient.
    back = await _deactivate(client, owner, school_a, "reactivate")
    assert back["deactivated_at"] is None
    assert (await _login(client, teacher_a["user"]["email"])).status_code == 200
    assert (await client.get(f"{API}/students", params={"school_id": school_a}, headers=admin)).status_code == 200

    async with AsyncSessionLocal() as db:
        await set_platform_wide_context(db)
        actions = (
            await db.execute(select(AuditLog.action).where(AuditLog.school_id == uuid.UUID(school_a)))
        ).scalars().all()
    assert "school.deactivated" in actions and "school.reactivated" in actions


async def test_parents_and_teachers_lose_only_the_deactivated_school(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "deact-owner2")
    ctx = await _setup_school(client, "deactp")
    school_class = await _create_class(client, ctx, "deactp")
    student = await _create_student_in_class(client, ctx, school_class, uuid.uuid4().hex[:6])
    parent = await _link_parent(client, ctx, student, "deact.parent")
    assert len((await client.get(f"{API}/parent/children", headers=parent["headers"])).json()) == 1

    await _deactivate(client, owner, ctx["school"]["id"])
    refused = await _login(client, parent["user"]["email"], "ParentPass123")
    assert refused.status_code == 401 and refused.json()["detail"] == DEACTIVATED_SCHOOL_DETAIL
    # Un jeton d'accès encore valide ne montre plus rien de cette école.
    assert (await client.get(f"{API}/parent/children", headers=parent["headers"])).json() == []
    assert (await client.get(f"{API}/parent/children/{student['id']}/fees", headers=parent["headers"])).status_code == 404

    await _deactivate(client, owner, ctx["school"]["id"], "reactivate")
    assert (await _login(client, parent["user"]["email"], "ParentPass123")).status_code == 200
    assert len((await client.get(f"{API}/parent/children", headers=parent["headers"])).json()) == 1


async def test_teacher_portal_ignores_a_deactivated_school(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "deact-owner3")
    ctx = await _setup_school(client, "deactt")
    teacher = await _create_user_with_role(client, ctx["admin_headers"], ctx["school"]["id"], "TEACHER", "deact.t")
    assert (await client.get(f"{API}/teacher/dashboard", headers=teacher["headers"])).status_code == 200

    await _deactivate(client, owner, ctx["school"]["id"])
    # Jeton d'accès encore valide : le portail enseignant n'a plus d'école à servir.
    assert (await client.get(f"{API}/teacher/dashboard", headers=teacher["headers"])).status_code == 403


async def test_overdue_reminders_skip_a_deactivated_school(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "deact-owner4")
    env = await _setup_student(client, "deactr")
    fee = await _create_student_fee(client, env, date.today() - timedelta(days=10))

    async def eligible_ids() -> set[str]:
        async with AsyncSessionLocal() as db:
            await set_platform_wide_context(db)
            return {str(student_fee.id) for student_fee, _name, _currency in await _list_eligible_overdue_fees(db)}

    assert fee["id"] in await eligible_ids()
    await _deactivate(client, owner, env["school_id"])
    assert fee["id"] not in await eligible_ids()
    await _deactivate(client, owner, env["school_id"], "reactivate")
    assert fee["id"] in await eligible_ids()


async def test_only_the_platform_can_deactivate_a_school(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "deact-owner5")
    partner = await create_partner(client, owner["headers"], "deact-partner")
    ctx = await _setup_school(client, "deactx")
    school_id = ctx["school"]["id"]
    for verb in ("deactivate", "reactivate"):
        url = f"{API}/platform/schools/{school_id}/{verb}"
        assert (await client.post(url)).status_code == 401
        assert (await client.post(url, headers=ctx["admin_headers"])).status_code == 403
        assert (await client.post(url, headers=partner["headers"])).status_code == 403
    missing = await client.post(f"{API}/platform/schools/{uuid.uuid4()}/deactivate", headers=owner["headers"])
    assert missing.status_code == 404
