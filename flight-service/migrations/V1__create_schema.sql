CREATE TABLE airlines (
    code CHAR(2) PRIMARY KEY CHECK (code ~ '^[A-Z0-9]{2}$'),
    name VARCHAR(100) NOT NULL CHECK (btrim(name) <> '')
);

CREATE TABLE flights (
    id BIGSERIAL PRIMARY KEY,
    airline_code CHAR(2) NOT NULL REFERENCES airlines (code),
    number VARCHAR(4) NOT NULL CHECK (number ~ '^[0-9]{1,4}$'),
    origin CHAR(3) NOT NULL CHECK (origin ~ '^[A-Z]{3}$'),
    destination CHAR(3) NOT NULL CHECK (destination ~ '^[A-Z]{3}$'),
    departure_time TIMESTAMPTZ NOT NULL,
    arrival_time TIMESTAMPTZ NOT NULL,
    total_seats INTEGER NOT NULL CHECK (total_seats > 0),
    available_seats INTEGER NOT NULL CHECK (available_seats >= 0),
    price_kopecks BIGINT NOT NULL CHECK (price_kopecks > 0),
    status VARCHAR(16) NOT NULL CHECK (status IN ('SCHEDULED', 'DEPARTED', 'CANCELLED', 'COMPLETED')),
    CHECK (destination <> origin),
    CHECK (arrival_time > departure_time),
    CHECK (available_seats <= total_seats)
);

CREATE UNIQUE INDEX flights_number_departure_date_key
    ON flights (airline_code, number, ((departure_time AT TIME ZONE 'UTC')::date));

CREATE INDEX flights_route_departure_idx ON flights (origin, destination, departure_time);

CREATE TABLE seat_reservations (
    id BIGSERIAL PRIMARY KEY,
    flight_id BIGINT NOT NULL REFERENCES flights (id),
    booking_id UUID NOT NULL UNIQUE,
    seat_count INTEGER NOT NULL CHECK (seat_count > 0),
    status VARCHAR(16) NOT NULL CHECK (status IN ('ACTIVE', 'RELEASED', 'EXPIRED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
