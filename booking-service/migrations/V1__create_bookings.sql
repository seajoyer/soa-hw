CREATE TABLE bookings (
    id UUID PRIMARY KEY,
    user_id BIGINT NOT NULL CHECK (user_id > 0),
    flight_id BIGINT NOT NULL,
    passenger_name VARCHAR(200) NOT NULL CHECK (btrim(passenger_name) <> ''),
    passenger_email VARCHAR(254) NOT NULL CHECK (passenger_email ~ '^[^@]+@[^@]+$'),
    seat_count INTEGER NOT NULL CHECK (seat_count > 0),
    total_price_kopecks BIGINT NOT NULL CHECK (total_price_kopecks > 0),
    status VARCHAR(16) NOT NULL CHECK (status IN ('CONFIRMED', 'CANCELLED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX bookings_user_id_idx ON bookings (user_id);
