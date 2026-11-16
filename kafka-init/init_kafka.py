import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from confluent_kafka.admin import AdminClient, NewTopic
from confluent_kafka.error import KafkaError, KafkaException

TOPIC = "movie-events"
SUBJECT = f"{TOPIC}-value"
PARTITIONS = 3
REPLICATION_FACTOR = 2
MIN_INSYNC_REPLICAS = 1
RETRY_INTERVAL_SECONDS = 2
RETRY_LIMIT = 60

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("kafka-init")


def retry(action, description):
    for attempt in range(1, RETRY_LIMIT + 1):
        try:
            return action()
        except Exception as error:
            if attempt == RETRY_LIMIT:
                raise
            logger.warning("%s attempt %d/%d failed: %s", description, attempt, RETRY_LIMIT, error)
            time.sleep(RETRY_INTERVAL_SECONDS)


def register_schema(registry_url, schema_path):
    schema = json.dumps(json.loads(schema_path.read_text()))
    body = json.dumps({"schema": schema}).encode()
    request = urllib.request.Request(
        f"{registry_url}/subjects/{SUBJECT}/versions",
        data=body,
        headers={"Content-Type": "application/vnd.schemaregistry.v1+json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 409 and "already registered" in error.read().decode():
            with urllib.request.urlopen(f"{registry_url}/subjects/{SUBJECT}/versions", timeout=10) as response:
                versions = json.load(response)
            return {"version": versions[-1], "id": None}
        raise


def create_topic(bootstrap_servers):
    client = AdminClient({"bootstrap.servers": bootstrap_servers})
    topic = NewTopic(
        TOPIC,
        num_partitions=PARTITIONS,
        replication_factor=REPLICATION_FACTOR,
        config={"min.insync.replicas": str(MIN_INSYNC_REPLICAS)},
    )
    for _, future in client.create_topics([topic]).items():
        try:
            future.result()
        except KafkaException as error:
            if error.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise


def describe_topic(bootstrap_servers):
    client = AdminClient({"bootstrap.servers": bootstrap_servers})
    for _ in range(1, 11):
        metadata = client.list_topics(topic=TOPIC, timeout=10)
        partitions = metadata.topics[TOPIC].partitions
        if partitions and all(p.leader != -1 for p in partitions.values()):
            return sorted(partitions.values(), key=lambda p: p.id)
        time.sleep(RETRY_INTERVAL_SECONDS)
    raise RuntimeError(f"topic {TOPIC} has no leaders")


def main():
    registry_url = os.environ["SCHEMA_REGISTRY_URL"]
    bootstrap_servers = os.environ["KAFKA_BOOTSTRAP_SERVERS"]
    schema_path = Path(os.environ["SCHEMA_PATH"])
    result = retry(lambda: register_schema(registry_url, schema_path), "schema registration")
    logger.info("schema %s registered: version=%s id=%s", SUBJECT, result["version"], result["id"])
    retry(lambda: create_topic(bootstrap_servers), "topic creation")
    partitions = describe_topic(bootstrap_servers)
    logger.info(
        "topic %s: partitions=%d replication=%d leaders=%s",
        TOPIC, len(partitions), len(partitions[0].replicas), [p.leader for p in partitions],
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        logger.exception("init failed: %s", error)
        sys.exit(1)
