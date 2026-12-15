"""Role x endpoint permission matrix.

Each case is run once per role (owner, admin, member, viewer, outsider). The expected status for
a role is derived from the endpoint's minimum role; outsiders always get 404 so they cannot learn
that a resource exists.
"""

import pytest

from app.models import ROLE_RANK, Role

ROLES = ["owner", "admin", "member", "viewer", "outsider"]


def expected(role: str, min_role: Role, ok: int) -> int:
    if role == "outsider":
        return 404
    return ok if ROLE_RANK[Role(role)] >= ROLE_RANK[min_role] else 403


# (name, method, path template, json body, minimum role, success status)
CASES = [
    ("get org", "GET", "/orgs/{org}", None, Role.viewer, 200),
    ("rename org", "PATCH", "/orgs/{org}", {"name": "Renamed"}, Role.admin, 200),
    ("list members", "GET", "/orgs/{org}/members", None, Role.viewer, 200),
    ("add member", "POST", "/orgs/{org}/members", "NEW_MEMBER", Role.admin, 201),
    ("list projects", "GET", "/orgs/{org}/projects", None, Role.viewer, 200),
    ("create project", "POST", "/orgs/{org}/projects", {"name": "New"}, Role.admin, 201),
    ("activity feed", "GET", "/orgs/{org}/activity", None, Role.admin, 200),
    ("get project", "GET", "/projects/{project}", None, Role.viewer, 200),
    ("project stats", "GET", "/projects/{project}/stats", None, Role.viewer, 200),
    ("update project", "PATCH", "/projects/{project}", {"description": "x"}, Role.admin, 200),
    ("delete project", "DELETE", "/projects/{project}", None, Role.admin, 204),
    ("list tasks", "GET", "/projects/{project}/tasks", None, Role.viewer, 200),
    ("create task", "POST", "/projects/{project}/tasks", {"title": "T"}, Role.member, 201),
    ("get task", "GET", "/tasks/{task}", None, Role.viewer, 200),
    ("delete task", "DELETE", "/tasks/{task}", None, Role.admin, 204),
    ("assign", "PUT", "/tasks/{task}/assignees/{member_id}", None, Role.member, 200),
    ("list comments", "GET", "/tasks/{task}/comments", None, Role.viewer, 200),
    ("add comment", "POST", "/tasks/{task}/comments", {"body": "hi"}, Role.member, 201),
    ("delete org", "DELETE", "/orgs/{org}", None, Role.owner, 204),
]


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    ("name", "method", "path", "body", "min_role", "ok"), CASES, ids=[c[0] for c in CASES]
)
async def test_permission_matrix(
    client, org, make_task, user_factory, role, name, method, path, body, min_role, ok
):
    task = await make_task("owner")
    url = "/api/v1" + path.format(
        org=org.org_id, project=org.project_id, task=task["id"], member_id=org.users["member"].id
    )
    if body == "NEW_MEMBER":
        body = {"email": (await user_factory("new")).email, "role": "member"}

    r = await client.request(method, url, json=body, headers=org.users[role].headers)
    assert r.status_code == expected(role, min_role, ok), r.text


async def test_cross_tenant_ids_are_invisible(client, org):
    """The outsider owns another org; none of Acme's IDs resolve for them."""
    out = org.users["outsider"].headers
    for url in (
        f"/api/v1/orgs/{org.org_id}",
        f"/api/v1/projects/{org.project_id}",
        f"/api/v1/projects/{org.project_id}/tasks",
    ):
        r = await client.get(url, headers=out)
        assert r.status_code == 404
    # And the outsider's org list contains only their own org.
    r = await client.get("/api/v1/orgs", headers=out)
    assert [o["name"] for o in r.json()["items"]] == ["Other Inc"]
