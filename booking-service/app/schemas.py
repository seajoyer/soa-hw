import uuid
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field

from flight.v1 import flight_pb2

INT32_MAX = 2**31 - 1
INT64_MAX = 2**63 - 1


class FlightOut(BaseModel):
    id: int
    flight_number: str
    airline: str
    origin: str
    destination: str
    departure_time: datetime
    arrival_time: datetime
    total_seats: int
    available_seats: int
    price_kopecks: int
    status: str

    @classmethod
    def from_message(cls, flight):
        return cls(
            id=flight.id,
            flight_number=flight.flight_number,
            airline=flight.airline,
            origin=flight.origin,
            destination=flight.destination,
            departure_time=flight.departure_time.ToDatetime(tzinfo=timezone.utc),
            arrival_time=flight.arrival_time.ToDatetime(tzinfo=timezone.utc),
            total_seats=flight.total_seats,
            available_seats=flight.available_seats,
            price_kopecks=flight.price_kopecks,
            status=flight_pb2.FlightStatus.Name(flight.status).removeprefix("FLIGHT_STATUS_"),
        )


class BookingCreate(BaseModel):
    user_id: int = Field(gt=0, le=INT64_MAX)
    flight_id: int = Field(gt=0, le=INT64_MAX)
    passenger_name: str = Field(max_length=200, pattern=r"\S")
    passenger_email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    seat_count: int = Field(gt=0, le=INT32_MAX)


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: int
    flight_id: int
    passenger_name: str
    passenger_email: str
    seat_count: int
    total_price_kopecks: int
    status: str
    created_at: datetime
