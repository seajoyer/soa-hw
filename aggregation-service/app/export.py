import io
import json
import logging
import os
from datetime import date

from minio import Minio

from app.db import postgres_connection
from app.retry import retry

BUCKET = os.environ.get("S3_BUCKET", "movie-analytics")

logger = logging.getLogger("aggregation-service.export")

client = Minio(
    os.environ["S3_ENDPOINT"],
    access_key=os.environ["S3_ACCESS_KEY"],
    secret_key=os.environ["S3_SECRET_KEY"],
    secure=False,
)


def ensure_bucket():
    def action():
        if not client.bucket_exists(BUCKET):
            client.make_bucket(BUCKET)
    retry(action, f"bucket {BUCKET} check")


def export_date(day: date):
    ensure_bucket()
    with postgres_connection() as connection:
        metrics = connection.execute(
            "SELECT metric_name, value, computed_at FROM daily_metrics WHERE date = %s ORDER BY metric_name",
            (day,),
        ).fetchall()
        ratings = connection.execute(
            "SELECT movie_id, views, rank FROM movie_ratings WHERE date = %s ORDER BY rank",
            (day,),
        ).fetchall()
    computed_at = max((row[2] for row in metrics), default=None)
    payload = {
        "date": day.isoformat(),
        "computed_at": computed_at.isoformat() if computed_at else None,
        "metrics": {row[0]: row[1] for row in metrics},
        "top_movies": [{"rank": row[2], "movie_id": row[0], "views": row[1]} for row in ratings],
    }
    data = json.dumps(payload, indent=2).encode()
    path = f"daily/{day.isoformat()}/aggregates.json"
    retry(lambda: client.put_object(BUCKET, path, io.BytesIO(data), len(data), content_type="application/json"), f"s3 export {path}")
    logger.info("exported s3://%s/%s: %d metrics, %d top movies", BUCKET, path, len(payload["metrics"]), len(payload["top_movies"]))
    return path
