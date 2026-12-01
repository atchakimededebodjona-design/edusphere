"""2026-12-01 — emploi du temps (migration 0040) : semaine type par classe, saisie par
l'administration et la direction, conflits refusés ; l'élève voit sa classe, le parent chaque enfant,
l'enseignant ses cours, l'administration la vue d'ensemble."""

import uuid
from datetime import date

from httpx import AsyncClient

from tests.conftest import register_school, unique_email
from tests.test_notifications import _create_user_with_role, _link_parent
from tests.test_parent import _login

API = "/api/v1"


def _ok(response, expected=(200, 201)) -> dict:
    assert response.status_code in expected, f"{response.request.url} -> {response.status_code} {response.text}"
    return response.json() if response.status_code != 204 else {}


async def _setup(client: AsyncClient, prefix: str) -> dict:
    """École, année en cours, classes A et B, Maths (A, B) et Français (A), deux enseignants, une salle,
    un élève de A avec un compte et un parent."""
    data = await register_school(client, prefix)
    admin = {"Authorization": f"Bearer {await _login(client, data['user']['email'])}"}
    school_id = data["school"]["id"]
    suffix = uuid.uuid4().hex[:6]
    year = _ok(
        await client.post(
            f"{API}/academic-years",
            json={
                "school_id": school_id,
                "name": f"2026-2027-{suffix}",
                "start_date": "2026-09-01",
                "end_date": "2027-06-30",
                "is_current": True,
            },
            headers=admin,
        )
    )
    level = _ok(await client.post(f"{API}/education-levels", json={"school_id": school_id, "name": f"6e-{suffix}"}, headers=admin))
    classes = {
        name: _ok(
            await client.post(
                f"{API}/classes",
                json={"academic_year_id": year["id"], "education_level_id": level["id"], "name": name},
                headers=admin,
            )
        )
        for name in ("A", "B")
    }
    maths = _ok(await client.post(f"{API}/subjects", json={"school_id": school_id, "name": f"Maths-{suffix}"}, headers=admin))
    french = _ok(await client.post(f"{API}/subjects", json={"school_id": school_id, "name": f"Francais-{suffix}"}, headers=admin))

    async def attach(class_name: str, subject: dict) -> dict:
        return _ok(
            await client.post(f"{API}/classes/{classes[class_name]['id']}/subjects", json={"subject_id": subject["id"]}, headers=admin)
        )

    subjects = {"maths_a": await attach("A", maths), "french_a": await attach("A", french), "maths_b": await attach("B", maths)}
    teacher_maths = await _create_user_with_role(client, admin, school_id, "TEACHER", "tt.maths")
    teacher_french = await _create_user_with_role(client, admin, school_id, "TEACHER", "tt.french")
    for class_name, subject, teacher in (("A", maths, teacher_maths), ("B", maths, teacher_maths), ("A", french, teacher_french)):
        _ok(
            await client.post(
                f"{API}/classes/{classes[class_name]['id']}/teachers",
                json={"user_id": teacher["user"]["id"], "subject_id": subject["id"]},
                headers=admin,
            )
        )
    room = _ok(await client.post(f"{API}/rooms", json={"school_id": school_id, "name": f"Salle-{suffix}"}, headers=admin))

    student = _ok(
        await client.post(
            f"{API}/students",
            json={
                "school_id": school_id,
                "matricule": f"TT{suffix}",
                "first_name": "Ama",
                "last_name": "Emploi",
                "date_of_birth": "2014-02-01",
                "sex": "F",
            },
            headers=admin,
        )
    )
    _ok(
        await client.post(
            f"{API}/students/{student['id']}/enrollments",
            json={"class_id": classes["A"]["id"], "enrollment_date": str(date(2026, 9, 1))},
            headers=admin,
        )
    )
    ctx = {"school": data["school"], "admin_headers": admin}
    parent = await _link_parent(client, ctx, student, "tt.parent")
    student_email = unique_email("tt.eleve")
    account = _ok(await client.post(f"{API}/students/{student['id']}/account", json={"email": student_email}, headers=admin))
    _ok(
        await client.post(
            f"{API}/auth/reset-password", json={"token": account["dev_reset_token"], "new_password": "ElevePass2026"}
        ),
        expected=(204,),
    )
    student_headers = {"Authorization": f"Bearer {await _login(client, student_email, 'ElevePass2026')}"}
    return {
        "school_id": school_id,
        "admin": admin,
        "classes": classes,
        "subjects": subjects,
        "teacher_maths": teacher_maths,
        "teacher_french": teacher_french,
        "room": room,
        "student": student,
        "student_headers": student_headers,
        "parent": parent,
    }


