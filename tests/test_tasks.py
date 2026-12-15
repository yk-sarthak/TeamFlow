from datetime import date, timedelta

API = "/api/v1"


async def test_create_task_with_assignees(client, org, make_task):
    u = org.users
    task = await make_task(
        title="Build login",
        priority="high",
        assignee_ids=[u["member"].id, u["viewer"].id, u["member"].id],  # duplicate ignored
    )
    assert task["status"] == "todo" and task["priority"] == "high"
    assert sorted(a["id"] for a in task["assignees"]) == sorted([u["member"].id, u["viewer"].id])
    assert task["created_by"] == u["member"].id


async def test_assignee_must_belong_to_org(client, org):
    r = await client.post(
        f"{API}/projects/{org.project_id}/tasks",
        json={"title": "x", "assignee_ids": [org.users["outsider"].id]},
        headers=org.users["member"].headers,
    )
    assert r.status_code == 400
    task = (
        await client.post(
            f"{API}/projects/{org.project_id}/tasks",
            json={"title": "y"},
            headers=org.users["member"].headers,
        )
    ).json()
    r = await client.put(
        f"{API}/tasks/{task['id']}/assignees/{org.users['outsider'].id}",
        headers=org.users["member"].headers,
    )
    assert r.status_code == 400


async def test_member_can_edit_own_or_assigned_tasks_only(client, org, make_task):
    u = org.users
    owners_task = await make_task("owner", title="Owner's")
    url = f"{API}/tasks/{owners_task['id']}"

    r = await client.patch(url, json={"status": "in_progress"}, headers=u["member"].headers)
    assert r.status_code == 403

    # Once assigned, the member may edit it.
    await client.put(f"{url}/assignees/{u['member'].id}", headers=u["owner"].headers)
    r = await client.patch(url, json={"status": "in_progress"}, headers=u["member"].headers)
    assert r.status_code == 200 and r.json()["status"] == "in_progress"

    # Own task.
    own = await make_task("member")
    r = await client.patch(
        f"{API}/tasks/{own['id']}", json={"title": "Renamed"}, headers=u["member"].headers
    )
    assert r.status_code == 200

    # Viewers can never edit; admins can edit anything.
    r = await client.patch(url, json={"title": "v"}, headers=u["viewer"].headers)
    assert r.status_code == 403
    r = await client.patch(url, json={"priority": "urgent"}, headers=u["admin"].headers)
    assert r.status_code == 200


async def test_update_rejects_null_required_fields(client, org, make_task):
    t = await make_task()
    r = await client.patch(
        f"{API}/tasks/{t['id']}", json={"title": None}, headers=org.users["member"].headers
    )
    assert r.status_code == 400


async def test_assign_is_idempotent_and_unassign(client, org, make_task):
    t = await make_task()
    h = org.users["member"].headers
    url = f"{API}/tasks/{t['id']}/assignees/{org.users['viewer'].id}"
    for _ in range(2):
        r = await client.put(url, headers=h)
        assert r.status_code == 200
    assert len(r.json()["assignees"]) == 1
    assert (await client.delete(url, headers=h)).status_code == 204
    assert (await client.delete(url, headers=h)).status_code == 404


async def test_soft_delete_task(client, org, make_task):
    t = await make_task()
    admin = org.users["admin"].headers
    assert (await client.delete(f"{API}/tasks/{t['id']}", headers=admin)).status_code == 204
    assert (await client.get(f"{API}/tasks/{t['id']}", headers=admin)).status_code == 404
    r = await client.get(f"{API}/projects/{org.project_id}/tasks", headers=admin)
    assert r.json()["total"] == 0


