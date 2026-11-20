# Smart Warehouse: event-driven управление состоянием на Kafka и Cassandra

Kafka 4.0 (KRaft), Schema Registry 8.0 (Avro), Cassandra 5.0 (кластер из 3 нод), Prometheus 3.6, Grafana 12.2, Python 3.12 + FastAPI, `confluent-kafka` 2.16, `cassandra-driver` 3.30.

## Запуск

    docker compose up -d --build

После подъёма:

- в Schema Registry (http://localhost:8081) зарегистрированы версии 1 и 2 схемы `warehouse-events-value`, созданы топики `warehouse-events` (3 партиции) и `warehouse-events-dlq` (1 партиция);
- кластер Cassandra из нод `cassandra-1`, `cassandra-2`, `cassandra-3` (datacenter `dc1`, rack1–rack3), keyspace `warehouse` с `NetworkTopologyStrategy` и `replication_factor = 3`; CQL-миграции из `cassandra/migrations/` применяет одноразовый сервис `cassandra-migrations`;
- `wms-service` (http://localhost:8000) принимает события через `POST /events` и публикует их в Kafka в Avro;
- `consumer-service` (http://localhost:8001) читает топик, применяет события к Cassandra, отдаёт `/metrics` и `/health`;
- Prometheus (http://localhost:9090) собирает метрики consumer-а и оценивает правило `ConsumerLagHigh`, Grafana (http://localhost:3000, warehouse/warehouse) — дашборд Smart Warehouse.

## Структура

| Путь | Назначение |
| --- | --- |
| `schemas/` | Avro-схемы события: V1 и V2 с полем `supplier_id` |
| `kafka-init/` | одноразовый контейнер: compatibility BACKWARD, регистрация схем, создание топиков |
| `cassandra/migrations/` | CQL-миграции: keyspace, тип и таблицы; V2 добавляет колонку `supplier_id` |
| `wms-service/` | продюсер: `POST /events` |
| `consumer-service/` | consumer: десериализация, идемпотентная обработка, DLQ, метрики; `app/migrate.py` применяет миграции |
| `prometheus/` | scrape-конфигурация и правило алерта |
| `grafana/` | provisioning datasource и дашборда |

## Дизайн

### Consumer: at-least-once

Consumer group `warehouse-state-consumer`, `enable.auto.commit=false`. Offset коммитится синхронно только после того, как событие применено к Cassandra или отправлено в DLQ. Если Cassandra недоступна, offset не коммитится: consumer делает `seek` обратно к сообщению и повторяет попытку каждые 2 секунды, поэтому после рестарта обработка продолжается с последнего закоммиченного offset. Ключ сообщения — `product_id` (для событий заказа — `order_id`): события одного товара попадают в одну партицию и обрабатываются по порядку. Обработка каждого события логируется: `event_id`, `event_type`, `partition`, `offset`, версия схемы, статус.

### Модель данных

Таблицы спроектированы под запросы, без JOIN; остатки денормализованы в три таблицы, которые одно событие обновляет одним batch.

| Таблица | Ключи | Запрос |
| --- | --- | --- |
| `inventory_by_product_zone` | partition `product_id`, clustering `zone_id` | остаток товара в зоне; остатки товара по всем зонам |
| `inventory_by_product` | partition `product_id` | суммарные остатки товара |
| `inventory_by_zone` | partition `zone_id`, clustering `product_id` | все товары в зоне |
| `processed_events` | partition `event_id` | было ли событие обработано; аудит |
| `orders` | partition `order_id` | заказ с позициями |

`product_id` — ключ партиции в первых двух таблицах: каждый запрос читает одну партицию, а `zone_id` как clustering key упорядочивает зоны товара и позволяет обратиться к строке по полному ключу. В `inventory_by_zone` роли обратные: партиция выбирается по `zone_id`, `product_id` — clustering key. Партиции небольшие (зон у товара — десятки, товаров в зоне — тысячи), горячих партиций нет. `processed_events` с ключом `event_id` распределена равномерно и даёт точечную проверку дублей. `orders` хранит позиции списком UDT, чтобы `ORDER_COMPLETED` читал заказ одним запросом.

### Обработка событий

Cassandra не поддерживает `col = col + n` для обычных `int`, поэтому consumer читает текущие остатки товара одним запросом по партиции `product_id`, вычисляет новые значения и записывает абсолютные значения.

| Событие | Изменение состояния |
| --- | --- |
| `PRODUCT_RECEIVED` | `available += quantity` в зоне, запоминается `supplier_id` |
| `PRODUCT_SHIPPED` | `available -= quantity` в зоне |
| `PRODUCT_MOVED` | `available -= quantity` в зоне A, `+= quantity` в зоне B |
| `PRODUCT_RESERVED` | `available -= quantity`, `reserved += quantity` |
| `PRODUCT_RELEASED` | `reserved -= quantity`, `available += quantity` |
| `INVENTORY_COUNTED` | `available = quantity` в зоне |
| `ORDER_CREATED` | заказ со статусом `CREATED`; для каждой позиции — резервирование, как `PRODUCT_RESERVED` |
| `ORDER_COMPLETED` | заказ переводится в `COMPLETED`; для каждой позиции `reserved -= quantity`, `available` не меняется |

Суммарные остатки в `inventory_by_product` равны сумме остатков по зонам. Если в позиции заказа зона не задана, товар резервируется из первой зоны, где остатка достаточно. Событие, которое нельзя применить (неположительное количество, нехватка остатка или резерва, заказ не найден или уже завершён), уходит в DLQ и состояние не меняет.

### Идемпотентность

Перед обработкой consumer проверяет `processed_events` по `event_id`; повторное событие пропускается со статусом `SKIPPED_DUPLICATE`. Запись в `processed_events` идёт в том же batch, что и изменение остатков, поэтому состояния «помечено, но не применено» не бывает: если consumer упадёт после batch, но до коммита offset, при повторном чтении событие распознаётся как дубль.

### Консистентность таблиц

Все изменения одного события — один logged batch (`BatchType.LOGGED`): строка в `processed_events`, строки в `inventory_by_product_zone`, `inventory_by_zone`, `inventory_by_product`, при работе с заказом — `orders`. Batch применяется целиком или никак, частичного обновления не бывает. Гонок read-modify-write нет: consumer обрабатывает все партиции в одном потоке, последовательно.

### События вне порядка

Подход «timestamp с проверкой»: в `inventory_by_product.last_event_at` и `orders.last_event_at` хранится время последнего применённого события товара и заказа соответственно. Событие с `timestamp <= last_event_at` игнорируется со статусом `SKIPPED_STALE`, состояние не меняется.

### Dead Letter Queue

События, которые не удалось обработать, consumer публикует в `warehouse-events-dlq` и коммитит offset, поэтому цикл обработки не блокируется. Сообщение содержит исходное событие целиком (при ошибке десериализации — исходные байты в base64), `error_reason`, `error_code`, `failed_at` и `kafka_metadata` с топиком, партицией и offset. Коды: `VALIDATION_ERROR` (например, `Invalid quantity: -5 (must be positive)`), `DESERIALIZATION_ERROR`, `PROCESSING_ERROR`. Недоступность Cassandra — не ошибка события: такие попытки повторяются, offset не коммитится.

### Кластер Cassandra и consistency levels

Ноды объединены в один кластер с `NetworkTopologyStrategy {'dc1': 3}`. Запись идёт с `QUORUM`. Чтение — тоже `QUORUM`: consumer делает read-before-write (проверка дублей, сравнение `last_event_at`, чтение остатков и позиций заказа), и устаревшее чтение с одной отставшей реплики при `ONE` ломало бы идемпотентность и защиту от старых событий. Пара QUORUM/QUORUM даёт сильную согласованность (R + W > RF) ценой задержки чтения, некритичной для асинхронного consumer-а; `ONE` быстрее, но согласованность зависит от того, какая реплика ответила. При остановке одной ноды кворум (2 из 3) остаётся доступным, `ALL` — нет.

### Мониторинг

`/metrics` в Prometheus-формате: `consumer_lag{partition}` — разница между latest и committed offset, обновляется каждые 5 секунд; `events_processed_total{event_type}`; `event_processing_duration_seconds` (histogram); `cassandra_write_errors_total` — неудачные попытки обращения к Cassandra при применении события.

`/health` возвращает `200`, если consumer подключён к Kafka и чтение из keyspace `warehouse` с `QUORUM` прошло, иначе `503`.

Дашборд Smart Warehouse: consumer lag по партициям, throughput (`rate(events_processed_total[1m])`), ошибки Cassandra и состояние алерта. Правило `ConsumerLagHigh` (`max(consumer_lag) > 10` в течение 30 секунд) срабатывает, когда consumer жив, но отстаёт, например при недоступном кворуме Cassandra.

### Schema Evolution

Стратегия совместимости — `BACKWARD`: новая схема читает данные, записанные по старой. Reader-схема consumer — V2, поэтому события V1 и V2 читаются из одного топика, а V1 получает `supplier_id = null`.

Добавление новой версии события:

1. Дописать поле с default в конец схемы — `schemas/warehouse-events-value-v2.avsc` добавляет `supplier_id` (`["null", "string"]`, `default: null`).
2. Зарегистрировать версию: `kafka-init` отправляет схемы по порядку, Schema Registry проверяет совместимость (для subject задано `BACKWARD`) и отклоняет несовместимую схему с ошибкой 409.
3. Продюсер выбирает writer-схему: `wms-service` сериализует с V1, если `supplier_id` не задан, иначе с V2.
4. Consumer различает версии по schema id в префиксе сообщения, читает reader-схемой V2 и применяет `apply_version`: для V1 поле получает значение по умолчанию, для V2 — значение из события.
5. Добавить колонку в Cassandra миграцией — `V2__supplier_id.cql`.

Следующая версия добавляется так же: новый файл схемы, его номер в `kafka-init/init_kafka.py` (`SCHEMA_FILES`), `wms-service/app/producer.py` (`build_serializers`) и `consumer-service/app/events.py` (`SUPPORTED_VERSIONS`, `apply_version`), плюс миграция колонки.
