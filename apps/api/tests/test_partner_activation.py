"""2026-12-04 — un partenaire n'est « Actif » que lorsqu'il a choisi son mot de passe (migration 0041)."""

import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient

import app.core.email as email_module
from app.core.email import EmailProvider, LocalEmailProvider
from tests.conftest import unique_email
from tests.pr17_helpers import PASSWORD, create_partner, create_platform_owner, enroll_school_as_partner

API = "/api/v1"


async def _invite(client: AsyncClient, owner: dict, prefix: str) -> tuple[dict, str, str]:
    email = unique_email(prefix)
    response = await client.post(
        f"{API}/platform/partners",
        json={"display_name": f"Partenaire {prefix}", "full_name": f"Contact {prefix}", "email": email},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    return response.json()["partner"], response.json()["dev_reset_token"], email


async def _row(client: AsyncClient, owner: dict, path: str, row_id: str) -> dict:
    response = await client.get(f"{API}{path}", headers=owner["headers"])
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["id"] == row_id)


async def test_partner_becomes_active_only_after_choosing_a_password(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "activ-owner")
    partner, token, email = await _invite(client, owner, "activ")
    assert partner["has_chosen_password"] is False
    assert (await _row(client, owner, "/platform/partners", partner["id"]))["has_chosen_password"] is False
    assert (await _row(client, owner, "/platform/accounts", partner["user_id"]))["has_chosen_password"] is False

    # Ouvrir un mauvais lien ou proposer un mot de passe refusé ne change rien.
    for body in ({"token": "faux", "new_password": PASSWORD}, {"token": token, "new_password": "court"}):
        assert (await client.post(f"{API}/auth/reset-password", json=body)).status_code in (400, 422)
    assert (await _row(client, owner, "/platform/partners", partner["id"]))["has_chosen_password"] is False

    chosen = await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": PASSWORD})
    assert chosen.status_code == 204, chosen.text
    # Actif dès le mot de passe choisi, sans attendre une connexion.
    assert (await _row(client, owner, "/platform/partners", partner["id"]))["has_chosen_password"] is True
    assert (await _row(client, owner, "/platform/accounts", partner["user_id"]))["has_chosen_password"] is True
    assert (await client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200


async def test_forgotten_password_link_also_activates(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "activ-forgot")
    partner, _expired, email = await _invite(client, owner, "activforgot")
    asked = await client.post(f"{API}/auth/forgot-password", json={"email": email})
    token = asked.json()["dev_token"]
    assert (
        await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": PASSWORD})
    ).status_code == 204
    assert (await _row(client, owner, "/platform/partners", partner["id"]))["has_chosen_password"] is True


async def test_activation_link_can_be_sent_again_while_waiting(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = await create_platform_owner(client, "activ-resend")
    partner, first_token, email = await _invite(client, owner, "activresend")
    url = f"{API}/platform/partners/{partner['id']}/resend-activation"

    monkeypatch.setattr(email_module, "email_provider", LocalEmailProvider(str(tmp_path)))
    resent = await client.post(url, headers=owner["headers"])
    assert resent.status_code == 200, resent.text
    new_token = resent.json()["dev_reset_token"]
    assert new_token != first_token and resent.json()["partner"]["has_chosen_password"] is False
    (message,) = [path.read_text(encoding="utf-8") for path in tmp_path.glob("*.txt")]
    assert f"To: {email}" in message and new_token in message

    assert (
        await client.post(f"{API}/auth/reset-password", json={"token": new_token, "new_password": PASSWORD})
    ).status_code == 204
    # Le premier lien ne sert plus, et il n'y a plus rien à renvoyer.
    assert (
        await client.post(f"{API}/auth/reset-password", json={"token": first_token, "new_password": "AutrePass2026"})
    ).status_code == 400
    refused = await client.post(url, headers=owner["headers"])
    assert refused.status_code == 409 and "déjà choisi son mot de passe" in refused.json()["detail"]


async def test_resend_reports_a_failed_delivery_and_a_suspended_partner(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await create_platform_owner(client, "activ-fail")
    partner, _token, _email = await _invite(client, owner, "activfail")
    url = f"{API}/platform/partners/{partner['id']}"

    class BrokenProvider(EmailProvider):
        async def send(
            self, to: str, subject: str, body: str, *, from_name: str | None = None, reply_to: str | None = None
        ) -> None:
            raise OSError("messagerie injoignable")

    with monkeypatch.context() as patch:
        patch.setattr(email_module, "email_provider", BrokenProvider())
        failed = await client.post(f"{url}/resend-activation", headers=owner["headers"])
    assert failed.status_code == 502 and "pas pu être envoyé" in failed.json()["detail"]

    suspended = await client.post(f"{url}/suspend", headers=owner["headers"])
    assert suspended.json()["status"] == "SUSPENDED" and suspended.json()["has_chosen_password"] is False
    assert (await client.post(f"{url}/resend-activation", headers=owner["headers"])).status_code == 409


async def test_only_the_platform_can_resend_an_activation_link(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "activ-rights")
    waiting, _token, _email = await _invite(client, owner, "activrights")
    other = await create_partner(client, owner["headers"], "activ-other")
    school = await enroll_school_as_partner(client, other["headers"], "activ-school")
    url = f"{API}/platform/partners/{waiting['id']}/resend-activation"
    assert (await client.post(url)).status_code == 401
    assert (await client.post(url, headers=other["headers"])).status_code == 403
    assert (await client.post(url, headers=school["admin_headers"])).status_code == 403
    missing = f"{API}/platform/partners/{uuid.uuid4()}/resend-activation"
    assert (await client.post(missing, headers=owner["headers"])).status_code == 404

    # Un administrateur d'école reçoit son mot de passe à la création : son compte n'est jamais « En attente ».
    accounts = await client.get(f"{API}/platform/accounts?page_size=100&q=activ-school", headers=owner["headers"])
    assert accounts.json()["items"], "compte de l'administrateur introuvable"
    assert all(item["has_chosen_password"] for item in accounts.json()["items"])
