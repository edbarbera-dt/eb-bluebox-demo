-- Ticket-booking demo schema + seed data.
-- Runs automatically on first Postgres startup (docker-entrypoint-initdb.d).

CREATE TABLE events (
    id        SERIAL PRIMARY KEY,
    name      TEXT NOT NULL,
    venue     TEXT NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE seats (
    seat_id   SERIAL PRIMARY KEY,
    event_id  INT NOT NULL REFERENCES events(id),
    row_label TEXT NOT NULL,
    seat_num  INT NOT NULL,
    status    TEXT NOT NULL DEFAULT 'available',
    version   INT NOT NULL DEFAULT 0
);

CREATE INDEX idx_seats_event ON seats(event_id);

CREATE TABLE bookings (
    id         SERIAL PRIMARY KEY,
    seat_id    INT NOT NULL REFERENCES seats(seat_id),
    event_id   INT NOT NULL REFERENCES events(id),
    customer   TEXT NOT NULL,
    status     TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_bookings_seat ON bookings(seat_id);

INSERT INTO events (name, venue, starts_at) VALUES
    ('Aurora Live 2026',       'Riverside Arena',      '2026-09-12 20:00:00+00'),
    ('The Midnight Orchestra', 'Grand Concert Hall',   '2026-10-03 19:30:00+00'),
    ('Neon Fields Festival',   'Harbor Park Grounds',  '2026-11-21 18:00:00+00');

-- 50 seats per event: rows A-E, seats 1-10.
INSERT INTO seats (event_id, row_label, seat_num)
SELECT e.id, r.row_label, s.seat_num
FROM events e
CROSS JOIN (VALUES ('A'), ('B'), ('C'), ('D'), ('E')) AS r(row_label)
CROSS JOIN generate_series(1, 10) AS s(seat_num);
