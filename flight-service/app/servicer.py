import re
import uuid
from datetime import timezone

import grpc
from google.protobuf.timestamp_pb2 import Timestamp
from sqlalchemy import cast, Date, func, select, update
from sqlalchemy.exc import IntegrityError

from flight.v1 import flight_pb2, flight_pb2_grpc

from app import cache
from app.db import Session
from app.orm import Flight, SeatReservation

IATA_CODE = re.compile(r"^[A-Z]{3}$")


def timestamp(value):
    result = Timestamp()
    result.FromDatetime(value)
    return result


def flight_message(flight):
    return flight_pb2.Flight(
        id=flight.id,
        flight_number=flight.airline_code + flight.number,
        airline=flight.airline.name,
        origin=flight.origin,
        destination=flight.destination,
        departure_time=timestamp(flight.departure_time),
        arrival_time=timestamp(flight.arrival_time),
        total_seats=flight.total_seats,
        available_seats=flight.available_seats,
        price_kopecks=flight.price_kopecks,
        status=flight_pb2.FlightStatus.Value(f"FLIGHT_STATUS_{flight.status}"),
    )


def reservation_message(reservation):
    return flight_pb2.SeatReservation(
        id=reservation.id,
        flight_id=reservation.flight_id,
        booking_id=str(reservation.booking_id),
        seat_count=reservation.seat_count,
        status=flight_pb2.ReservationStatus.Value(f"RESERVATION_STATUS_{reservation.status}"),
        created_at=timestamp(reservation.created_at),
    )


def parse_booking_id(value, context):
    try:
        return uuid.UUID(value)
    except ValueError:
        context.abort(grpc.StatusCode.INVALID_ARGUMENT, "booking_id must be a UUID")


class FlightServicer(flight_pb2_grpc.FlightServiceServicer):
    def SearchFlights(self, request, context):
        if not IATA_CODE.match(request.origin) or not IATA_CODE.match(request.destination):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "origin and destination must be IATA codes")
        date = request.departure_date.ToDatetime(tzinfo=timezone.utc).date() if request.HasField("departure_date") else None
        key = cache.search_key(request.origin, request.destination, date)
        cached = cache.get(key)
        if cached is not None:
            return flight_pb2.SearchFlightsResponse.FromString(cached)
        query = (
            select(Flight)
            .where(
                Flight.origin == request.origin,
                Flight.destination == request.destination,
                Flight.status == "SCHEDULED",
            )
            .order_by(Flight.departure_time)
        )
        if date is not None:
            query = query.where(cast(func.timezone("UTC", Flight.departure_time), Date) == date)
        with Session() as session:
            flights = session.scalars(query).all()
        response = flight_pb2.SearchFlightsResponse(flights=[flight_message(flight) for flight in flights])
        cache.set(key, response.SerializeToString())
        return response

    def GetFlight(self, request, context):
        if request.flight_id <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "flight_id must be positive")
        key = cache.flight_key(request.flight_id)
        cached = cache.get(key)
        if cached is not None:
            return flight_pb2.Flight.FromString(cached)
        with Session() as session:
            flight = session.get(Flight, request.flight_id)
        if flight is None:
            context.abort(grpc.StatusCode.NOT_FOUND, f"flight {request.flight_id} not found")
        response = flight_message(flight)
        cache.set(key, response.SerializeToString())
        return response

    def ReserveSeats(self, request, context):
        if request.flight_id <= 0 or request.seat_count <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "flight_id and seat_count must be positive")
        booking_id = parse_booking_id(request.booking_id, context)
        try:
            with Session.begin() as session:
                flight = session.scalars(
                    select(Flight).where(Flight.id == request.flight_id).with_for_update(of=Flight)
                ).first()
                if flight is None:
                    context.abort(grpc.StatusCode.NOT_FOUND, f"flight {request.flight_id} not found")
                existing = session.scalars(
                    select(SeatReservation).where(SeatReservation.booking_id == booking_id)
                ).first()
                if existing is not None:
                    if (existing.flight_id, existing.seat_count, existing.status) != (flight.id, request.seat_count, "ACTIVE"):
                        context.abort(
                            grpc.StatusCode.ALREADY_EXISTS, f"reservation for booking {booking_id} already exists"
                        )
                    return reservation_message(existing)
                if flight.status != "SCHEDULED":
                    context.abort(grpc.StatusCode.FAILED_PRECONDITION, f"flight {flight.id} is {flight.status}")
                if flight.available_seats < request.seat_count:
                    context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, f"not enough seats on flight {flight.id}")
                flight.available_seats -= request.seat_count
                reservation = SeatReservation(
                    flight_id=flight.id,
                    booking_id=booking_id,
                    seat_count=request.seat_count,
                    status="ACTIVE",
                )
                session.add(reservation)
                session.flush()
        except IntegrityError:
            context.abort(grpc.StatusCode.ALREADY_EXISTS, f"reservation for booking {booking_id} already exists")
        cache.invalidate_flight(flight)
        return reservation_message(reservation)

    def ReleaseReservation(self, request, context):
        booking_id = parse_booking_id(request.booking_id, context)
        with Session.begin() as session:
            reservation = session.scalars(
                update(SeatReservation)
                .where(SeatReservation.booking_id == booking_id, SeatReservation.status == "ACTIVE")
                .values(status="RELEASED")
                .returning(SeatReservation)
            ).first()
            if reservation is None:
                context.abort(grpc.StatusCode.NOT_FOUND, f"active reservation for booking {booking_id} not found")
            flight = session.scalars(
                update(Flight)
                .where(Flight.id == reservation.flight_id)
                .values(available_seats=Flight.available_seats + reservation.seat_count)
                .returning(Flight)
            ).one()
        cache.invalidate_flight(flight)
        return reservation_message(reservation)

    def UpdateFlight(self, request, context):
        if request.flight_id <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "flight_id must be positive")
        if not request.HasField("status") and not request.HasField("price_kopecks"):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "status or price_kopecks must be set")
        if request.HasField("status") and request.status == flight_pb2.FLIGHT_STATUS_UNSPECIFIED:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "status must be specified")
        if request.HasField("price_kopecks") and request.price_kopecks <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "price_kopecks must be positive")
        with Session.begin() as session:
            flight = session.scalars(
                select(Flight).where(Flight.id == request.flight_id).with_for_update(of=Flight)
            ).first()
            if flight is None:
                context.abort(grpc.StatusCode.NOT_FOUND, f"flight {request.flight_id} not found")
            if request.HasField("status"):
                flight.status = flight_pb2.FlightStatus.Name(request.status).removeprefix("FLIGHT_STATUS_")
            if request.HasField("price_kopecks"):
                flight.price_kopecks = request.price_kopecks
        cache.invalidate_flight(flight)
        return flight_message(flight)
