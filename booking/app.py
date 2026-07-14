import os

import psycopg
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row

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
