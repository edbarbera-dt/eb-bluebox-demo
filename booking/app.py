import logging
import os
from contextlib import asynccontextmanager

import psycopg
from devcycle_python_sdk import DevCycleLocalClient, DevCycleLocalOptions
from devcycle_python_sdk.models.user import DevCycleUser
from fastapi import FastAPI, HTTPException, Request
from opentelemetry import trace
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

DEVCYCLE_SERVER_SDK_KEY = os.environ.get("DEVCYCLE_SERVER_SDK_KEY", "")
FAST_BOOKING_VARIABLE_KEY = "fast-booking-path"

logger = logging.getLogger("booking")
devcycle_client: DevCycleLocalClient | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global devcycle_client
    if DEVCYCLE_SERVER_SDK_KEY:
        devcycle_client = DevCycleLocalClient(
            DEVCYCLE_SERVER_SDK_KEY,
            DevCycleLocalOptions(),
        )
        logger.info("DevCycle local bucketing enabled")
    else:
        logger.warning(
            "DEVCYCLE_SERVER_SDK_KEY is not set; using intentionally unsafe fast booking path"
        )

    yield

    if devcycle_client is not None:
        devcycle_client.close()


app = FastAPI(title="booking", lifespan=lifespan)


def connect(*, autocommit=True):
    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        autocommit=autocommit,
    )


@app.get("/healthz")
def healthz():
    return {
        "status": "ok",
        "devcycle_configured": devcycle_client is not None,
        "devcycle_initialized": (
            devcycle_client.is_initialized() if devcycle_client is not None else False
        ),
    }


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


def evaluate_fast_booking(req: BookingRequest, cohort: str) -> bool:
    span = trace.get_current_span()
    span.set_attribute("devcycle.variable.key", FAST_BOOKING_VARIABLE_KEY)
    span.set_attribute("devcycle.user.cohort", cohort)

    if devcycle_client is None:
        span.set_attribute("devcycle.variable.value", True)
        span.set_attribute("devcycle.variable.is_defaulted", True)
        span.set_attribute("devcycle.eval.reason", "SDK_NOT_CONFIGURED")
        return True

    user = DevCycleUser(
        user_id=req.customer or "guest",
        customData={
            "cohort": cohort,
            "event_id": req.event_id,
        },
    )
    variable = devcycle_client.variable(
        user,
        FAST_BOOKING_VARIABLE_KEY,
        False,
    )

    span.set_attribute("devcycle.variable.value", bool(variable.value))
    span.set_attribute(
        "devcycle.variable.is_defaulted",
        bool(variable.isDefaulted),
    )
    if variable.eval is not None:
        span.set_attribute("devcycle.eval.reason", variable.eval.reason)
        if variable.eval.details:
            span.set_attribute("devcycle.eval.details", variable.eval.details)
        if variable.eval.target_id:
            span.set_attribute("devcycle.eval.target_id", variable.eval.target_id)

    return bool(variable.value)


def create_fast_booking(req: BookingRequest):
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
        return conn.execute(
            "INSERT INTO bookings (seat_id, event_id, customer, status) "
            "VALUES (%s, %s, %s, 'confirmed') "
            "RETURNING id, seat_id, event_id, customer, status, created_at",
            (req.seat_id, req.event_id, req.customer),
        ).fetchone()


def create_safe_booking(req: BookingRequest):
    with connect(autocommit=False) as conn:
        with conn.transaction():
            seat = conn.execute(
                "SELECT seat_id, status FROM seats "
                "WHERE seat_id = %s AND event_id = %s FOR UPDATE",
                (req.seat_id, req.event_id),
            ).fetchone()

            if seat is None:
                raise HTTPException(status_code=404, detail="seat not found")
            if seat["status"] != "available":
                raise HTTPException(status_code=409, detail="seat not available")

            conn.execute(
                "UPDATE seats SET status = 'booked', version = version + 1 "
                "WHERE seat_id = %s",
                (req.seat_id,),
            )
            return conn.execute(
                "INSERT INTO bookings (seat_id, event_id, customer, status) "
                "VALUES (%s, %s, %s, 'confirmed') "
                "RETURNING id, seat_id, event_id, customer, status, created_at",
                (req.seat_id, req.event_id, req.customer),
            ).fetchone()


@app.post("/bookings", status_code=201)
def create_booking(req: BookingRequest, request: Request):
    cohort = request.headers.get("X-Demo-Cohort", "default")
    use_fast_booking = evaluate_fast_booking(req, cohort)

    span = trace.get_current_span()
    span.set_attribute(
        "booking.path",
        "fast-optimistic" if use_fast_booking else "safe-locked",
    )

    if use_fast_booking:
        return create_fast_booking(req)
    return create_safe_booking(req)
