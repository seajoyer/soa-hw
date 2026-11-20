import base64
import json
import logging
import time
from datetime import datetime, timezone

from confluent_kafka import Producer

logger = logging.getLogger("consumer-service.dlq")

TOPIC = "warehouse-events-dlq"
MAX_ATTEMPTS = 3
INITIAL_BACKOFF_SECONDS = 0.1
DELIVERY_TIMEOUT_SECONDS = 10


class DeadLetterQueue:
    def __init__(self, bootstrap_servers):
        self.producer = Producer({
            "bootstrap.servers": bootstrap_servers,
            "acks": "all",
            "enable.idempotence": True,
            "message.timeout.ms": DELIVERY_TIMEOUT_SECONDS * 1000,
            "linger.ms": 5,
        })

    def publish(self, message, original_event, error):
        payload = {
            "original_event": original_event if original_event is not None else {"raw_value": base64.b64encode(message.value()).decode()},
            "error_reason": error.reason,
            "error_code": error.code,
            "failed_at": datetime.now(timezone.utc).isoformat(),
            "kafka_metadata": {"topic": message.topic(), "partition": message.partition(), "offset": message.offset()},
        }
        value = json.dumps(payload, default=lambda item: item.isoformat() if isinstance(item, datetime) else str(item)).encode()
        for attempt in range(1, MAX_ATTEMPTS + 1):
            outcome = {}
            try:
                self.producer.produce(
                    TOPIC,
                    key=message.key(),
                    value=value,
                    on_delivery=lambda delivery_error, delivered: outcome.update(
                        error=delivery_error,
                        partition=delivered.partition() if delivered else -1,
                        offset=delivered.offset() if delivered else -1,
                    ),
                )
                self.producer.flush(DELIVERY_TIMEOUT_SECONDS + 1)
            except Exception as delivery_error:
                outcome["error"] = delivery_error
            if outcome.get("error") is None and "offset" in outcome:
                event_id = original_event.get("event_id") if original_event is not None else None
                logger.warning(
                    "event sent to %s: event_id=%s error_code=%s source partition=%d offset=%d dlq partition=%d offset=%d reason=%s",
                    TOPIC, event_id, error.code, message.partition(), message.offset(), outcome["partition"], outcome["offset"], error.reason,
                )
                return
            time.sleep(INITIAL_BACKOFF_SECONDS * 2 ** (attempt - 1))
        raise RuntimeError(f"event partition={message.partition()} offset={message.offset()} was not published to {TOPIC}")
