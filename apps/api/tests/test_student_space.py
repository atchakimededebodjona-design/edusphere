"""2026-12-01 — espace élève (migration 0039) : compte « Élève » relié à sa fiche par l'administrateur
de l'école ; l'élève voit ses notes et moyennes et ses frais, rien d'autre ; il reçoit les annonces
qui lui sont destinées."""

from httpx import AsyncClient

from app.modules.student_portal.service import NO_STUDENT_DETAIL
from tests.conftest import register_school, unique_email
from tests.pr17_helpers import create_platform_owner
from tests.test_notifications import _create_user_with_role
from tests.test_parent import _login, _setup_child_context

API = "/api/v1"
STUDENT_PASSWORD = "ElevePass2026"


async def _admin(client: AsyncClient, prefix: str) -> tuple[dict, dict]:
    data = await register_school(client, prefix)
    headers = {"Authorization": f"Bearer {await _login(client, data['user']['email'])}"}
    return data, headers


async def _create_account(client: AsyncClient, admin: dict, student_id: str, email: str) -> dict:
    created = await client.post(f"{API}/students/{student_id}/account", json={"email": email}, headers=admin)
    assert created.status_code == 201, created.text
    body = created.json()
    if body["dev_reset_token"]:
        reset = await client.post(
            f"{API}/auth/reset-password", json={"token": body["dev_reset_token"], "new_password": STUDENT_PASSWORD}
        )
        assert reset.status_code == 204
    return body


async def _student_headers(client: AsyncClient, email: str) -> dict:
    return {"Authorization": f"Bearer {await _login(client, email, STUDENT_PASSWORD)}"}


async def test_school_admin_links_an_account_and_the_student_sees_grades_and_fees(client: AsyncClient) -> None:
    data, admin = await _admin(client, "stuspace")
    school_id = data["school"]["id"]
    ctx = await _setup_child_context(client, admin, school_id)
    student_id = ctx["student"]["id"]

    assert (await client.get(f"{API}/students/{student_id}/account", headers=admin)).json() is None
    email = unique_email("eleve.space")
    body = await _create_account(client, admin, student_id, email)
    assert body["account"]["email"] == email and body["account"]["full_name"] == "Kofi Enfant"
    linked = (await client.get(f"{API}/students/{student_id}/account", headers=admin)).json()
    assert linked["email"] == email and linked["is_active"] is True
    again = await client.post(f"{API}/students/{student_id}/account", json={"email": unique_email("x")}, headers=admin)
    assert again.status_code == 409

    student = await _student_headers(client, email)
    me = await client.get(f"{API}/student/me", headers=student)
    assert me.status_code == 200, me.text
    assert me.json()["first_name"] == "Kofi" and me.json()["class_name"] == "A"
    assert me.json()["school_name"] == data["school"]["name"]

    grades = (await client.get(f"{API}/student/grades", headers=student)).json()
    assert len(grades["subjects"]) == 1
    assert grades["subjects"][0]["subject_name"].startswith("Mathematiques")
    assert grades["subjects"][0]["term_name"] == "Trimestre 1"

    fees = await client.get(f"{API}/student/fees", headers=student)
    assert fees.status_code == 200 and fees.json()["student_id"] == student_id

    # Rien d'autre : ni les écrans de l'école, ni l'espace parent, ni les présences ou bulletins.
    assert (await client.get(f"{API}/students", params={"school_id": school_id}, headers=student)).status_code == 403
    assert (await client.get(f"{API}/students/{student_id}", headers=student)).status_code == 403
    assert (await client.get(f"{API}/parent/children", headers=student)).json() == []
    assert (await client.get(f"{API}/student/attendance", headers=student)).status_code == 404
    assert (await client.get(f"{API}/student/report-cards", headers=student)).status_code == 404


async def test_each_student_sees_only_their_own_record(client: AsyncClient) -> None:
    data, admin = await _admin(client, "stuown")
    first = await _setup_child_context(client, admin, data["school"]["id"])
    second = await _setup_child_context(client, admin, data["school"]["id"])
    email_a, email_b = unique_email("eleve.a"), unique_email("eleve.b")
    await _create_account(client, admin, first["student"]["id"], email_a)
    await _create_account(client, admin, second["student"]["id"], email_b)
    me_a = (await client.get(f"{API}/student/me", headers=await _student_headers(client, email_a))).json()
    me_b = (await client.get(f"{API}/student/me", headers=await _student_headers(client, email_b))).json()
    assert me_a["student_id"] == first["student"]["id"] and me_b["student_id"] == second["student"]["id"]

    # Une adresse déjà reliée à une fiche ne peut pas l'être à une autre.
    taken = await client.post(f"{API}/students/{second['student']['id']}/account", json={"email": email_a}, headers=admin)
    assert taken.status_code == 409


