INSERT INTO airlines (code, name) VALUES
    ('SU', 'Aeroflot'),
    ('S7', 'S7 Airlines'),
    ('DP', 'Pobeda');

INSERT INTO flights (airline_code, number, origin, destination, departure_time, arrival_time, total_seats, available_seats, price_kopecks, status) VALUES
    ('SU', '1234', 'SVO', 'LED', '2026-12-01 07:00+00', '2026-12-01 08:30+00', 150, 150, 650000, 'SCHEDULED'),
    ('SU', '1236', 'SVO', 'LED', '2026-12-01 15:00+00', '2026-12-01 16:30+00', 150, 150, 720000, 'SCHEDULED'),
    ('S7', '2010', 'SVO', 'LED', '2026-12-02 09:00+00', '2026-12-02 10:25+00', 180, 180, 540000, 'SCHEDULED'),
    ('DP', '6500', 'VKO', 'LED', '2026-12-01 10:00+00', '2026-12-01 11:25+00', 2, 2, 320000, 'SCHEDULED'),
    ('SU', '1500', 'SVO', 'LED', '2026-12-01 20:00+00', '2026-12-01 21:30+00', 150, 150, 690000, 'CANCELLED'),
    ('S7', '1021', 'DME', 'AER', '2026-12-03 06:30+00', '2026-12-03 09:00+00', 160, 160, 890000, 'SCHEDULED');
