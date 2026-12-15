API = "/api/v1"


async def test_creator_becomes_owner_and_slug_generated(client, user_factory):
    u = await user_factory("o")
    r = await client.post(f"{API}/orgs", json={"name": "My Team!"}, headers=u.headers)
    assert r.status_code == 201
    org = r.json()
    assert org["slug"] == "my-team"
    r = await client.get(f"{API}/orgs/{org['id']}", headers=u.headers)
    assert r.json()["role"] == "owner"

    # Same name again gets a unique suffixed slug.
    r = await client.post(f"{API}/orgs", json={"name": "My Team!"}, headers=u.headers)
    assert r.json()["slug"].startswith("my-team-")

    # An explicit slug that is taken conflicts.
    r = await client.post(f"{API}/orgs", json={"name": "X", "slug": "my-team"}, headers=u.headers)
    assert r.status_code == 409
    r = await client.post(f"{API}/orgs", json={"name": "X", "slug": "x-team"}, headers=u.headers)
    assert r.json()["slug"] == "x-team"


async def test_list_my_orgs_paginated(client, user_factory):
    u = await user_factory("p")
    for i in range(3):
        await client.post(f"{API}/orgs", json={"name": f"Org {i}"}, headers=u.headers)
    r = await client.get(f"{API}/orgs?page=2&page_size=2", headers=u.headers)
    body = r.json()
    assert body["total"] == 3 and body["page"] == 2 and len(body["items"]) == 1
    assert body["items"][0]["role"] == "owner"


async def test_page_size_capped(client, user_factory):
    u = await user_factory("q")
    r = await client.get(f"{API}/orgs?page_size=101", headers=u.headers)
    assert r.status_code == 422


async def test_member_listing(client, org):
    r = await client.get(f"{API}/orgs/{org.org_id}/members", headers=org.users["viewer"].headers)
    assert r.status_code == 200
    roles = sorted(m["role"] for m in r.json()["items"])
    assert roles == ["admin", "member", "owner", "viewer"]


async def test_add_member_rules(client, org, user_factory):
    admin = org.users["admin"].headers
    url = f"{API}/orgs/{org.org_id}/members"
    newbie = await user_factory("newbie")
    # Admins cannot create owners.
    r = await client.post(url, json={"email": newbie.email, "role": "owner"}, headers=admin)
    assert r.status_code == 403
    # Unknown email.
    r = await client.post(url, json={"email": "nobody@example.com"}, headers=admin)
    assert r.status_code == 404
    # Already a member.
    r = await client.post(url, json={"email": org.users["member"].email}, headers=admin)
    assert r.status_code == 409


async def test_change_role_rules(client, org):
    base = f"{API}/orgs/{org.org_id}/members"
    admin, owner = org.users["admin"].headers, org.users["owner"].headers

    r = await client.patch(
        f"{base}/{org.users['member'].id}", json={"role": "admin"}, headers=admin
    )
    assert r.status_code == 200 and r.json()["role"] == "admin"

    # Admin cannot promote to owner or demote the owner.
    r = await client.patch(
        f"{base}/{org.users['viewer'].id}", json={"role": "owner"}, headers=admin
    )
    assert r.status_code == 403
    r = await client.patch(f"{base}/{org.users['owner'].id}", json={"role": "admin"}, headers=admin)
    assert r.status_code == 403

    # The last owner cannot demote themselves...
    r = await client.patch(f"{base}/{org.users['owner'].id}", json={"role": "admin"}, headers=owner)
    assert r.status_code == 400
    # ...but can transfer ownership first.
    r = await client.patch(f"{base}/{org.users['admin'].id}", json={"role": "owner"}, headers=owner)
    assert r.status_code == 200
    r = await client.patch(f"{base}/{org.users['owner'].id}", json={"role": "admin"}, headers=owner)
    assert r.status_code == 200

    r = await client.patch(
        f"{base}/00000000-0000-0000-0000-000000000000", json={"role": "member"}, headers=owner
    )
    assert r.status_code == 404


async def test_remove_member_rules(client, org):
    base = f"{API}/orgs/{org.org_id}/members"
    u = org.users

    # Members cannot remove others, but can leave.
    r = await client.delete(f"{base}/{u['viewer'].id}", headers=u["member"].headers)
    assert r.status_code == 403
    r = await client.delete(f"{base}/{u['member'].id}", headers=u["member"].headers)
    assert r.status_code == 204
    r = await client.get(f"{API}/orgs/{org.org_id}", headers=u["member"].headers)
    assert r.status_code == 404  # no longer a member

    # Admin cannot remove the owner; nobody can remove the last owner.
    r = await client.delete(f"{base}/{u['owner'].id}", headers=u["admin"].headers)
    assert r.status_code == 403
    r = await client.delete(f"{base}/{u['owner'].id}", headers=u["owner"].headers)
    assert r.status_code == 400

    r = await client.delete(f"{base}/{u['viewer'].id}", headers=u["admin"].headers)
    assert r.status_code == 204


async def test_delete_org_cascades(client, org, make_task):
    task = await make_task()
    owner = org.users["owner"].headers
    r = await client.delete(f"{API}/orgs/{org.org_id}", headers=owner)
    assert r.status_code == 204
    assert (await client.get(f"{API}/orgs/{org.org_id}", headers=owner)).status_code == 404
    assert (await client.get(f"{API}/tasks/{task['id']}", headers=owner)).status_code == 404


async def test_rename_org_logs_activity(client, org):
    owner = org.users["owner"].headers
    r = await client.patch(f"{API}/orgs/{org.org_id}", json={"name": "Acme Inc"}, headers=owner)
    assert r.json()["name"] == "Acme Inc"
    r = await client.get(f"{API}/orgs/{org.org_id}/activity", headers=owner)
    top = r.json()["items"][0]
    assert top["entity_type"] == "organization" and top["action"] == "updated"
    assert top["changes"] == {"name": {"from": "Acme Corp", "to": "Acme Inc"}}
