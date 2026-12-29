"""Granular admin-permission flags: article approval, the 6 delegable Admin
nav flags, and the privilege-escalation guards around delegated user
management (a non-IT-master holding can_manage_employees must never be able
to grant it_master, or touch an actual IT master's account)."""

from conftest import TEST_PASSWORD

PASSWORD = "password123"


def _create_delegate(admin_client, email: str, role: str = "editor", **flags):
    created = admin_client.post(
        "/api/user/users",
        json={"email": email, "name": email.split("@")[0], "password": PASSWORD, "role": role, **flags},
    )
    assert created.status_code == 200, created.text
    return created.json()["user"]


def _login_as(client, email: str, password: str = PASSWORD):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["user"]


def test_article_approval_flag_delegates_without_it_master(auth_client, it_auth_client):
    create = auth_client.post("/api/articles", json={"title": "Delegated approval", "content": "<p>x</p>"})
    article_id = create.json()["article"]["id"]
    auth_client.post(f"/api/workflow/articles/{article_id}/submit")

    delegate = _create_delegate(it_auth_client, "article-approver@example.com", can_approve_articles=True)
    _login_as(it_auth_client, delegate["email"])

    approve = it_auth_client.post(f"/api/workflow/articles/{article_id}/approve", json={})
    assert approve.status_code == 200
    assert approve.json()["article"]["status"] == "published"


def test_editor_without_article_approval_flag_cannot_approve(auth_client, it_auth_client):
    create = auth_client.post("/api/articles", json={"title": "No flag", "content": "<p>x</p>"})
    article_id = create.json()["article"]["id"]
    auth_client.post(f"/api/workflow/articles/{article_id}/submit")

    delegate = _create_delegate(it_auth_client, "no-approval@example.com")
    _login_as(it_auth_client, delegate["email"])

    denied = it_auth_client.post(f"/api/workflow/articles/{article_id}/approve", json={})
    assert denied.status_code == 403


ADMIN_FLAG_ROUTES = [
    ("can_manage_m365", "/api/m365/users"),
    ("can_manage_mail_server", "/api/mail-server/status"),
    ("can_manage_imap", "/api/imap-mail/accounts"),
    ("can_manage_devices", "/api/fleet-devices"),
    ("can_view_audit_log", "/api/audit"),
]


def test_granular_admin_flags_grant_their_own_route_only(it_auth_client):
    it_master_email = it_auth_client.get("/api/auth/me").json()["user"]["email"]
    for flag, route in ADMIN_FLAG_ROUTES:
        email = f"{flag}@example.com"
        _create_delegate(it_auth_client, email, **{flag: True})
        _login_as(it_auth_client, email)

        allowed = it_auth_client.get(route)
        assert allowed.status_code != 403, f"{flag} should grant {route}"

        other_route = next(r for f, r in ADMIN_FLAG_ROUTES if f != flag)
        blocked = it_auth_client.get(other_route)
        assert blocked.status_code == 403, f"{flag} should NOT grant {other_route}"

        _login_as(it_auth_client, it_master_email, TEST_PASSWORD)


def test_employee_manager_flag_grants_user_management(it_auth_client):
    _create_delegate(it_auth_client, "hr@example.com", can_manage_employees=True)
    _login_as(it_auth_client, "hr@example.com")

    listed = it_auth_client.get("/api/user/users")
    assert listed.status_code == 200


def test_employee_manager_cannot_self_promote_to_it_master(it_auth_client):
    delegate = _create_delegate(it_auth_client, "hr-escalation@example.com", can_manage_employees=True)
    _login_as(it_auth_client, "hr-escalation@example.com")

    escalate = it_auth_client.patch(
        f"/api/user/users/{delegate['db_id']}/role",
        json={"role": "it_master"},
    )
    assert escalate.status_code == 403


def test_employee_manager_cannot_promote_someone_else_to_it_master(it_auth_client):
    delegate = _create_delegate(it_auth_client, "hr-other-escalation@example.com", can_manage_employees=True)
    target = _create_delegate(it_auth_client, "promotion-target@example.com")
    _login_as(it_auth_client, delegate["email"])

    escalate = it_auth_client.patch(
        f"/api/user/users/{target['db_id']}/role",
        json={"role": "it_master"},
    )
    assert escalate.status_code == 403


