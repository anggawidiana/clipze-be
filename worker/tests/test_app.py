from __future__ import annotations

JOB_ID = "abcdef123456"


def headers() -> dict[str, str]:
    return {"X-Internal-Token": "test-token"}


def payload() -> dict[str, object]:
    return {
        "jobId": JOB_ID,
        "inputType": "upload",
        "sourcePath": f"jobs/{JOB_ID}/source.mp4",
        "sourceUrl": None,
        "options": {
            "durationSeconds": 30,
            "language": "id",
            "aspectRatio": "9:16",
        },
    }


def test_health_is_public(client) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_internal_endpoints_require_the_token(client) -> None:
    assert client.post("/internal/jobs", json=payload()).status_code == 401

    wrong = client.post(
        "/internal/jobs",
        json=payload(),
        headers={"X-Internal-Token": "wrong"},
    )
    assert wrong.status_code == 401


def test_dispatch_returns_202_and_submits_the_job(client, stub_runner) -> None:
    response = client.post("/internal/jobs", json=payload(), headers=headers())

    assert response.status_code == 202
    assert response.json() == {"accepted": True}
    assert len(stub_runner.submitted) == 1
    assert stub_runner.submitted[0].jobId == JOB_ID


def test_duplicate_dispatch_returns_409(client, stub_runner) -> None:
    stub_runner.duplicate = True

    response = client.post("/internal/jobs", json=payload(), headers=headers())

    assert response.status_code == 409
    assert response.json()["accepted"] is False


def test_invalid_payload_returns_422(client) -> None:
    invalid = payload()
    invalid["jobId"] = "not-a-job"

    response = client.post("/internal/jobs", json=invalid, headers=headers())

    assert response.status_code == 422


def test_cancel_returns_202(client, stub_runner) -> None:
    response = client.post(f"/internal/jobs/{JOB_ID}/cancel", headers=headers())

    assert response.status_code == 202
    assert stub_runner.cancelled == [JOB_ID]


def test_cancel_unknown_job_returns_404(client, stub_runner) -> None:
    stub_runner.cancel_result = False

    response = client.post(f"/internal/jobs/{JOB_ID}/cancel", headers=headers())

    assert response.status_code == 404


def test_cancel_invalid_job_id_returns_404_without_calling_runner(
    client, stub_runner
) -> None:
    response = client.post("/internal/jobs/not-a-job/cancel", headers=headers())

    assert response.status_code == 404
    assert stub_runner.cancelled == []
