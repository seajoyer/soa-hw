import os
import time
import uuid
from datetime import datetime, timezone

import clickhouse_connect
import pytest
import requests

MOVIE_SERVICE_URL = os.environ["MOVIE_SERVICE_URL"]
TEST_USER = "integration-test-user"
EVENT_TYPES = ["VIEW_STARTED", "VIEW_FINISHED", "VIEW_PAUSED", "VIEW_RESUMED", "LIKED", "SEARCHED"]
DEVICES = ["MOBILE", "DESKTOP", "TV", "TABLET"]
EVENT_TIMESTAMP = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
POLL_TIMEOUT_SECONDS = 60
CLEANUP_QUERY = "ALTER TABLE movie_events DELETE WHERE user_id = %(user)s SETTINGS mutations_sync = 2"
SELECT_QUERY = """
SELECT event_id, user_id, movie_id, event_type, timestamp, device_type, session_id, progress_seconds
FROM movie_events WHERE user_id = %(user)s
"""

clickhouse = clickhouse_connect.get_client(host="clickhouse", port=8123, username="cinema", password="cinema", database="cinema")


def publish(event):
    return requests.post(f"{MOVIE_SERVICE_URL}/events", json=event, timeout=15)


def build_event(event_type, device, **overrides):
    event = {
        "event_id": str(uuid.uuid4()),
        "user_id": TEST_USER,
        "movie_id": "movie-test",
        "event_type": event_type,
        "timestamp": EVENT_TIMESTAMP.isoformat(),
        "device_type": device,
        "session_id": "test-session",
        "progress_seconds": 42,
    }
    event.update(overrides)
    return event


def fetch_rows():
    result = clickhouse.query(SELECT_QUERY, parameters={"user": TEST_USER})
    return {str(row[0]): row for row in result.result_rows}


@pytest.fixture(scope="module", autouse=True)
def isolated_user():
    clickhouse.command(CLEANUP_QUERY, parameters={"user": TEST_USER})
    yield
    clickhouse.command(CLEANUP_QUERY, parameters={"user": TEST_USER})


def test_events_reach_clickhouse_with_all_fields():
    events = [build_event(event_type, device) for event_type in EVENT_TYPES for device in DEVICES]
    for event in events:
        response = publish(event)
        assert response.status_code == 201, response.text
        assert response.json() == {"event_id": event["event_id"]}

    deadline = time.time() + POLL_TIMEOUT_SECONDS
    rows = fetch_rows()
    while len(rows) < len(events) and time.time() < deadline:
        time.sleep(1)
        rows = fetch_rows()

    assert len(rows) == len(events)
    for event in events:
        row = rows[event["event_id"]]
        assert row[1:3] == (TEST_USER, "movie-test")
        assert row[3] == event["event_type"]
        assert row[4] == EVENT_TIMESTAMP.replace(tzinfo=None)
        assert row[5] == event["device_type"]
        assert row[6:] == ("test-session", 42)


def test_validation_error_is_rejected():
    response = publish(build_event("BOGUS_TYPE", "MOBILE"))
    assert response.status_code == 422
    response = publish(build_event("VIEW_STARTED", "CONSOLE"))
    assert response.status_code == 422
    response = publish(build_event("VIEW_STARTED", "MOBILE", progress_seconds=-1))
    assert response.status_code == 422
    assert fetch_rows()


def test_server_generates_event_id_when_missing():
    event = build_event("VIEW_STARTED", "TV")
    del event["event_id"]
    response = publish(event)
    assert response.status_code == 201
    assert uuid.UUID(response.json()["event_id"])
