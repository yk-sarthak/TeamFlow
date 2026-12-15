API = "/api/v1"


async def test_every_write_is_audited_with_diffs(client, org, make_task):
    u = org.users
    t = await make_task(title="Ship v1", assignee_ids=[u["member"].id])
    tid = t["id"]
    await client.patch(
        f"{API}/tasks/{tid}", json={"status": "in_review"}, headers=u["member"].headers
    )
    await client.patch(
        f"{API}/tasks/{tid}",
        json={"title": "Ship v1.0", "priority": "high"},
        headers=u["member"].headers,
    )
    # A no-op update writes no log entry.
    await client.patch(
        f"{API}/tasks/{tid}", json={"title": "Ship v1.0"}, headers=u["member"].headers
    )
    await client.post(
        f"{API}/tasks/{tid}/comments", json={"body": "LGTM"}, headers=u["admin"].headers
    )
    await client.delete(f"{API}/tasks/{tid}", headers=u["admin"].headers)

    r = await client.get(
        f"{API}/orgs/{org.org_id}/activity?page_size=50", headers=u["owner"].headers
    )
    logs = [x for x in r.json()["items"] if x["entity_id"] == tid]
    actions = [x["action"] for x in reversed(logs)]  # feed is newest first
    assert actions == ["created", "status_changed", "updated", "deleted"]

    by_action = {x["action"]: x for x in logs}
    assert by_action["status_changed"]["changes"] == {"status": {"from": "todo", "to": "in_review"}}
    assert by_action["updated"]["changes"] == {
        "title": {"from": "Ship v1", "to": "Ship v1.0"},
        "priority": {"from": "medium", "to": "high"},
    }
    assert by_action["created"]["changes"]["assignees"]["to"] == [u["member"].id]
    assert by_action["deleted"]["actor_id"] == u["admin"].id


async def test_membership_changes_are_logged(client, org):
    owner = org.users["owner"].headers
    await client.patch(
        f"{API}/orgs/{org.org_id}/members/{org.users['viewer'].id}",
        json={"role": "member"},
        headers=owner,
    )
    r = await client.get(f"{API}/orgs/{org.org_id}/activity", headers=owner)
    top = r.json()["items"][0]
    assert top["entity_type"] == "membership"
    assert top["changes"] == {"role": {"from": "viewer", "to": "member"}}
