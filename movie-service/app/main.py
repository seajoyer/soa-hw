import logging
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.producer import PublishError, publish
from app.schemas import EventIn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("movie-service")

app = FastAPI(title="movie-service")


class EventCreated(BaseModel):
    event_id: str


@app.post("/events", status_code=201, response_model=EventCreated)
def create_event(event: EventIn):
    record = {
        "event_id": event.event_id or uuid4(),
        "user_id": event.user_id,
        "movie_id": event.movie_id,
        "event_type": event.event_type.value,
        "timestamp": event.timestamp or datetime.now(timezone.utc),
        "device_type": event.device_type.value,
        "session_id": event.session_id,
        "progress_seconds": event.progress_seconds,
    }
    try:
        publish(record)
    except PublishError as error:
        logger.error("%s", error)
        raise HTTPException(status_code=503, detail="event was not published")
    return EventCreated(event_id=str(record["event_id"]))


@app.get("/health")
def health():
    return {"status": "ok"}
