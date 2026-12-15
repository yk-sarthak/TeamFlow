from datetime import date, timedelta

API = "/api/v1"


async def test_project_name_unique_per_org_but_reusable_after_delete(client, org):
    owner = org.users["owner"].headers
    url = f"{API}/orgs/{org.org_id}/projects"
    r = await client.post(url, json={"name": "website"}, headers=owner)  # case-insensitive dupe
    assert r.status_code == 409

    assert (
        await client.delete(f"{API}/projects/{org.project_id}", headers=owner)
    ).status_code == 204
    r = await client.post(url, json={"name": "Website"}, headers=owner)
    assert r.status_code == 201  # partial unique index ignores soft-deleted rows


async def test_rename_conflict(client, org):
    owner = org.users["owner"].headers
    await client.post(f"{API}/orgs/{org.org_id}/projects", json={"name": "API"}, headers=owner)
    r = await client.patch(f"{API}/projects/{org.project_id}", json={"name": "api"}, headers=owner)
    assert r.status_code == 409


async def test_archive_hides_project_and_blocks_new_tasks(client, org):
    owner = org.users["owner"].headers
    r = await client.patch(
        f"{API}/projects/{org.project_id}", json={"is_archived": True}, headers=owner
    )
    assert r.status_code == 200 and r.json()["is_archived"] is True

    r = await client.get(f"{API}/orgs/{org.org_id}/projects", headers=owner)
    assert r.json()["total"] == 0
    r = await client.get(f"{API}/orgs/{org.org_id}/projects?include_archived=true", headers=owner)
    assert r.json()["total"] == 1

    r = await client.post(
        f"{API}/projects/{org.project_id}/tasks", json={"title": "x"}, headers=owner
    )
    assert r.status_code == 409

    r = await client.get(f"{API}/orgs/{org.org_id}/activity", headers=owner)
    assert r.json()["items"][0]["action"] == "archived"


async def test_soft_deleted_project_and_its_tasks_disappear(client, org, make_task):
    task = await make_task()
    owner = org.users["owner"].headers
    await client.delete(f"{API}/projects/{org.project_id}", headers=owner)
    assert (await client.get(f"{API}/projects/{org.project_id}", headers=owner)).status_code == 404
    assert (await client.get(f"{API}/tasks/{task['id']}", headers=owner)).status_code == 404


async def test_project_stats(client, org, make_task):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    await make_task(status="done")
    await make_task(status="done", due_date=yesterday)  # done, so not overdue
    await make_task(status="in_progress", due_date=yesterday)  # overdue
    await make_task()
    deleted = await make_task(status="todo")
    await client.delete(f"{API}/tasks/{deleted['id']}", headers=org.users["admin"].headers)

    r = await client.get(
        f"{API}/projects/{org.project_id}/stats", headers=org.users["viewer"].headers
    )
    s = r.json()
    assert s["total"] == 4
    assert s["by_status"] == {"todo": 1, "in_progress": 1, "in_review": 0, "done": 2}
    assert s["overdue"] == 1
    assert s["completion_rate"] == 0.5


async def test_stats_empty_project(client, org):
    r = await client.get(
        f"{API}/projects/{org.project_id}/stats", headers=org.users["owner"].headers
    )
    assert r.json()["total"] == 0 and r.json()["completion_rate"] == 0.0
