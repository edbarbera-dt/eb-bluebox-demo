import logging
import os

import psycopg
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel

# opentelemetry-instrument (see Dockerfile CMD) attaches its OTLP log handler
# to the root logger, but uvicorn's own loggers set propagate=False, so their
# request/error logs never reach root. Attach the same handler directly here
# — additive, existing uvicorn console handlers/format are untouched.
from opentelemetry._logs import get_logger_provider
from opentelemetry.sdk._logs import LoggingHandler

_otel_log_handler = LoggingHandler(logger_provider=get_logger_provider())
for _logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
    logging.getLogger(_logger_name).addHandler(_otel_log_handler)

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://demo:demo@localhost:5432/tickets"
)

app = FastAPI(title="booking")


def connect():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=True)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/events")
def list_events():
    with connect() as conn:
        return conn.execute(
            "SELECT id, name, venue, starts_at FROM events ORDER BY starts_at"
        ).fetchall()


@app.get("/events/{event_id}/seats")
def list_seats(event_id: int):
    with connect() as conn:
        rows = conn.execute(
            "SELECT seat_id, event_id, row_label, seat_num, status "
            "FROM seats WHERE event_id = %s ORDER BY row_label, seat_num",
            (event_id,),
        ).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="event not found")
    return rows


class BookingRequest(BaseModel):
    seat_id: int
    event_id: int
    customer: str = "guest"


@app.post("/bookings", status_code=201)
def create_booking(req: BookingRequest):
    with connect() as conn:
        seat = conn.execute(
            "SELECT seat_id, status FROM seats WHERE seat_id = %s AND event_id = %s",
            (req.seat_id, req.event_id),
        ).fetchone()

        if seat is None:
            raise HTTPException(status_code=404, detail="seat not found")
        if seat["status"] != "available":
            raise HTTPException(status_code=409, detail="seat not available")

        conn.execute(
            "UPDATE seats SET status = 'booked', version = version + 1 WHERE seat_id = %s",
            (req.seat_id,),
        )
        booking = conn.execute(
            "INSERT INTO bookings (seat_id, event_id, customer, status) "
            "VALUES (%s, %s, %s, 'confirmed') "
            "RETURNING id, seat_id, event_id, customer, status, created_at",
            (req.seat_id, req.event_id, req.customer),
        ).fetchone()

    return booking
