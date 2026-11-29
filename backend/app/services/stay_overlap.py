from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.hotel import Hotel
from app.models.reservation import Reservation
from app.models.room import Room
from app.services.availability import FREE_STATUSES

# Mirror of booking_availability constants (avoid circular import)
_HOLD_MINUTES = 15
_STATUS_PENDING = "pending"


@dataclass(frozen=True)
class StayConflict:
    reservation_id: str
    hotel_id: str
    hotel_name: str
    check_in: date
    check_out: date


def _is_expired_hold(reservation: Reservation, now: datetime) -> bool:
    """True when this pending hold is past _HOLD_MINUTES (same logic as requote service)."""
    if reservation.status != _STATUS_PENDING or reservation.created_at is None:
        return False
    created = reservation.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return now - created >= timedelta(minutes=_HOLD_MINUTES)


def find_overlapping_stay(
    db: Session,
    *,
    user_id: str,
    hotel_id: str,
    check_in: date,
    check_out: date,
    exclude_reservation_id: str | None = None,
    now: datetime | None = None,
) -> StayConflict | None:
    """The guest's earliest stay at a different hotel that shares a night, or None.

    exclude_reservation_id lets a reservation being changed ignore itself.
    now, when provided, filters out expired pending holds (they don't block).
    """
    stmt = (
        select(Reservation)
        .join(Room, Room.id == Reservation.room_id)
        .join(Hotel, Hotel.id == Room.hotel_id)
        .where(
            Reservation.user_id == user_id,
            Reservation.status.not_in(FREE_STATUSES),
            Hotel.id != hotel_id,
            Reservation.check_in_date < check_out,  # starts before the new stay ends
            Reservation.check_out_date > check_in,  # ends after the new stay starts
        )
        .order_by(Reservation.check_in_date, Reservation.id)
    )
    if exclude_reservation_id is not None:
        stmt = stmt.where(Reservation.id != exclude_reservation_id)
    rows = db.scalars(stmt).all()

    for r in rows:
        if now is not None and _is_expired_hold(r, now):
            continue
        # Reload the hotel name via the room relationship
        room = db.get(Room, r.room_id)
        hotel = db.get(Hotel, room.hotel_id)
        return StayConflict(
            reservation_id=r.id,
            hotel_id=hotel.id,
            hotel_name=hotel.name,
            check_in=r.check_in_date,
            check_out=r.check_out_date,
        )
    return None