async def _add(client: AsyncClient, headers: dict, class_subject_id: str, day: int, start: str, end: str, **extra):
    payload = {"class_subject_id": class_subject_id, "day_of_week": day, "start_time": start, "end_time": end, **extra}
    return await client.post(f"{API}/timetable-entries", json=payload, headers=headers)


async def test_admin_builds_the_week_and_conflicts_are_refused(client: AsyncClient) -> None:
    env = await _setup(client, "ttbuild")
    admin, subjects, room_id = env["admin"], env["subjects"], env["room"]["id"]

    maths_a = _ok(await _add(client, admin, subjects["maths_a"]["id"], 1, "07:30", "09:30", room_id=room_id))
    # Un seul enseignant affecté : il est pris par défaut.
    assert maths_a["teacher_user_id"] == env["teacher_maths"]["user"]["id"]
    assert (maths_a["start_time"], maths_a["end_time"], maths_a["class_name"]) == ("07:30", "09:30", "A")

    clash_class = await _add(client, admin, subjects["french_a"]["id"], 1, "09:00", "10:00")
    assert clash_class.status_code == 409 and "La classe A a déjà" in clash_class.json()["detail"]
    _ok(await _add(client, admin, subjects["french_a"]["id"], 1, "09:30", "10:30"))  # se suit sans chevaucher
    clash_teacher = await _add(client, admin, subjects["maths_b"]["id"], 1, "08:00", "09:00")
    assert clash_teacher.status_code == 409 and "a déjà cours avec la classe A" in clash_teacher.json()["detail"]
    maths_b = _ok(await _add(client, admin, subjects["maths_b"]["id"], 1, "10:30", "11:30", room_id=room_id))
    clash_room = await _add(client, admin, subjects["french_a"]["id"], 1, "10:30", "11:00", room_id=room_id)
    assert clash_room.status_code == 409 and "est déjà occupée par la classe B" in clash_room.json()["detail"]

    assert (await _add(client, admin, subjects["maths_a"]["id"], 2, "10:00", "09:00")).status_code == 422
    assert (await _add(client, admin, subjects["maths_a"]["id"], 7, "08:00", "09:00")).status_code == 422
    not_assigned = await _add(
        client, admin, subjects["maths_b"]["id"], 3, "08:00", "09:00", teacher_user_id=env["teacher_french"]["user"]["id"]
    )
    assert not_assigned.status_code == 400

    overview = _ok(await client.get(f"{API}/timetable", params={"school_id": env["school_id"]}, headers=admin))
    assert [(e["class_name"], e["start_time"]) for e in overview["entries"]] == [("A", "07:30"), ("A", "09:30"), ("B", "10:30")]
    by_class = _ok(
        await client.get(f"{API}/timetable", params={"school_id": env["school_id"], "class_id": env["classes"]["A"]["id"]}, headers=admin)
    )
    assert len(by_class["entries"]) == 2
    by_teacher = _ok(
        await client.get(
            f"{API}/timetable",
            params={"school_id": env["school_id"], "teacher_user_id": env["teacher_maths"]["user"]["id"]},
            headers=admin,
        )
    )
    assert {e["class_name"] for e in by_teacher["entries"]} == {"A", "B"}

    moved = await client.patch(
        f"{API}/timetable-entries/{maths_b['id']}",
        json={"class_subject_id": subjects["maths_b"]["id"], "day_of_week": 2, "start_time": "07:30", "end_time": "08:30"},
        headers=admin,
    )
    assert _ok(moved)["day_of_week"] == 2
    assert (await client.delete(f"{API}/timetable-entries/{maths_b['id']}", headers=admin)).status_code == 204
    after = _ok(await client.get(f"{API}/timetable", params={"school_id": env["school_id"]}, headers=admin))
    assert len(after["entries"]) == 2


