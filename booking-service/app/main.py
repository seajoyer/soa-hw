import logging
import uuid
from datetime import date

import grpc
from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app import flight_client
from app.db import Session
from app.orm import Booking
from app.schemas import INT64_MAX, BookingCreate, BookingOut, FlightOut

GRPC_TO_HTTP = {
    grpc.StatusCode.INVALID_ARGUMENT: 400,
    grpc.StatusCode.NOT_FOUND: 404,
    grpc.StatusCode.ALREADY_EXISTS: 409,
    grpc.StatusCode.FAILED_PRECONDITION: 409,
    grpc.StatusCode.RESOURCE_EXHAUSTED: 409,
    grpc.StatusCode.UNAVAILABLE: 503,
    grpc.StatusCode.DEADLINE_EXCEEDED: 504,
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Booking Service")


@app.exception_handler(grpc.RpcError)
def grpc_error_handler(request: Request, error: grpc.RpcError):
    return JSONResponse(status_code=GRPC_TO_HTTP.get(error.code(), 502), content={"detail": error.details()})


@app.get("/flights")
def search_flights(origin: str, destination: str, date: date | None = None) -> list[FlightOut]:
    return [FlightOut.from_message(flight) for flight in flight_client.search_flights(origin, destination, date)]


@app.get("/flights/{flight_id}")
def get_flight(flight_id: int = Path(gt=0, le=INT64_MAX)) -> FlightOut:
    return FlightOut.from_message(flight_client.get_flight(flight_id))


@app.post("/bookings", status_code=201)
def create_booking(body: BookingCreate) -> BookingOut:
    booking_id = uuid.uuid4()
    flight = flight_client.get_flight(body.flight_id)
    flight_client.reserve_seats(flight.id, body.seat_count, booking_id)
    booking = Booking(
        id=booking_id,
        user_id=body.user_id,
        flight_id=flight.id,
        passenger_name=body.passenger_name,
        passenger_email=body.passenger_email,
        seat_count=body.seat_count,
        total_price_kopecks=body.seat_count * flight.price_kopecks,
        status="CONFIRMED",
    )
    try:
        with Session.begin() as session:
            session.add(booking)
    except Exception:
        flight_client.release_reservation(booking_id)
        raise
    return booking


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: uuid.UUID) -> BookingOut:
    with Session() as session:
        booking = session.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(404, f"booking {booking_id} not found")
    return booking


@app.post("/bookings/{booking_id}/cancel")
def cancel_booking(booking_id: uuid.UUID) -> BookingOut:
    with Session.begin() as session:
        booking = session.get(Booking, booking_id, with_for_update=True)
        if booking is None:
            raise HTTPException(404, f"booking {booking_id} not found")
        if booking.status != "CONFIRMED":
            raise HTTPException(409, f"booking {booking_id} is {booking.status}")
        try:
            flight_client.release_reservation(booking.id)
        except grpc.RpcError as error:
            if error.code() != grpc.StatusCode.NOT_FOUND:
                raise
        booking.status = "CANCELLED"
    return booking


@app.get("/bookings")
def list_bookings(user_id: int = Query(gt=0, le=INT64_MAX)) -> list[BookingOut]:
    with Session() as session:
        bookings = session.scalars(
            select(Booking).where(Booking.user_id == user_id).order_by(Booking.created_at.desc())
        ).all()
    return bookings
