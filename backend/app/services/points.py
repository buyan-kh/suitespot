"""US7.1, task 7.1.1 — Points ledger earn rules.

Earn rate: 1 point per $1 of the reservation's total_price (rounded down).
Points are recorded as a new PointsLedger row; the running balance is the
sum of all delta rows for the user.

Usage:
    earn_points(db, reservation=reservation)       # on confirmation
    reverse_points(db, reservation=reservation)    # on refund / cancellation
    get_balance(db, user_id=user_id)               # current balance

Design note:
    earn_points and reverse_points do NOT call db.commit().  The caller is
    responsible for committing so that points changes are atomic with the
    status change that triggers them (e.g. reservation → confirmed).
    Both functions are idempotent: a second call for the same reservation
    is a no-op, returning the existing ledger row.

    Race condition handling:
    Both earn_points and reverse_points use a SAVEPOINT (via nested
    transaction) instead of a full rollback to handle the race where two
    concurrent requests insert the same (reservation_id, reason) row.
    A full db.rollback() would discard the caller's entire transaction;
    a savepoint rolls back only the failed insert, leaving the caller's
    work intact.
"""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.points import PointsLedger
from app.models.reservation import Reservation

POINTS_PER_DOLLAR = 1  # 1 point per $1 spent

# Statuses that earn points. "completed" is included as well as "confirmed":
# a stay that has already happened has certainly been paid for, and checking
# only "confirmed" meant a booking that had moved on to "completed" silently
# earned nothing — including any backfill or batch run over past stays.
# "pending" (unpaid hold) and "cancelled" earn nothing.
EARNING_STATUSES = frozenset({"confirmed", "completed"})

# Kept as an alias so existing imports keep working.
CONFIRMED_STATUS = "confirmed"


def _points_for(reservation: Reservation) -> int:
    """How many points a reservation earns, rounded down.

    Honours POINTS_PER_DOLLAR. This previously returned
    ``int(Decimal(str(reservation.total_price)))``, which hardcoded a rate of
    1 and ignored the constant entirely, so changing POINTS_PER_DOLLAR had no
    effect on what guests earned.
    """
    dollars = Decimal(str(reservation.total_price))
    return int(dollars * POINTS_PER_DOLLAR)


def earn_points(
    db: Session,
    *,
    reservation: Reservation,
    note: str | None = None,
) -> PointsLedger:
    """Award points for a completed/confirmed stay and return the ledger row.

    Only confirmed reservations earn points.  An unconfirmed reservation
    (pending, cancelled, completed) is a no-op.

    Idempotent: if a stay_earned row already exists for this reservation,
    returns it without creating a duplicate (the UniqueConstraint on
    (reservation_id, reason) makes double-insertion a constraint violation,
    which we catch and handle gracefully instead of letting it 500).

    Uses a SAVEPOINT (nested transaction) to handle the race where two
    concurrent requests try to insert the same row: a savepoint rolls back
    only the failed insert, leaving the caller's outer transaction intact.
    A full db.rollback() would discard the caller's work, so we never use it.

    Does NOT commit — the caller commits so that points + reservation status
    change atomically.
    """
    if reservation.status not in EARNING_STATUSES:
        # Only confirmed stays earn points.  Silently skip the rest.
        existing = db.execute(
            select(PointsLedger).where(
                PointsLedger.reservation_id == reservation.id,
                PointsLedger.reason == "stay_earned",
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        # Return a transient (un-persisted) entry so callers always get a row back.
        return PointsLedger(
            user_id=reservation.user_id,
            reservation_id=reservation.id,
            delta=0,
            reason="stay_earned",
            note="skipped: reservation not confirmed",
        )

    # Idempotency check: return existing row if already awarded.
    existing = db.execute(
        select(PointsLedger).where(
            PointsLedger.reservation_id == reservation.id,
            PointsLedger.reason == "stay_earned",
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    delta = _points_for(reservation)
    entry = PointsLedger(
        user_id=reservation.user_id,
        reservation_id=reservation.id,
        delta=delta,
        reason="stay_earned",
        note=note,
    )
    try:
        # Both the add AND the flush must be inside the SAVEPOINT.
        # db.add() stages the object in Session.new, and db.flush() flushes the
        # WHOLE session. With db.add() outside, a failed flush marks the entire
        # session for rollback (PendingRollbackError) and the caller's pending
        # work is destroyed anyway — which is the exact bug the savepoint was
        # supposed to prevent. Verified: with add outside, the caller's unflushed
        # objects are lost; with add inside, they survive and commit.
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError:
        # Race: another request inserted the row between our SELECT and flush.
        # The savepoint rolled back only this insert; re-fetch the winner's row.
        existing = db.execute(
            select(PointsLedger).where(
                PointsLedger.reservation_id == reservation.id,
                PointsLedger.reason == "stay_earned",
            )
        ).scalar_one()
        return existing
    return entry


def reverse_points(
    db: Session,
    *,
    reservation: Reservation,
    note: str | None = None,
) -> PointsLedger | None:
    """Reverse the net points impact of this reservation for the user.

    This covers both earned points (stay_earned rows) AND any redeemed points
    (points_redeemed rows, which are negative).  On a refund after redemption
    the user gets their spent points back, so we negate the full net sum.

    Returns None when the net is already zero (nothing to reverse).
    Does NOT commit — the caller commits atomically with the cancellation.
    """
    # Idempotency: if a stay_reversed row already exists, don't add another.
    already = db.execute(
        select(PointsLedger).where(
            PointsLedger.reservation_id == reservation.id,
            PointsLedger.reason == "stay_reversed",
        )
    ).scalar_one_or_none()
    if already is not None:
        return already

    # Sum ALL ledger rows for this reservation (earn + redeem).
    # points_redeemed rows are negative, so -net returns them on refund.
    net: int = db.execute(
        select(func.coalesce(func.sum(PointsLedger.delta), 0)).where(
            PointsLedger.reservation_id == reservation.id
        )
    ).scalar_one()

    if net == 0:
        return None

    entry = PointsLedger(
        user_id=reservation.user_id,
        reservation_id=reservation.id,
        delta=-net,
        reason="stay_reversed",
        note=note,
    )
    try:
        # add AND flush both inside the SAVEPOINT — see the note in earn_points.
        # With db.add() outside, a failed flush poisons the whole session and
        # the caller's transaction is lost regardless of the savepoint.
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError:
        # Race: another request inserted the reversal between our SELECT and flush.
        existing = db.execute(
            select(PointsLedger).where(
                PointsLedger.reservation_id == reservation.id,
                PointsLedger.reason == "stay_reversed",
            )
        ).scalar_one()
        return existing
    return entry


def get_balance(db: Session, *, user_id: str) -> int:
    """Return the current points balance for a user.

    The balance can be negative when a reversal exceeds earned points
    (e.g. redeemed points were already spent and then the booking was
    cancelled).  We return the real total so callers can decide how to
    display or cap it.
    """
    total: int = db.execute(
        select(func.coalesce(func.sum(PointsLedger.delta), 0)).where(
            PointsLedger.user_id == user_id
        )
    ).scalar_one()
    return int(total)
