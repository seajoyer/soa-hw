import logging
from uuid import UUID

from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

logger = logging.getLogger("consumer-service.health")

CASSANDRA_CHECK_TIMEOUT_SECONDS = 3
HEALTH_CHECK_EVENT_ID = UUID(int=0)


def check_cassandra(warehouse):
    try:
        warehouse.read("select_processed", (HEALTH_CHECK_EVENT_ID,), timeout=CASSANDRA_CHECK_TIMEOUT_SECONDS)
        return True
    except Exception as error:
        logger.warning("cassandra health check failed: %s", error)
        return False


def create_app(is_kafka_connected, warehouse):
    app = FastAPI(title="consumer-service")

    @app.get("/health")
    def health():
        status = {"kafka": is_kafka_connected(), "cassandra": check_cassandra(warehouse)}
        return JSONResponse(status_code=200 if all(status.values()) else 503, content=status)

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
