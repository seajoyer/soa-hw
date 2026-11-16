CREATE TABLE IF NOT EXISTS cinema.daily_metrics (
    date Date,
    metric_name String,
    value Float64,
    computed_at DateTime64(3, 'UTC')
) ENGINE = MergeTree
ORDER BY (date, metric_name);

CREATE TABLE IF NOT EXISTS cinema.movie_ratings (
    date Date,
    movie_id String,
    views UInt64,
    rank UInt16,
    computed_at DateTime64(3, 'UTC')
) ENGINE = MergeTree
ORDER BY (date, rank, movie_id);

CREATE TABLE IF NOT EXISTS cinema.retention_cohorts (
    cohort_date Date,
    day_offset UInt8,
    cohort_size UInt64,
    returned_users UInt64,
    retention Float64,
    computed_at DateTime64(3, 'UTC')
) ENGINE = MergeTree
ORDER BY (cohort_date, day_offset);
