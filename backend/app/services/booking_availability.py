import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.hotel import Hotel
from app.models.reservation import Reservation
from app.models.room import Room
from app.models.user import User
from app.services.availability import FREE_STATUSES, is_room_available
from app.services.pricing import full_stay_total
from app.services.stay_overlap import StayConflict, find_overlapping_stay

logger = logging.getLogger(__name__)

HOLD_MINUTES = 15
STATUS_PENDING = "pending"
STATUS_CANCELLED = FREE_STATUSES[0]


class BookingError(Exception):
    """Base class for booking errors."""


class RoomNotFound(BookingError):
    pass


class InvalidStay(BookingError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


class RoomUnavailable(BookingError):
    pass


class OverlappingStay(BookingError):
    """The guest already holds a stay at a different hotel on some of these nights."""

    def __init__(self, conflict: StayConflict):
        super().__init__(
            f"You already have a stay at {conflict.hotel_name} "
            f"from {conflict.check_in} to {conflict.check_out}."
        )
        self.conflict = conflict


def _utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; treat them as UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def release_expired_holds(
    db: Session,
    *,
    now: datetime | None = None,
) -> int:
    """Cancel pending reservations older than HOLD_MINUTES.

    Also reverses any points that were redeemed against an expired hold so the
    guest gets their points back.  (Earned points are only awarded on
    confirmation, so there is nothing to reverse there.)
    """
    from app.services.points import reverse_points  # local import avoids circular

    now = now or datetime.now(timezone.utc)
    cutoff = timedelta(minutes=HOLD_MINUTES)

    pending = db.execute(
        select(Reservation).where(
            Reservation.status == STATUS_PENDING
        )
    ).scalars()

    released = 0

    for reservation in pending:
        if (
            reservation.created_at
            and now - _utc(reservation.created_at) >= cutoff
        ):
            reservation.status = STATUS_CANCELLED
            # Return any redeemed points so the guest isn't penalised for an
            # expired hold.  reverse_points is a no-op when there's nothing to
            # reverse and idempotent if the hold was already cancelled.
            #
            # Wrapped in its own SAVEPOINT. A bare try/except was not enough:
            # swallowing the exception still left the session in a failed
            # transaction, so the db.commit() below blew up. This function runs
            # at the top of place_hold, so ONE un-reversible ledger row would
            # have made every booking request on the site fail until it was
            # cleaned up by hand. The savepoint confines the damage to this
            # one reversal; the hold is still released either way.
            try:
                with db.begin_nested():
                    reverse_points(db, reservation=reservation)
            except Exception:
                logger.exception(
                    "Could not return redeemed points for expired hold %s; "
                    "releasing the hold anyway. The guest may be owed points.",
                    reservation.id,
                )
            released += 1

    if released:
        db.commit()

    return released


def place_hold(
    db: Session,
    *,
    user_id: str,
    room_id: str,
    check_in: date,
    check_out: date,
    num_guests: int = 1,
    special_requests: str | None = None,
    now: datetime | None = None,
) -> Reservation:
    now = now or datetime.now(timezone.utc)

    if check_out <= check_in:
        raise InvalidStay(
            "check_out",
            "Check-out must be after check-in.",
        )

    if check_in < now.date():
        raise InvalidStay(
            "check_in",
            "Check-in cannot be in the past.",
        )

    if num_guests < 1:
        raise InvalidStay(
            "num_guests",
            "Number of guests must be at least 1.",
        )

    release_expired_holds(db, now=now)

    # The room lock below only serializes one room. Lock the guest too, so two
    # tabs booking different hotels at the same moment can't both pass the
    # overlap check. Different guests never wait on each other.
    db.execute(select(User.id).where(User.id == user_id).with_for_update())

    # FOR UPDATE locks the room row on PostgreSQL, so two guests submitting at
    # the same moment are checked one after the other. SQLite ignores it.
    room = db.execute(
        select(Room).where(Room.id == room_id).with_for_update()
    ).scalar_one_or_none()

    hotel = db.get(Hotel, room.hotel_id) if room is not None else None
    if room is None or hotel is None or not hotel.is_active:
        db.rollback()  # release the room lock
        raise RoomNotFound(f"Room {room_id} does not exist.")

    if num_guests > room.max_guests:
        raise InvalidStay(
            "num_guests",
            f"This room sleeps at most {room.max_guests} guests.",
        )

    conflict = find_overlapping_stay(
        db, user_id=user_id, hotel_id=room.hotel_id, check_in=check_in, check_out=check_out
    )
    if conflict is not None:
        db.rollback()  # release the locks
        raise OverlappingStay(conflict)

    if not is_room_available(db, room.id, check_in, check_out):
        db.rollback()  # release the room lock
        raise RoomUnavailable("This room is no longer available for those dates.")

    nights = (check_out - check_in).days
    # Bug fix (3.2.1): store the full amount including fees and tax so that the
    # breakdown endpoint and payment-confirmation always agree on the total.
    total_price = full_stay_total(room.price_per_night, nights)

    reservation = Reservation(
        user_id=user_id,
        room_id=room.id,
        check_in_date=check_in,
        check_out_date=check_out,
        num_guests=num_guests,
        total_price=total_price,
        status=STATUS_PENDING,
        special_requests=special_requests,
    )

    db.add(reservation)
    db.commit()
    db.refresh(reservation)

    return reservation
