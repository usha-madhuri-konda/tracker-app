PASSWORD = "correct-horse-battery"


def sign_up_and_log_in(client, username):
    client.post("/register", data={"username": username, "password": PASSWORD})
    return client.post(
        "/login",
        data={"username": username, "password": PASSWORD},
        follow_redirects=True,
    )


def test_healthz_needs_no_login(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"


def test_api_requires_login(client):
    response = client.get("/entries")
    assert response.status_code == 401
    assert response.get_json() == {"error": "authentication required"}


def test_register_and_login_reach_the_home_page(client):
    response = sign_up_and_log_in(client, "alice")
    assert response.status_code == 200
    assert "Add a learning entry" in response.get_data(as_text=True)


def test_wrong_password_is_rejected(client):
    client.post("/register", data={"username": "alice", "password": PASSWORD})
    response = client.post(
        "/login",
        data={"username": "alice", "password": "not-the-password"},
        follow_redirects=True,
    )
    assert "Invalid username or password." in response.get_data(as_text=True)
    assert client.get("/entries").status_code == 401


def test_create_and_list_entries(client):
    sign_up_and_log_in(client, "alice")
    created = client.post("/entries", json={"topic": "Docker", "hours_spent": 2})
    assert created.status_code == 201
    listed = client.get("/entries").get_json()
    assert [e["topic"] for e in listed] == ["Docker"]


def test_entry_without_topic_is_rejected(client):
    sign_up_and_log_in(client, "alice")
    response = client.post("/entries", json={"hours_spent": 1})
    assert response.status_code == 400


def test_users_cannot_see_each_others_entries(client, other_client):
    sign_up_and_log_in(client, "alice")
    entry_id = client.post("/entries", json={"topic": "Private"}).get_json()["id"]

    sign_up_and_log_in(other_client, "bob")
    assert other_client.get(f"/entries/{entry_id}").status_code == 404
    assert other_client.delete(f"/entries/{entry_id}").status_code == 404
    assert other_client.get("/entries").get_json() == []


def test_stage_can_be_created_and_updated(client):
    sign_up_and_log_in(client, "alice")
    created = client.post("/stages", json={"company": "Acme", "stage_name": "Applied"})
    assert created.status_code == 201
    stage_id = created.get_json()["id"]

    updated = client.put(f"/stages/{stage_id}", json={"stage_name": "Interview"})
    assert updated.status_code == 200
    assert updated.get_json()["stage_name"] == "Interview"

def test_database_connections_are_checked_before_use(client):
    options = client.application.config["SQLALCHEMY_ENGINE_OPTIONS"]
    assert options["pool_pre_ping"] is True

def test_database_uri_escapes_the_password(monkeypatch):
    from sqlalchemy.engine import make_url

    from app import build_database_uri

    password = "p@ss/w:rd#1"
    monkeypatch.setenv("POSTGRES_HOST", "tracker-db")
    monkeypatch.setenv("POSTGRES_DB", "trackerdb")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    url = build_database_uri()
    assert url.host == "tracker-db"
    assert url.database == "trackerdb"
    assert url.password == password
    rendered = url.render_as_string(hide_password=False)
    assert password not in rendered
    assert make_url(rendered).password == password


def test_database_uri_falls_back_to_sqlite(monkeypatch):
    from app import build_database_uri

    for name in ("POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    assert build_database_uri() == "sqlite:///tracker.db"


def scrape(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def metric_value(client, name, **labels):
    from prometheus_client.parser import text_string_to_metric_families

    for family in text_string_to_metric_families(scrape(client)):
        for sample in family.samples:
            if sample.name == name and sample.labels == labels:
                return sample.value
    return 0.0


def test_metrics_need_no_login(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.content_type.startswith("text/plain")
    assert "http_requests_total" in response.get_data(as_text=True)


def test_requests_are_counted_by_route_and_status(client):
    labels = {"method": "GET", "route": "/entries", "status": "401"}
    before = metric_value(client, "http_requests_total", **labels)
    client.get("/entries")
    assert metric_value(client, "http_requests_total", **labels) == before + 1


def test_latency_is_recorded(client):
    labels = {"method": "GET", "route": "/entries"}
    before = metric_value(client, "http_request_duration_seconds_count", **labels)
    client.get("/entries")
    after = metric_value(client, "http_request_duration_seconds_count", **labels)
    assert after == before + 1


def test_labels_use_the_route_not_the_raw_path(client):
    sign_up_and_log_in(client, "alice")
    entry_id = client.post("/entries", json={"topic": "Docker"}).get_json()["id"]
    client.get(f"/entries/{entry_id}")
    body = scrape(client)
    assert 'route="/entries/<int:entry_id>"' in body
    assert f'route="/entries/{entry_id}"' not in body


def test_unknown_paths_share_one_label(client):
    client.get("/no-such-page-one")
    client.get("/no-such-page-two")
    body = scrape(client)
    assert 'route="unmatched"' in body
    assert "no-such-page" not in body


def test_unusual_methods_share_one_label(client):
    client.open("/entries", method="BREW")
    body = scrape(client)
    assert 'method="OTHER"' in body
    assert "BREW" not in body


def test_probe_and_scrape_requests_are_not_counted(client):
    client.get("/healthz")
    body = scrape(client)
    assert 'route="/healthz"' not in body
    assert 'route="/metrics"' not in body
