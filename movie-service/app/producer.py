import json
import logging
import os
import time
from pathlib import Path

from confluent_kafka import SerializingProducer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import StringSerializer

TOPIC = os.environ.get("KAFKA_TOPIC", "movie-events")
MAX_ATTEMPTS = 3
INITIAL_BACKOFF_SECONDS = 0.1
DELIVERY_TIMEOUT_SECONDS = 5

logger = logging.getLogger("movie-service.producer")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)


class PublishError(Exception):
    pass


def build_producer():
    registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})
    schema = json.dumps(json.loads(Path(os.environ["SCHEMA_PATH"]).read_text()))
    serializer = AvroSerializer(registry, schema, conf={"auto.register.schemas": False})
    return SerializingProducer({
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        "acks": "all",
        "enable.idempotence": True,
        "message.timeout.ms": DELIVERY_TIMEOUT_SECONDS * 1000,
        "retry.backoff.ms": 100,
        "retry.backoff.max.ms": 1000,
        "linger.ms": 5,
        "key.serializer": StringSerializer("utf_8"),
        "value.serializer": serializer,
    })


producer = build_producer()


def publish(event):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        outcome = {}
        try:
            producer.produce(
                TOPIC,
                key=event["user_id"],
                value=event,
                on_delivery=lambda error, message: outcome.update(
                    error=error,
                    partition=message.partition() if message else -1,
                    offset=message.offset() if message else -1,
                ),
            )
            producer.flush(DELIVERY_TIMEOUT_SECONDS + 1)
        except Exception as error:
            outcome["error"] = error
        if outcome.get("error") is None and "partition" in outcome:
            logger.info(
                "published event_id=%s event_type=%s timestamp=%s partition=%d offset=%d",
                event["event_id"], event["event_type"], event["timestamp"], outcome["partition"], outcome["offset"],
            )
            return
        if attempt == MAX_ATTEMPTS:
            raise PublishError(f"event {event['event_id']} was not published after {MAX_ATTEMPTS} attempts: {outcome.get('error')}")
        delay = INITIAL_BACKOFF_SECONDS * 2 ** (attempt - 1)
        logger.warning("publish attempt %d/%d for event %s failed: %s, retry in %.1fs", attempt, MAX_ATTEMPTS, event["event_id"], outcome.get("error"), delay)
        time.sleep(delay)
