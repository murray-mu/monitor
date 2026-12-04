from __future__ import annotations

import time


def test_health(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["fakeCamera"] is True


def test_devices_are_discovered(client):
    response = client.get("/api/devices")
    assert response.status_code == 200
    devices = response.json()["devices"]
    assert [device["id"] for device in devices] == ["demo0", "demo1"]
    assert all(device["available"] for device in devices)


def test_index_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "视野" in response.text
    assert "/static/app.js" in response.text


def test_index_page_includes_customer_chat(client):
    response = client.get("/")
    assert response.status_code == 200
    assert 'id="chat"' in response.text
    assert 'id="chat-input"' in response.text
    assert "/static/chat.js" in response.text


def test_chat_script_is_served(client):
    response = client.get("/static/chat.js")
    assert response.status_code == 200
    assert "monitor.chat.v1" in response.text


def test_stream_returns_mjpeg_frames(client):
    with client.stream("GET", "/api/stream", params={"device": "demo0", "frames": 2}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("multipart/x-mixed-replace")
        body = response.read()

    assert body.count(b"--frame") == 2
    assert body.count(b"\xff\xd8\xff") == 2


def test_snapshot_is_jpeg(client):
    response = client.get("/api/snapshot", params={"device": "demo0"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content[:3] == b"\xff\xd8\xff"


def test_snapshot_save_and_list(client):
    response = client.post("/api/snapshot/save", params={"device": "demo0"})
    assert response.status_code == 200
    name = response.json()["name"]
    assert name.endswith(".jpg")

    listing = client.get("/api/snapshots").json()["items"]
    assert any(item["name"] == name for item in listing)

    download = client.get(f"/api/snapshots/{name}")
    assert download.status_code == 200
    assert download.content[:2] == b"\xff\xd8"


def test_record_start_and_stop(client):
    client.get("/api/snapshot", params={"device": "demo0"})
    started = client.post("/api/record/start", params={"device": "demo0"})
    assert started.status_code == 200, started.text
    name = started.json()["name"]

    time.sleep(1.2)
    stopped = client.post("/api/record/stop", params={"device": "demo0"})
    assert stopped.status_code == 200, stopped.text
    payload = stopped.json()
    assert payload["name"] == name
    assert payload["frames"] > 0
    assert payload["size"] > 0

    listing = client.get("/api/recordings").json()["items"]
    assert any(item["name"] == name for item in listing)

    file_response = client.get(f"/api/recordings/{name}")
    assert file_response.status_code == 200
    assert len(file_response.content) > 0


def test_stop_without_recording_is_rejected(client):
    response = client.post("/api/record/stop", params={"device": "demo0"})
    assert response.status_code == 409


def test_motion_toggle(client):
    client.get("/api/snapshot", params={"device": "demo0"})
    enabled = client.post("/api/motion", params={"device": "demo0", "enabled": True})
    assert enabled.status_code == 200
    time.sleep(1.0)

    state = client.get("/api/motion", params={"device": "demo0"}).json()
    assert state["enabled"] is True
    assert isinstance(state["boxes"], list)

    disabled = client.post("/api/motion", params={"device": "demo0", "enabled": False})
    assert disabled.status_code == 200
    assert client.get("/api/motion", params={"device": "demo0"}).json()["enabled"] is False


def test_events_endpoint(client):
    assert client.get("/api/events").status_code == 200
    assert client.delete("/api/events").status_code == 200


def test_unknown_device_returns_404(client):
    assert client.get("/api/snapshot", params={"device": "cam99"}).status_code == 404
    assert client.get("/api/snapshot", params={"device": "nope"}).status_code == 404


def test_path_traversal_is_blocked(client):
    response = client.get("/api/snapshots/..%2F..%2Fetc%2Fpasswd")
    assert response.status_code in (400, 404)


def test_token_authentication(auth_client):
    assert auth_client.get("/healthz").status_code == 200
    assert auth_client.get("/api/devices").status_code == 401

    via_header = auth_client.get("/api/devices", headers={"X-Monitor-Token": "s3cret"})
    assert via_header.status_code == 200

    via_query = auth_client.get("/api/devices", params={"token": "s3cret"})
    assert via_query.status_code == 200
    assert via_query.cookies.get("monitor_token") == "s3cret"

    auth_client.cookies.clear()
    page = auth_client.get("/", follow_redirects=False)
    assert page.status_code in (302, 307)
    assert page.headers["location"] == "/login"

    wrong = auth_client.post("/login", content="token=wrong", headers={"content-type": "application/x-www-form-urlencoded"})
    assert wrong.status_code == 401

    right = auth_client.post(
        "/login", content="token=s3cret", headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False
    )
    assert right.status_code == 303
    assert right.cookies.get("monitor_token") == "s3cret"