async def test_only_the_school_admin_manages_student_accounts(client: AsyncClient) -> None:
    data, admin = await _admin(client, "stuadmin")
    school_id = data["school"]["id"]
    ctx = await _setup_child_context(client, admin, school_id)
    student_id = ctx["student"]["id"]
    teacher = await _create_user_with_role(client, admin, school_id, "TEACHER", "stu.teacher")
    _other, other_admin = await _admin(client, "stuadminother")

    url = f"{API}/students/{student_id}/account"
    assert (await client.post(url, json={"email": unique_email("y")})).status_code == 401
    assert (await client.post(url, json={"email": unique_email("y")}, headers=teacher["headers"])).status_code == 403
    assert (await client.delete(url, headers=teacher["headers"])).status_code == 403
    # Administrateur d'une autre organisation : la fiche lui est invisible.
    assert (await client.post(url, json={"email": unique_email("y")}, headers=other_admin)).status_code == 404


async def test_unlinking_closes_the_student_space(client: AsyncClient) -> None:
    data, admin = await _admin(client, "stuunlink")
    ctx = await _setup_child_context(client, admin, data["school"]["id"])
    email = unique_email("eleve.unlink")
    await _create_account(client, admin, ctx["student"]["id"], email)
    student = await _student_headers(client, email)
    assert (await client.get(f"{API}/student/me", headers=student)).status_code == 200

    assert (await client.delete(f"{API}/students/{ctx['student']['id']}/account", headers=admin)).status_code == 204
    closed = await client.get(f"{API}/student/me", headers=student)
    assert closed.status_code == 404 and closed.json()["detail"] == NO_STUDENT_DETAIL
    assert (await client.get(f"{API}/students/{ctx['student']['id']}/account", headers=admin)).json() is None


async def test_students_receive_the_announcements_meant_for_them(client: AsyncClient) -> None:
    data, admin = await _admin(client, "stuannounce")
    school_id = data["school"]["id"]
    ctx = await _setup_child_context(client, admin, school_id)
    email = unique_email("eleve.annonce")
    await _create_account(client, admin, ctx["student"]["id"], email)
    student = await _student_headers(client, email)

    async def announce(title: str, target: str, audience: str) -> int:
        payload = {"school_id": school_id, "title": title, "body": "Contenu", "target_type": target, "audience": audience}
        if target == "CLASS":
            payload["class_ids"] = [ctx["class"]["id"]]
        response = await client.post(f"{API}/announcements", json=payload, headers=admin)
        assert response.status_code in (200, 201), response.text
        return response.json()["recipient_count"]

    assert await announce("Aux élèves", "SCHOOL", "STUDENTS") >= 1
    assert await announce("Classe A, tout le monde", "CLASS", "ALL") >= 1
    assert await announce("Classe A, élèves", "CLASS", "STUDENTS") == 1
    await announce("Aux parents seulement", "SCHOOL", "PARENTS")
    titles = {item["title"] for item in (await client.get(f"{API}/notifications", headers=student)).json()["items"]}
    assert {"Aux élèves", "Classe A, tout le monde", "Classe A, élèves"} <= titles
    assert "Aux parents seulement" not in titles


async def test_platform_deletion_keeps_the_record_without_account(client: AsyncClient) -> None:
    owner = await create_platform_owner(client, "stu-owner")
    data, admin = await _admin(client, "studelete")
    ctx = await _setup_child_context(client, admin, data["school"]["id"])
    email = unique_email("eleve.delete")
    body = await _create_account(client, admin, ctx["student"]["id"], email)
    deleted = await client.post(
        f"{API}/platform/accounts/{body['account']['user_id']}/delete", json={"confirm_email": email}, headers=owner["headers"]
    )
    assert deleted.status_code == 200, deleted.text
    assert (await client.get(f"{API}/students/{ctx['student']['id']}/account", headers=admin)).json() is None
    assert (await client.get(f"{API}/students/{ctx['student']['id']}", headers=admin)).status_code == 200
