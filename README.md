# Flight Booking: gRPC + Redis

Домашнее задание №3.

## Запуск

```bash
docker compose up --build
```

Booking Service (REST) доступен на `http://localhost:8000`, Swagger UI — `http://localhost:8000/docs`. Flight Service (gRPC) — `localhost:50051`.

Миграции Flyway применяются автоматически при старте, в БД Flight Service миграция `V2__seed_flights.sql` добавляет тестовые рейсы.

Просмотр таблиц:

```bash
docker compose exec flight-db psql -U flights -c "SELECT * FROM flights"
docker compose exec flight-db psql -U flights -c "SELECT * FROM seat_reservations"
docker compose exec booking-db psql -U bookings -c "SELECT * FROM bookings"
```

## Структура

| Путь | Содержимое |
|---|---|
| `proto/flight/v1/flight.proto` | gRPC-контракт Flight Service |
| `flight-service/migrations/` | миграции Flyway БД Flight Service |
| `flight-service/app/` | gRPC-сервер Flight Service |
| `booking-service/migrations/` | миграции Flyway БД Booking Service |
| `booking-service/app/` | REST API Booking Service и gRPC-клиент Flight Service |
| `er.png` | ER-диаграмма |

## Кодогенерация

Код генерируется из `.proto` через `protoc` при сборке Docker-образа. Локально:

```bash
pip install grpcio-tools==1.85.1
mkdir -p generated
python -m grpc_tools.protoc -I proto --python_out=generated --grpc_python_out=generated proto/flight/v1/flight.proto
```

