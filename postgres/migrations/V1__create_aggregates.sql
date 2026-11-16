CREATE TABLE daily_metrics (
    date DATE NOT NULL,
    metric_name VARCHAR(64) NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    computed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (date, metric_name)
);

CREATE TABLE movie_ratings (
    date DATE NOT NULL,
    movie_id VARCHAR(128) NOT NULL,
    views BIGINT NOT NULL,
    rank INTEGER NOT NULL,
    computed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (date, movie_id)
);
