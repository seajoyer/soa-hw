import logging
import os
import signal
import threading
import time

import uvicorn
from confluent_kafka import Consumer, KafkaException, TopicPartition

from app import metrics
from app.cassandra import KEYSPACE, CassandraUnavailable, connect
from app.dlq import DeadLetterQueue
from app.events import EventDecoder, EventError, apply_version
from app.handler import handle
from app.health import create_app
from app.store import Warehouse

TOPIC = "warehouse-events"
GROUP_ID = "warehouse-state-consumer"
HTTP_PORT = 8000
RETRY_BACKOFF_SECONDS = 2

logger = logging.getLogger("consumer-service.main")


def build_consumer(bootstrap_servers):
    consumer = Consumer({
        "bootstrap.servers": bootstrap_servers,
        "group.id": GROUP_ID,
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([TOPIC])
    return consumer


def probe_kafka(consumer, connected):
    try:
        consumer.list_topics(timeout=metrics.KAFKA_TIMEOUT_SECONDS)
        connected.set()
    except KafkaException as error:
        logger.warning("kafka is not available: %s", error)
        connected.clear()


def start_http(is_kafka_connected, warehouse):
    config = uvicorn.Config(create_app(is_kafka_connected, warehouse), host="0.0.0.0", port=HTTP_PORT, log_level="warning")
    threading.Thread(target=uvicorn.Server(config).run, daemon=True).start()


def process(warehouse, decoder, dlq, message):
    started = time.perf_counter()
    event = None
    try:
        version, event = decoder.decode(message)
        event = apply_version(event, version)
        status = handle(warehouse, event, version, message)
        logger.info(
            "processed event_id=%s event_type=%s partition=%d offset=%d schema_version=%d status=%s",
            event["event_id"], event["event_type"], message.partition(), message.offset(), version, status,
        )
        metrics.events_processed_total.labels(event["event_type"]).inc()
    except CassandraUnavailable:
        raise
    except EventError as error:
        dlq.publish(message, event, error)
    except Exception as error:
        logger.exception("unexpected error partition=%d offset=%d", message.partition(), message.offset())
        dlq.publish(message, event, EventError("PROCESSING_ERROR", f"{type(error).__name__}: {error}"))
    metrics.event_processing_duration_seconds.observe(time.perf_counter() - started)


def run():
    session = connect(os.environ["CASSANDRA_CONTACT_POINTS"], KEYSPACE)
    warehouse = Warehouse(session)
    consumer = build_consumer(os.environ["KAFKA_BOOTSTRAP_SERVERS"])
    decoder = EventDecoder(os.environ["SCHEMA_REGISTRY_URL"], os.environ["SCHEMA_DIR"])
    dlq = DeadLetterQueue(os.environ["KAFKA_BOOTSTRAP_SERVERS"])
    kafka_connected = threading.Event()
    start_http(kafka_connected.is_set, warehouse)

    stopping = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stopping.set())

    kafka_checked_at = 0
    while not stopping.is_set():
        if time.monotonic() - kafka_checked_at >= metrics.KAFKA_PROBE_INTERVAL_SECONDS:
            probe_kafka(consumer, kafka_connected)
            metrics.collect_lag(consumer)
            kafka_checked_at = time.monotonic()
        message = consumer.poll(1.0)
        if message is None:
            continue
        if message.error():
            logger.error("kafka error: %s", message.error())
            continue
        try:
            process(warehouse, decoder, dlq, message)
        except CassandraUnavailable as error:
            logger.warning("cassandra is unavailable, will retry partition=%d offset=%d: %s", message.partition(), message.offset(), error)
            consumer.seek(TopicPartition(message.topic(), message.partition(), message.offset()))
            time.sleep(RETRY_BACKOFF_SECONDS)
            continue
        except Exception:
            logger.exception("failed to handle partition=%d offset=%d, will retry later", message.partition(), message.offset())
            consumer.seek(TopicPartition(message.topic(), message.partition(), message.offset()))
            time.sleep(RETRY_BACKOFF_SECONDS)
            continue
        consumer.commit(message=message, asynchronous=False)
    consumer.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    run()
