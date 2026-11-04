import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Airline(Base):
    __tablename__ = "airlines"

    code: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]


class Flight(Base):
    __tablename__ = "flights"

    id: Mapped[int] = mapped_column(primary_key=True)
    airline_code: Mapped[str] = mapped_column(ForeignKey("airlines.code"))
    number: Mapped[str]
    origin: Mapped[str]
    destination: Mapped[str]
    departure_time: Mapped[datetime]
    arrival_time: Mapped[datetime]
    total_seats: Mapped[int]
    available_seats: Mapped[int]
    price_kopecks: Mapped[int]
    status: Mapped[str]

    airline: Mapped[Airline] = relationship(lazy="joined")


class SeatReservation(Base):
    __tablename__ = "seat_reservations"

    id: Mapped[int] = mapped_column(primary_key=True)
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"))
    booking_id: Mapped[uuid.UUID]
    seat_count: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
