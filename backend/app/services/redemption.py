"""US7.3, task 7.3.1 — Points redemption rules.

Conversion rate : 100 points  = $1.00
Minimum redemption : 500 points ($5.00)
Maximum per booking : user's current balance, capped to the reservation total.

Public API
----------
redemption_quote(db, *, user_id, reservation, points_requested) -> RedemptionQuote
    Validates the request and returns a fully-computed quote.  Raises
    ValueError with a human-readable message on any constraint violation.

apply_redemption(db, *, user_id, reservation, points_requested) -> RedemptionQuote
    Calls redemption_quote, then writes a "points_redeemed" ledger row,
    updates reservation.total_price to the discounted amount, and returns
    the quote so the caller can see the discount applied.

Bugs fixed
----------
1. apply_redemption now updates reservation.total_price so the charge uses
   the discounted amount (previously points were spent but price unchanged).
2. Redeeming twice on one booking now returns 409 (AlreadyRedeemed) instead
   of a 500 from the DB unique constraint.
3. Cancelled/completed reservations cannot be redeemed against (NotRedeemable).
4. reverse_points (in points.py) now also returns any "points_redeemed" rows
   so a refund gives the user their points back.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.points import PointsLedger
from app.models.reservation import Reservation
from app.models.user import User
from app.services.points import get_balance

# ── constants ──────────────────────────────────────────────────────────────
POINTS_PER_DOLLAR: int = 100  # 100 pts = $1.00
MIN_REDEMPTION_POINTS: int = 500  # floor: 500 pts = $5.00

# Redemption is only allowed while the booking is still pending (unpaid).
# A confirmed (paid) booking can't be discounted retroactively — the charge
# has already gone through and the guest would lose their points with no refund.
_REDEEMABLE_STATUSES = {"pending"}


# ── custom exceptions ──────────────────────────────────────────────────────
class AlreadyRedeemed(ValueError):
    """The reservation already has a points_redeemed ledger row."""


class NotRedeemable(ValueError):
    """The reservation is cancelled or completed and cannot be redeemed against."""


def _cents_to_decimal(points: int) -> Decimal:
    """Convert whole points to a dollar Decimal (2 dp)."""
    return (Decimal(points) / Decimal(POINTS_PER_DOLLAR)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


# ── result type ────────────────────────────────────────────────────────────
@dataclass
class RedemptionQuote:
    points_requested: int       # what the caller asked for
    points_applied: int         # what was actually usable (≤ requested)
    dollar_discount: Decimal    # points_applied / 100, rounded to 2 dp
    new_total: Decimal          # reservation.total_price - dollar_discount
    balance_before: int         # user's balance before spending
    balance_after: int          # balance_before - points_applied


# ── validation helpers ─────────────────────────────────────────────────────
def _validate(
    points_requested: int,
    balance: int,
    reservation_total: Decimal,
) -> int:
    """Return the validated (possibly clamped) points_applied.

    Raises ValueError for hard violations; silently clamps to the maximum
    useful amount so callers that pass 'all my points' still get a sensible
    result.
    """
    if points_requested <= 0:
        raise ValueError("points_requested must be a positive integer.")

    if points_requested < MIN_REDEMPTION_POINTS:
        raise ValueError(
            f"Minimum redemption is {MIN_REDEMPTION_POINTS} points "
            f"(${_cents_to_decimal(MIN_REDEMPTION_POINTS):.2f})."
        )

    if balance < MIN_REDEMPTION_POINTS:
        raise ValueError(
            f"Insufficient points balance. You have {balance} points; "
            f"the minimum redemption is {MIN_REDEMPTION_POINTS} points."
        )

    # Maximum useful points: can't discount more than the reservation total.
    max_from_total = int(
        (reservation_total * POINTS_PER_DOLLAR).to_integral_value(
            rounding=ROUND_HALF_UP
        )
    )
    max_points = min(balance, max_from_total)

    # Clamp silently — user asked for more than allowed.
    applied = min(points_requested, max_points)

    # Re-check the floor AFTER clamping. The check above only validated what
    # the guest asked for, so a booking too small to absorb the minimum let
    # the clamp quietly drop below it: on a $3.00 booking a request for 1000
    # points clamped to 300 and was accepted, under the stated 500 floor.
    # Such a booking cannot be redeemed against at all, so say so rather than
    # silently applying less than the advertised minimum.
    if applied < MIN_REDEMPTION_POINTS:
        raise ValueError(
            f"This booking's total is too small to redeem against. The "
            f"minimum redemption is {MIN_REDEMPTION_POINTS} points "
            f"(${_cents_to_decimal(MIN_REDEMPTION_POINTS):.2f}), but at most "
            f"{applied} points can be applied here."
        )

    return applied


# ── public functions ───────────────────────────────────────────────────────
def redemption_quote(
    db: Session,
    *,
    user_id: str,
    reservation: Reservation,
    points_requested: int,
) -> RedemptionQuote:
    """Compute a redemption quote without writing anything to the database."""
    balance = get_balance(db, user_id=user_id)
    total = Decimal(str(reservation.total_price))

    points_applied = _validate(points_requested, balance, total)
    discount = _cents_to_decimal(points_applied)
    new_total = (total - discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    # Clamp new_total to zero (edge case: points cover entire stay).
    new_total = max(Decimal("0.00"), new_total)

    return RedemptionQuote(
        points_requested=points_requested,
        points_applied=points_applied,
        dollar_discount=discount,
        new_total=new_total,
        balance_before=balance,
        balance_after=balance - points_applied,
    )


def apply_redemption(
    db: Session,
    *,
    user_id: str,
    reservation: Reservation,
    points_requested: int,
) -> RedemptionQuote:
    """Validate, write a ledger row, update the reservation total, and return the quote.

    Raises
    ------
    NotRedeemable   – reservation is cancelled or completed.
    AlreadyRedeemed – a points_redeemed row already exists for this reservation.
    ValueError      – points validation failed (too few, below minimum, etc.).
    """
    # Bug fix 3: block redemption on closed reservations.
    if reservation.status not in _REDEEMABLE_STATUSES:
        raise NotRedeemable(
            f"Redemption is not allowed on a {reservation.status!r} reservation."
        )

    # Two locks are needed, and they are taken in a fixed order (user, then
    # reservation) so concurrent redemptions can never deadlock against
    # each other.
    #
    # 1. The USER row serialises redemptions across DIFFERENT bookings of the
    #    same guest. Without it: request A locks res-1 and request B locks
    #    res-2, both read balance 500, and both spend it.
    db.execute(
        select(User.id)
        .where(User.id == user_id)
        .with_for_update()
    )

    # 2. The RESERVATION row still has to be locked too. A previous revision
    #    replaced this lock with the user lock instead of adding to it, which
    #    reopened a different race: the status check above runs before any
    #    lock is held, so a payment could confirm the booking in between and
    #    the redemption would land on an already-charged reservation,
    #    discounting a total the guest had already paid.
    #    populate_existing is REQUIRED here. Without it SQLAlchemy returns the
    #    instance already in the identity map with its cached attributes, so
    #    the re-check below read the stale pre-lock status and passed even
    #    when the database said 'confirmed' -- the lock was taken but the
    #    value it was protecting was never actually re-read. Verified: a plain
    #    re-select returns 'pending' while the row on disk is 'confirmed';
    #    with populate_existing it returns 'confirmed'.
    from app.models.reservation import Reservation as _Res
    locked_reservation = db.execute(
        select(_Res)
        .where(_Res.id == reservation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()

    # Re-check status now that the row is actually locked AND freshly read.
    # The check at the top of this function was only advisory: it ran before
    # the lock, so it cannot rule out a confirmation that committed while we
    # were waiting.
    if locked_reservation is not None and (
        locked_reservation.status not in _REDEEMABLE_STATUSES
    ):
        raise NotRedeemable(
            "Redemption is not allowed on a "
            f"{locked_reservation.status!r} reservation."
        )

    already = db.execute(
        select(PointsLedger).where(
            PointsLedger.reservation_id == reservation.id,
            PointsLedger.reason == "points_redeemed",
        )
    ).scalar_one_or_none()
    if already is not None:
        raise AlreadyRedeemed(
            "Points have already been redeemed for this reservation."
        )

    # Re-read balance inside the lock so we don't use a stale value from a
    # concurrent request that already spent some points.
    quote = redemption_quote(
        db, user_id=user_id,
        reservation=locked_reservation or reservation,
        points_requested=points_requested,
    )

    # Bug fix 1: update total_price so the subsequent charge uses the discounted
    # amount.  Without this the guest loses the points and still pays full price.
    (locked_reservation or reservation).total_price = quote.new_total
    db.add(locked_reservation or reservation)

    entry = PointsLedger(
        user_id=user_id,
        reservation_id=reservation.id,
        delta=-quote.points_applied,
        reason="points_redeemed",
        note=f"Redeemed {quote.points_applied} pts for ${quote.dollar_discount:.2f} discount",
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    return quote
