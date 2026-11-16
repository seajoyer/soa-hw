# Онлайн-кинотеатр: событийный стриминг и аналитический пайплайн

Kafka 4.0 (KRaft, controller + 2 брокера), Schema Registry 8.0 (Avro), ClickHouse 25.5, PostgreSQL 17 + Flyway 11, MinIO, Grafana 12.2, Python 3.12 + FastAPI.

## Запуск

    docker compose up -d --build

После подъёма:

- схема `movie-events-value` зарегистрирована в Schema Registry (http://localhost:8081), топик `movie-events` — 3 партиции, replication factor 2, `min.insync.replicas=1`;
- `movie-service` (http://localhost:8000) принимает события через `POST /events`, генератор пишет реалистичные сессии за 14 дней и продолжает в реальном времени;
- ClickHouse (http://localhost:8123, cinema/cinema) читает топик через Kafka Engine и перекладывает события в MergeTree через Materialized View;
- `aggregation-service` (http://localhost:8001) раз в `AGGREGATION_INTERVAL_SECONDS` (60) считает метрики за последние 9 дней, материализует их в ClickHouse, upsert'ит в PostgreSQL и экспортирует в MinIO (`s3://movie-analytics/daily/YYYY-MM-DD/aggregates.json`);
- Grafana (http://localhost:3000, cinema/cinema) с дашбордом Online Cinema Analytics, включая Retention Cohort Heatmap.

Интеграционный тест продюсер → ClickHouse одной командой:

    docker compose run --rm --build integration-tests

## Структура

| Путь | Назначение |
| --- | --- |
| `schemas/movie-events-value.avsc` | Avro-схема события |
| `kafka-init/` | одноразовый контейнер: регистрация схемы, создание топика |
| `movie-service/` | продюсер: `POST /events` и режим генератора (`app/generator.py`) |
| `clickhouse/init/` | Kafka Engine, MergeTree, Materialized View, таблицы агрегатов |
| `aggregation-service/` | агрегация, экспорт в PostgreSQL и S3, ручной пересчёт |
| `postgres/migrations/` | Flyway-миграция таблиц агрегатов |
| `grafana/` | образ с плагином ClickHouse, provisioning datasource и дашборда |
| `tests/` | интеграционный тест |

## Дизайн

### Схема и партиционирование

Схема `MovieEvent` описана в Avro и зарегистрирована в Schema Registry с версией; ClickHouse читает её из реестра (`kafka_format = 'AvroConfluent'`). Ключ партиционирования — `user_id`: все события пользователя попадают в одну партицию, поэтому порядок внутри сессии сохраняется (VIEW_STARTED → VIEW_PAUSED → VIEW_RESUMED → VIEW_FINISHED), а метрики по фильмам — агрегаты по многим пользователям и порядка не требуют, так что популярных фильмов горячих партиций не возникает.

### Продюсер

`POST /events` валидирует JSON (pydantic-модель повторяет схему), сериализует через `AvroSerializer` со схемой из Schema Registry (`auto.register.schemas=false`), шлёт с `acks=all`, идемпотентным продюсером и ключом `user_id`. Ошибки доставки повторяются до 3 раз с экспоненциальной задержкой (0.1 с × 2^n), после чего возвращается 503; ошибка валидации — 422. Факт публикации логируется: `event_id`, `event_type`, `timestamp`, партиция и offset.

### ClickHouse

`movie_events_queue` (ENGINE = Kafka) → Materialized View `movie_events_mv` → `movie_events` (MergeTree, партиция по дню `toDate(timestamp)`, `ORDER BY (user_id, timestamp)`).

### Агрегация

Метрики за сутки: DAU (`uniqExact(user_id)`), среднее время просмотра (`avgIf(progress_seconds, VIEW_FINISHED)`), топ фильмов (`uniqExact(session_id)` по VIEW_STARTED, ранг через `row_number() OVER (...)`), конверсия (`uniqExactIf(session_id, VIEW_FINISHED) / uniqExactIf(session_id, VIEW_STARTED)`), Retention D1/D7 (когорты по дате первого VIEW_STARTED, `dateDiff('day', ...)` до дней активности). Результаты лежат в ClickHouse (`daily_metrics`, `movie_ratings`, `retention_cohorts`) и в PostgreSQL (`daily_metrics`, `movie_ratings`, upsert по первичному ключу). Ручной пересчёт: `POST /aggregations/recalculate {"date": "YYYY-MM-DD"}`.

### Экспорт в S3

После каждого цикла агрегации и при ручном `POST /exports {"date": "YYYY-MM-DD"}` агрегаты за дату читаются из PostgreSQL и кладутся в MinIO как JSON (все метрики, дата, `computed_at`, топ фильмов). Повторный экспорт перезаписывает объект, ошибки логируются и повторяются на следующем цикле.

### Отказоустойчивость

Три ноды KRaft (controller + 2 брокера), `replication.factor=2`, `min.insync.replicas=1`: при потере одного брокера запись продолжается через второй. У всех сервисов в `docker-compose.yml` есть health checks.
