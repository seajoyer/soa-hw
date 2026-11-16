import logging
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from app.producer import publish

USERS = 40
HISTORY_DAYS = 14
MOVIES = [f"movie-{i:03d}" for i in range(1, 31)]
DEVICES = ["MOBILE", "DESKTOP", "TV", "TABLET"]
SESSION_INTERVAL_SECONDS = 2
RETURN_PROBABILITY_DECAY = 0.85
MIN_RETURN_PROBABILITY = 0.15

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("movie-service.generator")


def make_event(user_id, device, session_id, timestamp, event_type, movie_id="", progress_seconds=0):
    return {
        "event_id": uuid4(),
        "user_id": user_id,
        "movie_id": movie_id,
        "event_type": event_type,
        "timestamp": timestamp,
        "device_type": device,
        "session_id": session_id,
        "progress_seconds": progress_seconds,
    }


def session(user_id, device, start):
    session_id = str(uuid4())
    timestamp = start
    events = []
    if random.random() < 0.3:
        events.append(make_event(user_id, device, session_id, timestamp, "SEARCHED"))
        timestamp += timedelta(seconds=random.randint(5, 60))
    movie = random.choice(MOVIES)
    duration = random.randint(40 * 60, 130 * 60)
    events.append(make_event(user_id, device, session_id, timestamp, "VIEW_STARTED", movie))
    timestamp += timedelta(seconds=random.randint(60, 600))
    progress = random.randint(60, 600)
    if random.random() < 0.5:
        events.append(make_event(user_id, device, session_id, timestamp, "VIEW_PAUSED", movie, progress))
        timestamp += timedelta(seconds=random.randint(10, 900))
        events.append(make_event(user_id, device, session_id, timestamp, "VIEW_RESUMED", movie, progress))
        timestamp += timedelta(seconds=random.randint(60, 600))
    if random.random() < 0.7:
        events.append(make_event(user_id, device, session_id, timestamp, "VIEW_FINISHED", movie, duration))
        timestamp += timedelta(seconds=random.randint(1, 30))
        if random.random() < 0.2:
            events.append(make_event(user_id, device, session_id, timestamp, "LIKED", movie))
    return events


def generate_history(now):
    users = [f"user-{i:03d}" for i in range(USERS)]
    count = 0
    for user_id in users:
        device = random.choice(DEVICES)
        signup = now - timedelta(days=random.randint(1, HISTORY_DAYS), hours=random.randint(0, 18))
        day = signup.replace(hour=0, minute=0, second=0, microsecond=0)
        while day.date() < now.date():
            first_day = day == signup.replace(hour=0, minute=0, second=0, microsecond=0)
            age = (day - signup.replace(hour=0, minute=0, second=0, microsecond=0)).days
            if first_day or random.random() < max(MIN_RETURN_PROBABILITY, RETURN_PROBABILITY_DECAY ** age):
                for _ in range(random.randint(1, 3)):
                    start = day + timedelta(hours=random.randint(8, 23), minutes=random.randint(0, 59), seconds=random.randint(0, 59))
                    if start < now:
                        for event in session(user_id, device, start):
                            publish(event)
                            count += 1
            day += timedelta(days=1)
    return users, count


def heartbeat():
    Path("/tmp/heartbeat").touch()


def main():
    users, count = generate_history(datetime.now(timezone.utc))
    logger.info("history generated: %d events for %d users", count, len(users))
    heartbeat()
    while True:
        for event in session(random.choice(users), random.choice(DEVICES), datetime.now(timezone.utc)):
            publish(event)
        heartbeat()
        time.sleep(SESSION_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