async def test_student_parent_and_teachers_see_their_own_week(client: AsyncClient) -> None:
    env = await _setup(client, "ttview")
    admin, subjects = env["admin"], env["subjects"]
    _ok(await _add(client, admin, subjects["maths_a"]["id"], 1, "07:30", "09:30"))
    _ok(await _add(client, admin, subjects["french_a"]["id"], 2, "08:00", "10:00"))
    _ok(await _add(client, admin, subjects["maths_b"]["id"], 3, "10:00", "12:00"))

    mine = _ok(await client.get(f"{API}/student/timetable", headers=env["student_headers"]))
    assert {(e["class_name"], e["day_of_week"]) for e in mine["entries"]} == {("A", 1), ("A", 2)}
    assert all(e["teacher_name"] for e in mine["entries"])

    child = _ok(await client.get(f"{API}/parent/children/{env['student']['id']}/timetable", headers=env["parent"]["headers"]))
    assert [e["id"] for e in child["entries"]] == [e["id"] for e in mine["entries"]]

    maths = _ok(await client.get(f"{API}/teacher/timetable", headers=env["teacher_maths"]["headers"]))
    assert {(e["class_name"], e["day_of_week"]) for e in maths["entries"]} == {("A", 1), ("B", 3)}
    french = _ok(await client.get(f"{API}/teacher/timetable", headers=env["teacher_french"]["headers"]))
    assert [(e["class_name"], e["day_of_week"]) for e in french["entries"]] == [("A", 2)]

    # Un autre parent ne voit pas l'emploi du temps de cet enfant.
    other = await _setup(client, "ttother")
    hidden = await client.get(f"{API}/parent/children/{env['student']['id']}/timetable", headers=other["parent"]["headers"])
    assert hidden.status_code == 404


async def test_only_administration_and_direction_manage_the_timetable(client: AsyncClient) -> None:
    env = await _setup(client, "ttrights")
    school_id, subjects = env["school_id"], env["subjects"]
    teacher = env["teacher_maths"]["headers"]
    director = await _create_user_with_role(client, env["admin"], school_id, "DIRECTOR", "tt.director")
    staff = await _create_user_with_role(client, env["admin"], school_id, "STAFF", "tt.staff")

    assert (await _add(client, teacher, subjects["maths_a"]["id"], 1, "07:30", "08:30")).status_code == 403
    assert (await _add(client, staff["headers"], subjects["maths_a"]["id"], 1, "07:30", "08:30")).status_code == 403
    entry = _ok(await _add(client, director["headers"], subjects["maths_a"]["id"], 1, "07:30", "08:30"))

    params = {"school_id": school_id}
    assert (await client.get(f"{API}/timetable", params=params, headers=staff["headers"])).status_code == 200
    assert (await client.get(f"{API}/timetable", params=params, headers=teacher)).status_code == 403
    assert (await client.get(f"{API}/timetable", params=params, headers=env["student_headers"])).status_code == 403
    assert (await client.delete(f"{API}/timetable-entries/{entry['id']}", headers=teacher)).status_code == 403

    other = await _setup(client, "ttrightsother")
    foreign = await client.get(f"{API}/timetable", params=params, headers=other["admin"])
    assert foreign.status_code in (403, 404)
    assert (await client.delete(f"{API}/timetable-entries/{entry['id']}", headers=other["admin"])).status_code == 404
