CREATE TABLE IF NOT EXISTS cinema.movie_events_queue (
    event_id UUID,
    user_id String,
    movie_id String,
    event_type Enum8('VIEW_STARTED' = 0, 'VIEW_FINISHED' = 1, 'VIEW_PAUSED' = 2, 'VIEW_RESUMED' = 3, 'LIKED' = 4, 'SEARCHED' = 5),
    timestamp DateTime64(3, 'UTC'),
    device_type Enum8('MOBILE' = 0, 'DESKTOP' = 1, 'TV' = 2, 'TABLET' = 3),
    session_id String,
    progress_seconds Int32
) ENGINE = Kafka
SETTINGS kafka_broker_list = 'kafka-1:9092,kafka-2:9092',
         kafka_topic_list = 'movie-events',
         kafka_group_name = 'clickhouse-movie-events',
         kafka_format = 'AvroConfluent',
         format_avro_schema_registry_url = 'http://schema-registry:8081',
         kafka_num_consumers = 1,
         kafka_flush_interval_ms = 1000,
         kafka_skip_broken_messages = 0;

CREATE TABLE IF NOT EXISTS cinema.movie_events (
    event_id UUID,
    user_id String,
    movie_id String,
    event_type Enum8('VIEW_STARTED' = 0, 'VIEW_FINISHED' = 1, 'VIEW_PAUSED' = 2, 'VIEW_RESUMED' = 3, 'LIKED' = 4, 'SEARCHED' = 5),
    timestamp DateTime64(3, 'UTC'),
    device_type Enum8('MOBILE' = 0, 'DESKTOP' = 1, 'TV' = 2, 'TABLET' = 3),
    session_id String,
    progress_seconds Int32
) ENGINE = MergeTree
PARTITION BY toDate(timestamp)
ORDER BY (user_id, timestamp);

CREATE MATERIALIZED VIEW IF NOT EXISTS cinema.movie_events_mv TO cinema.movie_events AS
SELECT event_id, user_id, movie_id, event_type, timestamp, device_type, session_id, progress_seconds
FROM cinema.movie_events_queue;
