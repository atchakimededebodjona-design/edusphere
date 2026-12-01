"""2026-12-01 — suspension d'un partenaire depuis la plateforme (migration 0037).

La règle existait (espace fermé, aucune commission pendant la suspension) ; on vérifie ici le moyen
de l'appliquer : routes de suspension et de réactivation, traçabilité, message en français, droits."""

import uuid

from httpx import AsyncClient

from app.modules.partners.service import SUSPENDED_PARTNER_DETAIL
from tests.pr17_helpers import create_partner, create_platform_owner, enroll_school_as_partner

API = "/api/v1"


async def test_platform_suspends_then_reactivates_a_partner(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "susp-owner")
    partner = await create_partner(client, owner["headers"], "susp-partner")
    await enroll_school_as_partner(client, partner["headers"], "susp-school")
    partner_id = partner["partner"]["id"]

    suspended = await client.post(
        f"{API}/platform/partners/{partner_id}/suspend", headers=owner["headers"]
    )
    assert suspended.status_code == 200, suspended.text
    body = suspended.json()
    assert body["status"] == "SUSPENDED"
    assert body["status_updated_at"] is not None
    assert body["enrollment_count"] == 1

    # Espace fermé, avec un message lisible ; la connexion elle-même reste possible.
    for path in (
        "/partner/dashboard",
        "/partner/schools",
        "/partner/accounts",
        "/partner/commissions",
    ):
        refused = await client.get(f"{API}{path}", headers=partner["headers"])
        assert refused.status_code == 403, path
        assert refused.json()["detail"] == SUSPENDED_PARTNER_DETAIL

    # Répéter la suspension est sans effet (la date du changement ne bouge pas).
    again = await client.post(
        f"{API}/platform/partners/{partner_id}/suspend", headers=owner["headers"]
    )
    assert again.status_code == 200
    assert again.json()["status_updated_at"] == body["status_updated_at"]

    listed = await client.get(f"{API}/platform/partners", headers=owner["headers"])
    row = next(item for item in listed.json()["items"] if item["id"] == partner_id)
    assert row["status"] == "SUSPENDED" and row["status_updated_at"] == body["status_updated_at"]

    reactivated = await client.post(
        f"{API}/platform/partners/{partner_id}/reactivate", headers=owner["headers"]
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["status"] == "ACTIVE"
    assert (
        await client.get(f"{API}/partner/dashboard", headers=partner["headers"])
    ).status_code == 200


async def test_only_the_platform_can_suspend_a_partner(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "susp-owner2")
    partner = await create_partner(client, owner["headers"], "susp-partner2")
    enrolled = await enroll_school_as_partner(client, partner["headers"], "susp-school2")
    partner_id = partner["partner"]["id"]

    for verb in ("suspend", "reactivate"):
        url = f"{API}/platform/partners/{partner_id}/{verb}"
        assert (await client.post(url)).status_code == 401
        # Le partenaire lui-même et l'administrateur d'une école n'ont pas `platform.partners.manage`.
        assert (await client.post(url, headers=partner["headers"])).status_code == 403
        assert (await client.post(url, headers=enrolled["admin_headers"])).status_code == 403

    unknown = await client.post(
        f"{API}/platform/partners/{uuid.uuid4()}/suspend", headers=owner["headers"]
    )
    assert unknown.status_code == 404