Генерируются `generated/flight/v1/flight_pb2.py` (сообщения и enum'ы) и `generated/flight/v1/flight_pb2_grpc.py` (`FlightServiceStub` и `FlightServiceServicer`).

## Контракт Flight Service

Даты передаются как `google.protobuf.Timestamp`, статусы — enum'ами `FlightStatus` и `ReservationStatus`, цена — целым числом копеек (`price_kopecks`). `booking_id` — UUID бронирования из Booking Service.

| Метод | Бизнес-операция |
|---|---|
| `SearchFlights` | поиск рейсов в статусе `SCHEDULED` по `origin`, `destination` и опционально по дате вылета `departure_date` |
| `GetFlight` | получение рейса по `flight_id` |
| `ReserveSeats` | атомарная проверка доступности и резервирование `seat_count` мест на рейсе `flight_id` под бронирование `booking_id` |
| `ReleaseReservation` | возврат мест активной резервации бронирования `booking_id`, перевод резервации в `RELEASED` |
| `UpdateFlight` | изменение статуса и/или цены рейса `flight_id` (внутренний метод, в REST не выставлен) |

### Коды ошибок

| Метод | Код | Когда |
|---|---|---|
| все | `UNAUTHENTICATED` | в metadata нет `x-api-key` или ключ неверный |
| `SearchFlights` | `INVALID_ARGUMENT` | `origin` или `destination` — не трёхбуквенный IATA-код |
| `GetFlight` | `INVALID_ARGUMENT` | `flight_id` не положительный |
| `GetFlight` | `NOT_FOUND` | рейса с `flight_id` нет |
| `ReserveSeats` | `INVALID_ARGUMENT` | `flight_id` или `seat_count` не положительный, `booking_id` — не UUID |
| `ReserveSeats` | `NOT_FOUND` | рейса с `flight_id` нет |
| `ReserveSeats` | `ALREADY_EXISTS` | резервация для `booking_id` уже есть, но с другим рейсом или числом мест либо уже не `ACTIVE` |
| `ReserveSeats` | `FAILED_PRECONDITION` | рейс не в статусе `SCHEDULED` |
| `ReserveSeats` | `RESOURCE_EXHAUSTED` | `available_seats` меньше `seat_count` |
| `ReleaseReservation` | `INVALID_ARGUMENT` | `booking_id` — не UUID |
| `ReleaseReservation` | `NOT_FOUND` | активной резервации для `booking_id` нет |
| `UpdateFlight` | `INVALID_ARGUMENT` | `flight_id` не положительный, не задан ни `status`, ни `price_kopecks`, `status` — `UNSPECIFIED`, `price_kopecks` не положительный |
| `UpdateFlight` | `NOT_FOUND` | рейса с `flight_id` нет |

## REST API Booking Service

| Эндпоинт | Действие |
|---|---|
| `GET /flights?origin=SVO&destination=LED&date=2026-12-01` | `SearchFlights`, `date` опционален |
| `GET /flights/{id}` | `GetFlight` |
| `POST /bookings` | `GetFlight` → `ReserveSeats` → `total_price_kopecks = seat_count * price_kopecks` → бронирование `CONFIRMED` |
| `GET /bookings/{id}` | бронирование по ID |
| `POST /bookings/{id}/cancel` | проверка статуса `CONFIRMED` → `ReleaseReservation` → статус `CANCELLED` |
| `GET /bookings?user_id=X` | бронирования пользователя |

Тело `POST /bookings`:

```json
{"user_id": 1, "flight_id": 1, "passenger_name": "Ivan Petrov", "passenger_email": "ivan@example.com", "seat_count": 2}
```

Ошибки gRPC транслируются в HTTP: `INVALID_ARGUMENT` → 400, `NOT_FOUND` → 404, `ALREADY_EXISTS`, `FAILED_PRECONDITION`, `RESOURCE_EXHAUSTED` → 409, `UNAVAILABLE` → 503, `DEADLINE_EXCEEDED` → 504, остальные → 502. Невалидный запрос — 422, отмена неподтверждённого бронирования — 409.

## Аутентификация межсервисных вызовов

Используется API Key: Booking Service передаёт ключ в gRPC metadata `x-api-key` (клиентский interceptor `booking-service/app/auth.py`), Flight Service проверяет его для всех методов (серверный interceptor `flight-service/app/auth.py`) и при отсутствии или несовпадении ключа отвечает `UNAUTHENTICATED`. Ключ задаётся переменной окружения `FLIGHT_SERVICE_API_KEY` обоих контейнеров в `docker-compose.yml`.

## Транзакционная целостность

Flight Service:
- `ReserveSeats` в одной транзакции блокирует рейс (`SELECT ... FOR UPDATE OF flights`), проверяет статус и `available_seats`, уменьшает `available_seats` и создаёт `SeatReservation`; параллельные резервирования одного рейса выполняются по очереди, поэтому последнее место не продаётся дважды;
- `ReleaseReservation` в одной транзакции переводит резервацию `ACTIVE` → `RELEASED` (`UPDATE ... WHERE status = 'ACTIVE' RETURNING`, строка блокируется) и возвращает места рейсу.

Booking Service:
- если `GetFlight` или `ReserveSeats` завершились ошибкой, бронирование не создаётся;
- если места зарезервированы, но запись бронирования в БД не удалась, резервация снимается компенсирующим `ReleaseReservation`;
- при отмене строка бронирования блокируется до конца транзакции; `NOT_FOUND` от `ReleaseReservation` (резервация уже снята) не мешает перевести бронирование в `CANCELLED`.

## Retry при вызовах Flight Service

Клиентский interceptor `booking-service/app/retry.py` повторяет вызовы Flight Service, завершившиеся `UNAVAILABLE` или `DEADLINE_EXCEEDED`: максимум 3 попытки, паузы между ними 100 и 200 мс. Остальные коды (`INVALID_ARGUMENT`, `NOT_FOUND`, `RESOURCE_EXHAUSTED` и т.д.) возвращаются сразу. Каждая попытка ограничена дедлайном 5 с. Повторы видны в логах:

```bash
docker compose logs -f booking-service | grep retry
```

`ReserveSeats` идемпотентен по `booking_id`: Booking Service генерирует `booking_id` до вызова, и повторный вызов с тем же `booking_id`, рейсом и числом мест возвращает уже созданную активную резервацию, не списывая места повторно. Существующая резервация ищется после блокировки рейса (`SELECT ... FOR UPDATE`), поэтому параллельные повторы тоже получают одну резервацию.

## Circuit Breaker

Клиентский interceptor `booking-service/app/circuit_breaker.py` стоит перед retry, поэтому одна операция вместе с её повторами считается одним исходом. Ошибками считаются `UNAVAILABLE`, `DEADLINE_EXCEEDED`, `INTERNAL` и `UNKNOWN`; бизнес-ошибки (`NOT_FOUND`, `RESOURCE_EXHAUSTED` и т.д.) — нет.

- `CLOSED` — вызовы идут к Flight Service; если за `CIRCUIT_BREAKER_WINDOW_SECONDS` накопилось `CIRCUIT_BREAKER_FAILURE_THRESHOLD` ошибок — переход в `OPEN`;
- `OPEN` — вызовы сразу завершаются без обращения к Flight Service, клиент получает `503` с `{"detail": "Flight Service is unavailable: circuit breaker is open"}`; через `CIRCUIT_BREAKER_OPEN_TIMEOUT_SECONDS` — переход в `HALF_OPEN`;
- `HALF_OPEN` — пропускается один пробный вызов, остальные отклоняются как в `OPEN`; успех — `CLOSED`, ошибка — снова `OPEN`.

Параметры задаются в `docker-compose.yml` (по умолчанию 5 ошибок за 30 с, таймаут 15 с). Переходы видны в логах:

```bash
docker compose logs -f booking-service | grep circuit_breaker
```

## Кеширование в Redis

Flight Service кеширует ответы по стратегии Cache-Aside (`flight-service/app/cache.py`): сначала проверяется Redis, при промахе данные читаются из PostgreSQL и записываются в Redis с TTL 5 минут.

| Данные | Ключ |
|---|---|
| `GetFlight` | `flight:{id}` |
| `SearchFlights` | `search:{origin}:{destination}:{date}`, без даты — `search:{origin}:{destination}:any` |

После коммита `UpdateFlight`, `ReserveSeats` и `ReleaseReservation` удаляются ключи изменённого рейса: `flight:{id}`, `search:{origin}:{destination}:{дата вылета}` и `search:{origin}:{destination}:any`. Если Redis недоступен, запросы обслуживаются из PostgreSQL. Персистентность Redis выключена, поэтому после его перезапуска кеш пуст.

Логи hit/miss/invalidate:

```bash
docker compose logs -f flight-service | grep cache
```

### Redis Sentinel

Redis запущен в конфигурации Sentinel: `redis-master`, `redis-replica` (реплика мастера) и `redis-sentinel`, который следит за мастером `flights-cache` и при его недоступности дольше 5 с переводит реплику в мастеры. Flight Service подключается через `redis.sentinel.Sentinel` (`master_for("flights-cache")`), узнаёт адрес текущего мастера у sentinel и после failover сам переключается на новый мастер. Адреса sentinel и имя мастера задаются переменными `REDIS_SENTINELS` и `REDIS_MASTER_NAME`.

Проверка failover:

```bash
docker compose exec redis-sentinel redis-cli -p 26379 sentinel get-master-addr-by-name flights-cache
docker compose stop redis-master
docker compose logs -f redis-sentinel
docker compose exec redis-sentinel redis-cli -p 26379 sentinel get-master-addr-by-name flights-cache
docker compose start redis-master
```

После `+switch-master` мастером становится `redis-replica`, вернувшийся `redis-master` подключается к нему репликой.

## ER-диаграмма

`airlines`, `flights` и `seat_reservations` хранятся в БД Flight Service, `bookings` — в БД Booking Service. Пунктирные связи между БД логические: внешних ключей между сервисами нет.

```mermaid
erDiagram
    airlines ||--o{ flights : operates
    flights ||--o{ seat_reservations : has
    flights ||..o{ bookings : "flight_id"
    bookings ||..|| seat_reservations : "booking_id"

    airlines {
        char(2) code PK "^[A-Z0-9]{2}$"
        varchar(100) name "NOT NULL, не пустое"
    }

    flights {
        bigint id PK
        char(2) airline_code FK "NOT NULL"
        varchar(4) number "NOT NULL, ^[0-9]{1,4}$"
        char(3) origin "NOT NULL, ^[A-Z]{3}$"
        char(3) destination "NOT NULL, ^[A-Z]{3}$, <> origin"
        timestamptz departure_time "NOT NULL"
        timestamptz arrival_time "NOT NULL, > departure_time"
        int total_seats "NOT NULL, > 0"
        int available_seats "NOT NULL, >= 0, <= total_seats"
        bigint price_kopecks "NOT NULL, > 0"
        varchar(16) status "NOT NULL, SCHEDULED | DEPARTED | CANCELLED | COMPLETED"
    }

    seat_reservations {
        bigint id PK
        bigint flight_id FK "NOT NULL"
        uuid booking_id UK "NOT NULL"
        int seat_count "NOT NULL, > 0"
        varchar(16) status "NOT NULL, ACTIVE | RELEASED | EXPIRED"
        timestamptz created_at "NOT NULL"
    }

    bookings {
        uuid id PK
        bigint user_id "NOT NULL, > 0"
        bigint flight_id "NOT NULL"
        varchar(200) passenger_name "NOT NULL, не пустое"
        varchar(254) passenger_email "NOT NULL, ^[^@]+@[^@]+$"
        int seat_count "NOT NULL, > 0"
        bigint total_price_kopecks "NOT NULL, > 0"
        varchar(16) status "NOT NULL, CONFIRMED | CANCELLED"
        timestamptz created_at "NOT NULL"
    }
```

Уникальность рейса — уникальный индекс `flights (airline_code, number, ((departure_time AT TIME ZONE 'UTC')::date))`: один номер рейса (`SU1234` = `airline_code` + `number`) в одну дату вылета.

3NF:
- название авиакомпании зависит от её кода, а не от рейса, поэтому вынесено в `airlines`; номер рейса хранится без кода авиакомпании, чтобы код не дублировался;
- дата вылета не хранится отдельно, а вычисляется из `departure_time`;
- `total_price_kopecks` — снимок цены на момент бронирования: от атрибутов `bookings` он функционально не зависит, так как цена рейса может меняться;
- остальные неключевые атрибуты каждой таблицы зависят только от её первичного ключа.
