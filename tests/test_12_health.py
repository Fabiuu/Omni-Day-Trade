import time

from fastapi.testclient import TestClient

from engine.health import HealthReporter, build_app


def test_health_ok_has_complete_payload():
    reporter = HealthReporter()
    reporter.touch()
    reporter.set_ws(True)

    response = TestClient(build_app(reporter)).get("/health")

    assert response.status_code == 200
    assert set(response.json()) == {
        "status", "uptime_s", "ws_connected", "mode", "last_activity_age_s"
    }
    assert response.json()["status"] == "ok"
    assert response.json()["ws_connected"] is True


def test_health_is_stale_when_activity_is_old():
    reporter = HealthReporter(stale_after_s=0.01)
    reporter.set_ws(True)
    reporter.last_activity_at = time.time() - 1

    response = TestClient(build_app(reporter)).get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "stale"


def test_health_is_stale_when_websocket_is_disconnected():
    reporter = HealthReporter()
    reporter.touch()

    response = TestClient(build_app(reporter)).get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "stale"


def test_root_is_plain_text():
    response = TestClient(build_app(HealthReporter())).get("/")

    assert response.status_code == 200
    assert response.text == "OmniDayT ok"
