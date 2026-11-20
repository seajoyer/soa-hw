import logging
import os
import time
from pathlib import Path

from confluent_kafka import Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext, StringSerializer

TOPIC = "warehouse-events"
SCHEMA_FILE = "warehouse-events-value-v{version}.avsc"
MAX_ATTEMPTS = 3
INITIAL_BACKOFF_SECONDS = 0.1
DELIVERY_TIMEOUT_SECONDS = 5

logger = logging.getLogger("wms-service.producer")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)


class PublishError(Exception):
    pass


def build_serializers():
    registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})
    schema_dir = Path(os.environ["SCHEMA_DIR"])
    return {
        version: AvroSerializer(registry, (schema_dir / SCHEMA_FILE.format(version=version)).read_text(), conf={"auto.register.schemas": False})
        for version in (1, 2)
    }


serializers = build_serializers()
key_serializer = StringSerializer("utf_8")
producer = Producer({
    "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
    "acks": "all",
    "enable.idempotence": True,
    "message.timeout.ms": DELIVERY_TIMEOUT_SECONDS * 1000,
    "retry.backoff.ms": 100,
    "retry.backoff.max.ms": 1000,
    "linger.ms": 5,
})


def publish(event, version, key):
    payload = serializers[version](event, SerializationContext(TOPIC, MessageField.VALUE))
    key_bytes = key_serializer(key, SerializationContext(TOPIC, MessageField.KEY)) if key is not None else None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        outcome = {}
        try:
            producer.produce(
                TOPIC,
                key=key_bytes,
                value=payload,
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
                "published event_id=%s event_type=%s schema_version=%d key=%s timestamp=%s partition=%d offset=%d",
                event["event_id"], event["event_type"], version, key, event["timestamp"], outcome["partition"], outcome["offset"],
            )
            return
        if attempt == MAX_ATTEMPTS:
            raise PublishError(f"event {event['event_id']} was not published after {MAX_ATTEMPTS} attempts: {outcome.get('error')}")
        delay = INITIAL_BACKOFF_SECONDS * 2 ** (attempt - 1)
        logger.warning("publish attempt %d/%d for event %s failed: %s, retry in %.1fs", attempt, MAX_ATTEMPTS, event["event_id"], outcome.get("error"), delay)
        time.sleep(delay)
