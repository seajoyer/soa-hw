import logging

from prometheus_client import Counter, Gauge, Histogram

logger = logging.getLogger("consumer-service.metrics")

events_processed_total = Counter("events_processed_total", "Number of events processed by the consumer", ["event_type"])
event_processing_duration_seconds = Histogram("event_processing_duration_seconds", "Time spent processing a single event")
cassandra_write_errors_total = Counter("cassandra_write_errors_total", "Number of failed Cassandra write attempts")
consumer_lag = Gauge("consumer_lag", "Difference between the latest offset and the committed offset", ["partition"])

KAFKA_PROBE_INTERVAL_SECONDS = 5
KAFKA_TIMEOUT_SECONDS = 2


def collect_lag(consumer):
    try:
        for partition in consumer.assignment():
            low, high = consumer.get_watermark_offsets(partition, timeout=KAFKA_TIMEOUT_SECONDS)
            committed = consumer.committed([partition], timeout=KAFKA_TIMEOUT_SECONDS)[0]
            offset = committed.offset if committed is not None and committed.offset >= 0 else low
            consumer_lag.labels(partition=str(partition.partition)).set(max(high - offset, 0))
    except Exception as error:
        logger.warning("lag collection failed: %s", error)