def test_employee_manager_cannot_modify_an_actual_it_master_account(it_auth_client):
    me = it_auth_client.get("/api/auth/me").json()["user"]
    delegate = _create_delegate(it_auth_client, "hr-vs-it-master@example.com", can_manage_employees=True)
    _login_as(it_auth_client, delegate["email"])

    blocked_deactivate = it_auth_client.patch(
        f"/api/user/users/{me['db_id']}/active",
        json={"is_active": False},
    )
    assert blocked_deactivate.status_code == 403

    blocked_password = it_auth_client.patch(
        f"/api/user/users/{me['db_id']}/password",
        json={"password": "takeover12345"},
    )
    assert blocked_password.status_code == 403


def test_employee_manager_cannot_invite_as_it_master(it_auth_client):
    _create_delegate(it_auth_client, "hr-invite-escalation@example.com", can_manage_employees=True)
    _login_as(it_auth_client, "hr-invite-escalation@example.com")

    invite = it_auth_client.post(
        "/api/user/invites",
        json={"email": "new-it-master@example.com", "role": "it_master"},
    )
    assert invite.status_code == 403


def test_unknown_permission_flag_slug_returns_404(it_auth_client):
    delegate = _create_delegate(it_auth_client, "unknown-flag@example.com")
    response = it_auth_client.patch(
        f"/api/user/users/{delegate['db_id']}/permissions/not-a-real-flag",
        json={"enabled": True},
    )
    assert response.status_code == 404


def test_employee_manager_cannot_grant_flags_they_do_not_hold(it_auth_client):
    manager = _create_delegate(it_auth_client, "hr-grant-limit@example.com", can_manage_employees=True)
    target = _create_delegate(it_auth_client, "grant-target@example.com")
    _login_as(it_auth_client, manager["email"])

    self_grant = it_auth_client.patch(
        f"/api/user/users/{manager['db_id']}/permissions/m365-management",
        json={"enabled": True},
    )
    assert self_grant.status_code == 403

    other_grant = it_auth_client.patch(
        f"/api/user/users/{target['db_id']}/permissions/imap-management",
        json={"enabled": True},
    )
    assert other_grant.status_code == 403

    created = it_auth_client.post(
        "/api/user/users",
        json={
            "email": "puppet-m365@example.com",
            "name": "Puppet",
            "password": PASSWORD,
            "role": "editor",
            "can_manage_m365": True,
        },
    )
    assert created.status_code == 403


def test_employee_manager_can_grant_a_flag_they_already_hold(it_auth_client):
    manager = _create_delegate(
        it_auth_client,
        "hr-and-imap@example.com",
        can_manage_employees=True,
        can_manage_imap=True,
    )
    target = _create_delegate(it_auth_client, "imap-delegate@example.com")
    _login_as(it_auth_client, manager["email"])

    granted = it_auth_client.patch(
        f"/api/user/users/{target['db_id']}/permissions/imap-management",
        json={"enabled": True},
    )
    assert granted.status_code == 200
    assert granted.json()["user"]["can_manage_imap"] is True


def test_employee_manager_cannot_delete_it_master_group_mapping(it_auth_client):
    created = it_auth_client.post(
        "/api/user/group-mappings",
        json={"entra_group_id": "grp-it-lock", "entra_group_name": "IT", "role": "it_master"},
    )
    assert created.status_code == 200
    mapping_id = created.json()["mapping"]["id"]

    manager = _create_delegate(it_auth_client, "hr-mapping-delete@example.com", can_manage_employees=True)
    _login_as(it_auth_client, manager["email"])

    deleted = it_auth_client.delete(f"/api/user/group-mappings/{mapping_id}")
    assert deleted.status_code == 403

    listing = it_auth_client.get("/api/user/group-mappings")
    assert any(row["id"] == mapping_id for row in listing.json()["mappings"])
