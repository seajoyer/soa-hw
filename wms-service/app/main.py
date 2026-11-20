import logging
from datetime import datetime, timezone
from uuid import uuid4

from confluent_kafka.serialization import SerializationError
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.producer import PublishError, publish
from app.schemas import EventIn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("wms-service")

app = FastAPI(title="wms-service")


class EventCreated(BaseModel):
    event_id: str
    schema_version: int


@app.post("/events", status_code=201, response_model=EventCreated)
def create_event(event: EventIn):
    version = 2 if event.supplier_id is not None else 1
    record = {
        "event_id": event.event_id or uuid4(),
        "event_type": event.event_type.value,
        "timestamp": event.timestamp or datetime.now(timezone.utc),
        "product_id": event.product_id,
        "quantity": event.quantity,
        "zone_id": event.zone_id,
        "from_zone_id": event.from_zone_id,
        "to_zone_id": event.to_zone_id,
        "order_id": event.order_id,
        "items": [item.model_dump() for item in event.items] if event.items is not None else None,
    }
    if version == 2:
        record["supplier_id"] = event.supplier_id
    try:
        publish(record, version, event.order_id or event.product_id)
    except SerializationError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PublishError as error:
        logger.error("%s", error)
        raise HTTPException(status_code=503, detail="event was not published")
    return EventCreated(event_id=str(record["event_id"]), schema_version=version)


@app.get("/health")
def health():
    return {"status": "ok"}
