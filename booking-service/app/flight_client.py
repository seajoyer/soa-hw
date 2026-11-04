import os
from datetime import datetime, time, timezone

import grpc
from google.protobuf.timestamp_pb2 import Timestamp

from flight.v1 import flight_pb2, flight_pb2_grpc

from app.auth import ApiKeyInterceptor
from app.circuit_breaker import CircuitBreakerInterceptor
from app.retry import RetryInterceptor

TIMEOUT_SECONDS = 5

channel = grpc.intercept_channel(
    grpc.insecure_channel(os.environ["FLIGHT_SERVICE_ADDR"], options=[("grpc.dns_min_time_between_resolutions_ms", 1000)]),
    CircuitBreakerInterceptor(),
    RetryInterceptor(),
    ApiKeyInterceptor(),
)
stub = flight_pb2_grpc.FlightServiceStub(channel)


def search_flights(origin, destination, date):
    request = flight_pb2.SearchFlightsRequest(origin=origin, destination=destination)
    if date is not None:
        departure_date = Timestamp()
        departure_date.FromDatetime(datetime.combine(date, time(), tzinfo=timezone.utc))
        request.departure_date.CopyFrom(departure_date)
    return stub.SearchFlights(request, timeout=TIMEOUT_SECONDS).flights


def get_flight(flight_id):
    return stub.GetFlight(flight_pb2.GetFlightRequest(flight_id=flight_id), timeout=TIMEOUT_SECONDS)


def reserve_seats(flight_id, seat_count, booking_id):
    request = flight_pb2.ReserveSeatsRequest(flight_id=flight_id, seat_count=seat_count, booking_id=str(booking_id))
    return stub.ReserveSeats(request, timeout=TIMEOUT_SECONDS)


def release_reservation(booking_id):
    request = flight_pb2.ReleaseReservationRequest(booking_id=str(booking_id))
    return stub.ReleaseReservation(request, timeout=TIMEOUT_SECONDS)
