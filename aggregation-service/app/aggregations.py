import logging
import math
import os
import threading
from datetime import date, datetime, timedelta, timezone

import clickhouse_connect

from app.db import postgres_connection
from app.retry import retry

RETENTION_DAYS = 7
TOP_LIMIT = 10

lock = threading.Lock()
logger = logging.getLogger("aggregation-service.aggregations")

clickhouse = clickhouse_connect.get_client(
    host=os.environ["CLICKHOUSE_HOST"],
    port=8123,
    username=os.environ["CLICKHOUSE_USER"],
    password=os.environ["CLICKHOUSE_PASSWORD"],
    database="cinema",
)

DAILY_QUERY = """
SELECT uniqExact(user_id) AS dau,
       uniqExactIf(session_id, event_type = 'VIEW_STARTED') AS started_sessions,
       uniqExactIf(session_id, event_type = 'VIEW_FINISHED') AS finished_sessions,
       avgIf(progress_seconds, event_type = 'VIEW_FINISHED') AS avg_watch_seconds
FROM movie_events
WHERE toDate(timestamp) = {d:Date}
"""

TOP_MOVIES_QUERY = """
SELECT movie_id, views, row_number() OVER (ORDER BY views DESC, movie_id) AS rank
FROM (
    SELECT movie_id, uniqExact(session_id) AS views
    FROM movie_events
    WHERE toDate(timestamp) = {d:Date} AND event_type = 'VIEW_STARTED'
    GROUP BY movie_id
)
ORDER BY rank
LIMIT {limit:UInt8}
"""

RETENTION_QUERY = """
WITH cohorts AS (
    SELECT user_id
    FROM (
        SELECT user_id, toDate(min(timestamp)) AS cohort_date
        FROM movie_events
        WHERE event_type = 'VIEW_STARTED'
        GROUP BY user_id
    )
    WHERE cohort_date = {d:Date}
),
activity AS (
    SELECT DISTINCT user_id, dateDiff('day', {d:Date}, toDate(timestamp)) AS day_offset
    FROM movie_events
    WHERE toDate(timestamp) BETWEEN {d:Date} AND {end:Date} AND user_id IN (SELECT user_id FROM cohorts)
)
SELECT day_offset, uniqExact(user_id) AS returned_users
FROM activity
WHERE day_offset BETWEEN 0 AND {days:UInt8}
GROUP BY day_offset
ORDER BY day_offset
"""

PROCESSED_QUERY = """
SELECT count() FROM movie_events WHERE toDate(timestamp) BETWEEN {from:Date} AND {to:Date}
"""


def count_processed(first, last):
    return clickhouse.query(PROCESSED_QUERY, parameters={"from": first, "to": last}).result_rows[0][0]


def replace_rows(table, date_column, day, column_names, rows):
    clickhouse.command(
        f"ALTER TABLE {table} DELETE WHERE {date_column} = %(day)s SETTINGS mutations_sync = 2",
        parameters={"day": day},
    )
    if rows:
        clickhouse.insert(table, rows, column_names=column_names)


def write_postgres(day, metrics, ratings, computed_at):
    with postgres_connection() as connection, connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO daily_metrics (date, metric_name, value, computed_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (date, metric_name) DO UPDATE SET value = EXCLUDED.value, computed_at = EXCLUDED.computed_at
            """,
            [(day, name, value, computed_at) for name, value in metrics.items()],
        )
        cursor.execute("DELETE FROM movie_ratings WHERE date = %s", (day,))
        cursor.executemany(
            """
            INSERT INTO movie_ratings (date, movie_id, views, rank, computed_at)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (date, movie_id) DO UPDATE SET views = EXCLUDED.views, rank = EXCLUDED.rank, computed_at = EXCLUDED.computed_at
            """,
            [(day, movie_id, int(views), int(rank), computed_at) for movie_id, views, rank in ratings],
        )


def recalculate_date(day: date):
    computed_at = datetime.now(timezone.utc)
    today = datetime.now(timezone.utc).date()
    dau, started, finished, avg_watch = clickhouse.query(DAILY_QUERY, parameters={"d": day}).result_rows[0]
    metrics = {
        "dau": float(dau),
        "avg_watch_seconds": 0.0 if math.isnan(avg_watch) else float(avg_watch),
        "view_conversion": float(finished) / float(started) if started else 0.0,
    }
    ratings = clickhouse.query(TOP_MOVIES_QUERY, parameters={"d": day, "limit": TOP_LIMIT}).result_rows
    end = min(day + timedelta(days=RETENTION_DAYS), today)
    grid = dict(clickhouse.query(RETENTION_QUERY, parameters={"d": day, "end": end, "days": RETENTION_DAYS}).result_rows)
    cohort_size = grid.get(0, 0)
    for offset in (1, 7):
        if offset in grid and cohort_size:
            metrics[f"retention_d{offset}"] = grid[offset] / cohort_size
    replace_rows(
        "daily_metrics",
        "date",
        day,
        ["date", "metric_name", "value", "computed_at"],
        [(day, name, value, computed_at) for name, value in metrics.items()],
    )
    replace_rows(
        "movie_ratings",
        "date",
        day,
        ["date", "movie_id", "views", "rank", "computed_at"],
        [(day, movie_id, views, rank, computed_at) for movie_id, views, rank in ratings],
    )
    replace_rows(
        "retention_cohorts",
        "cohort_date",
        day,
        ["cohort_date", "day_offset", "cohort_size", "returned_users", "retention", "computed_at"],
        [(day, offset, cohort_size, returned, returned / cohort_size if cohort_size else 0.0, computed_at) for offset, returned in sorted(grid.items())],
    )
    retry(lambda: write_postgres(day, metrics, ratings, computed_at), f"postgres export for {day}")
    logger.info("recalculated %s: %s, %d top movies, cohort_size=%d", day, metrics, len(ratings), cohort_size)
    return {
        "date": day,
        "metrics": metrics,
        "top_movies": [{"rank": rank, "movie_id": movie_id, "views": views} for movie_id, views, rank in ratings],
        "retention": {str(offset): grid[offset] / cohort_size if cohort_size else 0.0 for offset in sorted(grid)},
    }
