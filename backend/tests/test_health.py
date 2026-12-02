import pytest

from app.jobs.worker import main as worker_main


def test_health_reports_ok(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_openapi_is_served_under_api(client):
    response = client.get("/api/openapi.json")
    assert response.status_code == 200
    assert "/api/health" in response.json()["paths"]


def test_errors_use_one_json_shape(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Not Found"}}


def test_worker_rejects_unknown_job_type():
    with pytest.raises(SystemExit):
        worker_main(["--types", "not_a_job"])
