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

SUBJECT = "warehouse-events-value"
SCHEMA_FILES = ["warehouse-events-value-v1.avsc", "warehouse-events-value-v2.avsc"]
TOPICS = {"warehouse-events": 3, "warehouse-events-dlq": 1}
REPLICATION_FACTOR = 1
COMPATIBILITY = "BACKWARD"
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


def registry_request(registry_url, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"{registry_url}{path}",
        data=data,
        headers={"Content-Type": "application/vnd.schemaregistry.v1+json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"{method} {path}: {error.code} {error.read().decode()}") from error


def register_schemas(registry_url, schema_dir):
    registry_request(registry_url, "PUT", f"/config/{SUBJECT}", {"compatibility": COMPATIBILITY})
    for name in SCHEMA_FILES:
        schema = json.dumps(json.loads((Path(schema_dir) / name).read_text()))
        try:
            result = registry_request(registry_url, "POST", f"/subjects/{SUBJECT}/versions", {"schema": schema})
            logger.info("schema %s from %s registered: version=%s id=%s", SUBJECT, name, result["version"], result["id"])
        except RuntimeError as error:
            if "409" in str(error) and "already registered" in str(error):
                logger.info("schema %s from %s already registered", SUBJECT, name)
            else:
                raise
    versions = registry_request(registry_url, "GET", f"/subjects/{SUBJECT}/versions")
    logger.info("subject %s: versions=%s compatibility=%s", SUBJECT, versions, COMPATIBILITY)


def create_topics(bootstrap_servers):
    client = AdminClient({"bootstrap.servers": bootstrap_servers})
    topics = [
        NewTopic(name, num_partitions=partitions, replication_factor=REPLICATION_FACTOR)
        for name, partitions in TOPICS.items()
    ]
    for _, future in client.create_topics(topics).items():
        try:
            future.result()
        except KafkaException as error:
            if error.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise


def describe_topics(bootstrap_servers):
    client = AdminClient({"bootstrap.servers": bootstrap_servers})
    for _ in range(1, 11):
        metadata = client.list_topics(timeout=10)
        described = {name: metadata.topics[name].partitions for name in TOPICS}
        if all(partitions and all(p.leader != -1 for p in partitions.values()) for partitions in described.values()):
            for name, partitions in described.items():
                ordered = sorted(partitions.values(), key=lambda p: p.id)
                logger.info("topic %s: partitions=%d replication=%d", name, len(ordered), len(ordered[0].replicas))
            return
        time.sleep(RETRY_INTERVAL_SECONDS)
    raise RuntimeError("topics have no leaders")


def main():
    registry_url = os.environ["SCHEMA_REGISTRY_URL"]
    bootstrap_servers = os.environ["KAFKA_BOOTSTRAP_SERVERS"]
    schema_dir = os.environ["SCHEMA_DIR"]
    retry(lambda: register_schemas(registry_url, schema_dir), "schema registration")
    retry(lambda: create_topics(bootstrap_servers), "topic creation")
    retry(lambda: describe_topics(bootstrap_servers), "topic description")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        logger.exception("init failed: %s", error)
        sys.exit(1)
