"""Change the dates, room or party size of a reservation (US2.3, task 2.3.1).

The guest keeps the same reservation (same id) and asks for different dates, a
different room, or a different number of guests. We re-check that the new room
is free for the new dates, then update the reservation and re-quote its total.

The availability rule lives in app.services.availability and is reused as is, so
search, booking and modifying can't disagree. To ask "is this room free, not
counting this reservation itself?" we briefly mark the reservation cancelled
inside the same locked transaction, ask the rule, then put the status back. The
reservation can therefore move onto dates that overlap its own old dates (for
example extending a stay by a night) without conflicting with itself.

Money is NOT handled here. The new total and the difference are reported so the
price re-quote (2.3.2) and the charge/refund work (3.1 / 3.3) can act on them.
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.hotel import Hotel
from app.models.reservation import Reservation
from app.models.room import Room
from app.models.user import User
from app.services.availability import FREE_STATUSES, is_room_available
from app.services.booking_availability import (
    InvalidStay,
    OverlappingStay,
    RoomNotFound,
    RoomUnavailable,
    release_expired_holds,
)
from app.services.pricing import (
    full_stay_total,
    is_fee_inclusive_total,
    money,
    stay_total,
)
from app.services.stay_overlap import find_overlapping_stay

MODIFIABLE_STATUSES = ("pending", "confirmed")
STATUS_CANCELLED = FREE_STATUSES[0]


class ModificationError(Exception):
    """Base class. Routers map each subclass to an HTTP error."""


class ReservationNotFound(ModificationError):  # -> 404
    pass


class NotModifiable(ModificationError):  # -> 409
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class Modification:
    reservation: Reservation
    old_total: Decimal
    new_total: Decimal
    changed: bool  # False when the request asked for what the reservation already is

    @property
    def difference(self) -> Decimal:
        return self.new_total - self.old_total


def _redeemed_discount(db: Session, reservation_id: str) -> Decimal:
    """Dollar value of points already redeemed against this reservation.

    Returns 0.00 when nothing was redeemed, or when the loyalty feature is not
    present on this branch (the import is local and guarded so this module
    keeps working without it).
    """
    try:
        from app.models.points import PointsLedger
        from app.services.redemption import POINTS_PER_DOLLAR
    except ImportError:  # pragma: no cover - points feature not on this branch
        return Decimal("0.00")

    spent = db.execute(
        select(func.coalesce(func.sum(PointsLedger.delta), 0)).where(
            PointsLedger.reservation_id == reservation_id,
            PointsLedger.reason == "points_redeemed",
        )
    ).scalar_one()
    if not spent:
        return Decimal("0.00")
    # points_redeemed rows are negative; the discount is their absolute value.
    return money(Decimal(abs(int(spent))) / Decimal(POINTS_PER_DOLLAR))


def modify_reservation(
    db: Session,
    *,
    reservation_id: str,
    user_id: str,
    room_id: str | None = None,
    check_in: date | None = None,
    check_out: date | None = None,
    num_guests: int | None = None,
    now: datetime | None = None,
) -> Modification:
    """Apply changes to one of the user's own reservations."""

    now = now or datetime.now(timezone.utc)
    today = now.date()

    release_expired_holds(db, now=now)

    # Lock the guest before checking overlapping stays.
    db.execute(
        select(User.id)
        .where(User.id == user_id)
        .with_for_update()
    )

    reservation = db.execute(
        select(Reservation)
        .where(
            Reservation.id == reservation_id,
            Reservation.user_id == user_id,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if reservation is None:
        raise ReservationNotFound(reservation_id)

    if reservation.status not in MODIFIABLE_STATUSES:
        db.rollback()
        raise NotModifiable(
            f"A {reservation.status} reservation can't be changed."
        )

    if reservation.check_in_date < today:
        db.rollback()
        raise NotModifiable(
            "A stay that has already started can't be changed."
        )

    new_room_id = room_id or reservation.room_id
    new_in = check_in or reservation.check_in_date
    new_out = check_out or reservation.check_out_date
    new_guests = (
        num_guests
        if num_guests is not None
        else reservation.num_guests
    )
    old_total = money(reservation.total_price)

    if (
        new_room_id,
        new_in,
        new_out,
        new_guests,
    ) == (
        reservation.room_id,
        reservation.check_in_date,
        reservation.check_out_date,
        reservation.num_guests,
    ):
        db.rollback()
        return Modification(
            reservation,
            old_total,
            old_total,
            changed=False,
        )

    if new_out <= new_in:
        db.rollback()
        raise InvalidStay(
            "check_out",
            "Check-out must be after check-in.",
        )

    if new_in < today:
        db.rollback()
        raise InvalidStay(
            "check_in",
            "Check-in cannot be in the past.",
        )

    if new_guests < 1:
        db.rollback()
        raise InvalidStay(
            "num_guests",
            "Number of guests must be at least 1.",
        )

    room = db.execute(
        select(Room)
        .where(Room.id == new_room_id)
        .with_for_update()
    ).scalar_one_or_none()

    hotel = db.get(Hotel, room.hotel_id) if room is not None else None

    if room is None or hotel is None or not hotel.is_active:
        db.rollback()
        raise RoomNotFound(
            f"Room {new_room_id} does not exist."
        )

    if new_guests > room.max_guests:
        db.rollback()
        raise InvalidStay(
            "num_guests",
            f"This room sleeps at most {room.max_guests} guests.",
        )

    # A guest cannot hold stays at different hotels on overlapping nights.
    conflict = find_overlapping_stay(
        db,
        user_id=user_id,
        hotel_id=room.hotel_id,
        check_in=new_in,
        check_out=new_out,
        exclude_reservation_id=reservation.id,
    )

    if conflict is not None:
        db.rollback()
        raise OverlappingStay(conflict)

    # Temporarily cancel this reservation so it does not conflict with itself.
    original_status = reservation.status
    reservation.status = STATUS_CANCELLED
    db.flush()

    if not is_room_available(
        db,
        room.id,
        new_in,
        new_out,
    ):
        db.rollback()
        raise RoomUnavailable(
            "That room is not available for the new dates."
        )

    reservation.status = original_status

    # Price the new stay on the SAME basis the booking was made on.
    #
    # Normally that is full_stay_total, matching what place_hold stores
    # (3.2.1 / 3.2.2). But a booking made before 3.2.1 stores a bare subtotal,
    # and repricing it with fees pulled the guest into a fee regime that did
    # not exist when they booked: moving a 3-night $300 stay by one day added
    # $164.80 they never agreed to, just for changing a date. Those bookings
    # stay on the bare basis -- they are grandfathered, not re-tariffed.
    #
    # The old total is measured against the CURRENT nights/rate it was booked
    # at, not the new ones, because that is what tells us which regime wrote it.
    old_nights = (reservation.check_out_date - reservation.check_in_date).days
    old_room = db.get(Room, reservation.room_id)

    # Add any points discount back before classifying. The stored total on a
    # discounted booking is the post-discount amount, which full_stay_total
    # never produced, so classifying it directly mislabels a perfectly modern
    # booking as legacy and drops it onto the bare basis.
    discount = _redeemed_discount(db, reservation.id)
    gross_old_total = money(Decimal(str(reservation.total_price)) + discount)

    was_fee_inclusive = is_fee_inclusive_total(
        gross_old_total,
        old_nights,
        old_room.price_per_night if old_room is not None else None,
    )

    price_for_stay = full_stay_total if was_fee_inclusive else stay_total
    new_total = price_for_stay(
        room.price_per_night,
        (new_out - new_in).days,
    )

    # Carry the discount across the reprice. Repricing used to overwrite
    # total_price outright, which silently undid the discount while leaving
    # the points_redeemed ledger row in place: the guest's points stayed spent
    # AND they were billed the full new total. Capped at the new total so a
    # cheaper stay cannot go negative. The ledger is unchanged, so the points
    # stay spent exactly once and a later cancellation still reverses them.
    if discount > 0:
        new_total = money(max(Decimal("0.00"), new_total - discount))

    reservation.room_id = room.id
    reservation.check_in_date = new_in
    reservation.check_out_date = new_out
    reservation.num_guests = new_guests
    reservation.total_price = new_total

    db.commit()
    db.refresh(reservation)

    return Modification(
        reservation,
        old_total,
        new_total,
        changed=True,
    )
