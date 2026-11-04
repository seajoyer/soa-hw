import uuid
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    flight_id: Mapped[int]
    passenger_name: Mapped[str]
    passenger_email: Mapped[str]
    seat_count: Mapped[int]
    total_price_kopecks: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
