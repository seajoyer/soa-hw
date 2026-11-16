import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.aggregations import RETENTION_DAYS, count_processed, lock, recalculate_date
from app.export import BUCKET, export_date

RECALCULATE_DAYS = RETENTION_DAYS + 2
INTERVAL_SECONDS = int(os.environ.get("AGGREGATION_INTERVAL_SECONDS", "60"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("aggregation-service")


def run_cycle():
    today = datetime.now(timezone.utc).date()
    days = [today - timedelta(days=i) for i in range(RECALCULATE_DAYS, 0, -1)]
    started = time.monotonic()
    logger.info("aggregation cycle started: dates %s..%s", days[0], days[-1])
    processed = count_processed(days[0], days[-1])
    for day in days:
        recalculate_date(day)
        export_date(day)
    logger.info("aggregation cycle finished: processed %d events, recalculated %d dates in %.2fs", processed, len(days), time.monotonic() - started)


def scheduler():
    while True:
        with lock:
            try:
                run_cycle()
            except Exception as error:
                logger.exception("aggregation cycle failed: %s", error)
        time.sleep(INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app):
    threading.Thread(target=scheduler, daemon=True).start()
    yield


app = FastAPI(title="aggregation-service", lifespan=lifespan)


class DateRequest(BaseModel):
    date: date


class RecalculationResult(BaseModel):
    date: date
    metrics: dict[str, float]
    top_movies: list[dict]
    retention: dict[str, float]
    s3_path: str


class ExportResult(BaseModel):
    date: date
    path: str


@app.post("/aggregations/recalculate", response_model=RecalculationResult)
def recalculate(request: DateRequest):
    with lock:
        try:
            result = recalculate_date(request.date)
            path = export_date(request.date)
        except Exception as error:
            logger.exception("recalculation for %s failed: %s", request.date, error)
            raise HTTPException(status_code=500, detail="recalculation failed")
    return {**result, "s3_path": f"s3://{BUCKET}/{path}"}


@app.post("/exports", response_model=ExportResult)
def export(request: DateRequest):
    with lock:
        try:
            path = export_date(request.date)
        except Exception as error:
            logger.exception("export for %s failed: %s", request.date, error)
            raise HTTPException(status_code=500, detail="export failed")
    return {"date": request.date, "path": f"s3://{BUCKET}/{path}"}


@app.get("/health")
def health():
    return {"status": "ok"}
