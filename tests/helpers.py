TODAY = "2026-12-30"


def sets(*pairs):
    return [{"weight": weight, "reps": reps} for weight, reps in pairs]


def add_exercise(client, name="Latzug"):
    response = client.post("/api/exercises", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def log(client, exercise, date=TODAY, workout_sets=None, **extra):
    body = {
        "date": date,
        "sets": sets((40, 15)) if workout_sets is None else workout_sets,
        **extra,
    }
    return client.post(f"/api/exercises/{exercise['id']}/workouts", json=body)


def history(client, exercise):
    response = client.get(f"/api/exercises/{exercise['id']}/workouts")
    assert response.status_code == 200, response.text
    return response.json()


def names(client):
    return [exercise["name"] for exercise in client.get("/api/exercises").json()]


def assert_error(response, status=None):
    """An error answers with a German message, not with a framework message."""
    if status is None:
        assert 400 <= response.status_code < 500, response.text
    else:
        assert response.status_code == status, response.text
    body = response.json()
    assert "detail" not in body
    assert isinstance(body["message"], str) and body["message"]
    return body["message"]
