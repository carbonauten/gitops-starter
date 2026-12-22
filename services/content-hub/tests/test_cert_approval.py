def _create_pending_renewal(auth_client) -> str:
    cert = auth_client.post(
        "/api/certificates",
        json={
            "name": "ISO",
            "category": "compliance",
            "issuer": "TUV",
            "valid_from": "2025-01-01",
            "valid_to": "2026-01-01",
            "renewal_in_progress": True,
        },
    )
    cert_id = cert.json()["certificate"]["id"]
    auth_client.post(f"/api/workflow/certificates/{cert_id}/request-renewal")
    return cert_id


def test_editor_without_flag_cannot_approve_certificate_renewal(auth_client):
    cert_id = _create_pending_renewal(auth_client)
    denied = auth_client.post(f"/api/workflow/certificates/{cert_id}/approve-renewal")
    assert denied.status_code == 403


def test_editor_with_cert_approval_flag_can_approve_certificate_renewal(auth_client, it_auth_client):
    cert_id = _create_pending_renewal(auth_client)

    me = auth_client.get("/api/auth/me").json()["user"]
    enabled = it_auth_client.patch(
        f"/api/user/users/{me['db_id']}/cert-approval",
        json={"can_approve_certificates": True},
    )
    assert enabled.status_code == 200
    assert enabled.json()["user"]["can_approve_certificates"] is True

    approved = auth_client.post(f"/api/workflow/certificates/{cert_id}/approve-renewal")
    assert approved.status_code == 200
    assert approved.json()["certificate"]["renewal_approval_status"] == "approved"


def test_employee_cert_approval_toggle(it_auth_client):
    created = it_auth_client.post(
        "/api/user/users",
        json={
            "email": "cert-editor@example.com",
            "name": "Cert Editor",
            "password": "password123",
            "role": "editor",
            "can_approve_certificates": False,
        },
    )
    assert created.status_code == 200
    user = created.json()["user"]
    assert user["can_approve_certificates"] is False

    enabled = it_auth_client.patch(
        f"/api/user/users/{user['db_id']}/cert-approval",
        json={"can_approve_certificates": True},
    )
    assert enabled.status_code == 200
    assert enabled.json()["user"]["can_approve_certificates"] is True
