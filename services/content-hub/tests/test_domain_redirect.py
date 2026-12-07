def test_old_app_domain_redirects_to_new_domain(client):
    response = client.get(
        "/api/health",
        headers={"host": "app.carbonauten.com"},
        follow_redirects=False,
    )
    assert response.status_code == 308
    assert response.headers["location"] == "https://app.elphen.ag/api/health"


def test_old_app_domain_redirect_preserves_query_string(client):
    response = client.get(
        "/api/search?q=test",
        headers={"host": "app.carbonauten.com"},
        follow_redirects=False,
    )
    assert response.status_code == 308
    assert response.headers["location"] == "https://app.elphen.ag/api/search?q=test"


def test_shop_domain_is_not_redirected(client):
    """fuckco2.shop runs on the same app - must never be caught by the old-domain redirect."""
    response = client.get(
        "/api/health",
        headers={"host": "fuckco2.shop"},
        follow_redirects=False,
    )
    assert response.status_code == 200


def test_new_app_domain_is_not_redirected(client):
    response = client.get(
        "/api/health",
        headers={"host": "app.elphen.ag"},
        follow_redirects=False,
    )
    assert response.status_code == 200