async def test_filters_sort_search_and_pagination(client, org, make_task):
    u = org.users
    today = date.today()
    await make_task(title="Fix login bug", priority="urgent", due_date=str(today + timedelta(3)))
    await make_task(title="Write docs", priority="low", status="done")
    await make_task(
        title="Design dashboard",
        description="Charts for the login page",
        priority="high",
        status="in_progress",
        due_date=str(today + timedelta(10)),
        assignee_ids=[u["viewer"].id],
    )
    await make_task(title="Refactor", priority="medium", due_date=str(today + timedelta(1)))
    base = f"{API}/projects/{org.project_id}/tasks"
    h = u["viewer"].headers

    async def titles(query: str) -> list[str]:
        r = await client.get(f"{base}?{query}", headers=h)
        assert r.status_code == 200, r.text
        return [t["title"] for t in r.json()["items"]]

    assert set(await titles("status=todo,in_progress")) == {
        "Fix login bug",
        "Design dashboard",
        "Refactor",
    }
    assert await titles("priority=urgent") == ["Fix login bug"]
    assert await titles(f"assignee_id={u['viewer'].id}") == ["Design dashboard"]
    assert set(await titles(f"due_before={today + timedelta(5)}")) == {"Fix login bug", "Refactor"}
    # Full-text matches the description too; ILIKE catches partial words.
    assert set(await titles("q=login")) == {"Fix login bug", "Design dashboard"}
    assert await titles("q=dash") == ["Design dashboard"]
    # Enum order sort: urgent > high > medium > low.
    assert await titles("sort=-priority") == [
        "Fix login bug",
        "Design dashboard",
        "Refactor",
        "Write docs",
    ]
    # Null due dates sort last in both directions.
    assert (await titles("sort=due_date"))[-1] == "Write docs"
    assert (await titles("sort=-due_date"))[-1] == "Write docs"

    r = await client.get(f"{base}?sort=title&page=2&page_size=3", headers=h)
    body = r.json()
    assert body["total"] == 4 and [t["title"] for t in body["items"]] == ["Write docs"]


async def test_invalid_filter_and_sort(client, org):
    h = org.users["viewer"].headers
    base = f"{API}/projects/{org.project_id}/tasks"
    assert (await client.get(f"{base}?status=nope", headers=h)).status_code == 400
    assert (await client.get(f"{base}?sort=password", headers=h)).status_code == 400
    assert (await client.get(f"{base}?priority=extreme", headers=h)).status_code == 422


async def test_comments(client, org, make_task):
    u = org.users
    t = await make_task()
    url = f"{API}/tasks/{t['id']}/comments"
    r = await client.post(url, json={"body": "First!"}, headers=u["member"].headers)
    assert r.status_code == 201
    comment = r.json()
    assert comment["author"]["id"] == u["member"].id
    await client.post(url, json={"body": "Second"}, headers=u["admin"].headers)

    r = await client.get(url, headers=u["viewer"].headers)
    assert [c["body"] for c in r.json()["items"]] == ["First!", "Second"]

    # Viewer cannot comment; another member cannot delete; author and admin can.
    assert (
        await client.post(url, json={"body": "x"}, headers=u["viewer"].headers)
    ).status_code == 403
    other_member = await _second_member(client, org)
    r = await client.delete(f"{API}/comments/{comment['id']}", headers=other_member)
    assert r.status_code == 403
    r = await client.delete(f"{API}/comments/{comment['id']}", headers=u["member"].headers)
    assert r.status_code == 204
    r = await client.delete(f"{API}/comments/{comment['id']}", headers=u["admin"].headers)
    assert r.status_code == 404
    r = await client.get(url, headers=u["viewer"].headers)
    assert r.json()["total"] == 1


async def _second_member(client, org) -> dict:
    email, pw = "member2@example.com", "s3cure-password"
    await client.post(
        f"{API}/auth/register", json={"email": email, "password": pw, "full_name": "M2"}
    )
    await client.post(
        f"{API}/orgs/{org.org_id}/members",
        json={"email": email, "role": "member"},
        headers=org.users["owner"].headers,
    )
    tok = (await client.post(f"{API}/auth/login", json={"email": email, "password": pw})).json()
    return {"Authorization": f"Bearer {tok['access_token']}"}


async def test_unknown_task_and_comment(client, org):
    h = org.users["owner"].headers
    zero = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"{API}/tasks/{zero}", headers=h)).status_code == 404
    assert (await client.delete(f"{API}/comments/{zero}", headers=h)).status_code == 404
    assert (await client.get(f"{API}/projects/{zero}", headers=h)).status_code == 404
