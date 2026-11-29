"""GET /reservations/{id}/breakdown — full price breakdown (US3.2, task 3.2.1).

Returns the rate per night, number of nights, each fee line item, tax, and
total so the checkout screen can show a fully itemised summary before the
guest pays.

The ``total`` in this response always equals ``Reservation.total_price``
(the amount the guest was actually charged), so rate changes after booking
never cause the breakdown to disagree with the charge.
"""

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models import Reservation, Room, User
from app.services.pricing import _FEE_RULES, _TAX_RATE, money

router = APIRouter(prefix="/reservations", tags=["reservations"])


class LineItem(BaseModel):
    label: str
    amount: float


class BreakdownResponse(BaseModel):
    rate_per_night: float
    nights: int
    subtotal: float
    fees: list[LineItem]
    tax: float
    total: float
    # False when the stored total predates fee-inclusive pricing (US3.2) and
    # therefore cannot be split into fee lines. The endpoint reports the real
    # charge rather than inventing a breakdown it cannot know. See
    # _is_fee_inclusive below.
    fees_itemized: bool = True


def _points_discount(db: Session, reservation_id: str) -> Decimal:
    """Dollar value of points redeemed against this reservation, or 0.00.

    Local, guarded import so this module keeps working on branches where the
    loyalty feature is not present.
    """
    try:
        from app.models.points import PointsLedger
        from app.services.redemption import POINTS_PER_DOLLAR
    except ImportError:  # pragma: no cover - points feature not on this branch
        return Decimal("0.00")

    from sqlalchemy import func

    spent = db.execute(
        select(func.coalesce(func.sum(PointsLedger.delta), 0)).where(
            PointsLedger.reservation_id == reservation_id,
            PointsLedger.reason == "points_redeemed",
        )
    ).scalar_one()
    if not spent:
        return Decimal("0.00")
    return money(Decimal(abs(int(spent))) / Decimal(POINTS_PER_DOLLAR))


def _is_fee_inclusive(total: Decimal, nights: int, room_rate: Decimal) -> bool:
    """Was this total produced by full_stay_total, or is it a bare subtotal?

    This cannot be decided from the number alone -- full_stay_total maps onto
    a continuous range, so many bare subtotals are also valid fee-inclusive
    totals for some other rate. The room's own nightly rate is the external
    evidence that settles it.

    Two signals, either of which rules a total OUT:

    1. The back-calculated subtotal is <= 0. A total below the fixed fees
       (resort + cleaning, plus tax) cannot have come from full_stay_total at
       any positive rate. This is what a points-discounted total looks like,
       and inverting one produced a NEGATIVE nightly rate and negative fees.

    2. total / nights lands exactly on the room's current nightly rate. A
       fee-inclusive total essentially never does, because it carries roughly
       33% in fees and tax on top; a legacy bare total does so by definition.
       This is what a pre-3.2.1 paid booking looks like, and inverting one
       invented a $55.41/night rate for a stay booked at $100.
    """
    if nights <= 0:
        return False

    tax_factor = Decimal("1") + _TAX_RATE
    night_total = Decimal("0")
    flat_total = Decimal("0")
    pct_factor = Decimal("1")
    for _label, kind, value in _FEE_RULES:
        if kind == "pct":
            pct_factor += value
        elif kind == "night":
            night_total += value * nights
        else:
            flat_total += value

    pre_tax = total / tax_factor
    subtotal = (pre_tax - night_total - flat_total) / pct_factor
    if subtotal <= 0:
        return False

    if room_rate and money(total / nights) == money(room_rate):
        return False

    return True


def _breakdown_from_stored_total(
    stored_total: Decimal, nights: int
) -> tuple[Decimal, Decimal, list[tuple[str, Decimal]], Decimal]:
    """Back-calculate rate_per_night and fee lines from the stored total_price.

    Because total_price was computed from the rate that was locked in at
    booking time, this always agrees with what the guest was charged — even
    if the room's nightly rate has changed since.

    Returns (rate_per_night, subtotal, fee_lines[(label, amount)], tax).
    subtotal + fees + tax is guaranteed to equal stored_total exactly.
    """
    # The stored total is: (rate*nights + 10%*rate*nights + $15*nights + $40) * 1.12
    # Solve for rate*nights = subtotal:
    #   total = (subtotal * 1.10 + 15*nights + 40) * 1.12
    #   total / 1.12 = subtotal * 1.10 + 15*nights + 40
    #   subtotal = (total/1.12 - 15*nights - 40) / 1.10
    # This is the algebraic inverse of full_stay_total().
    tax_factor = Decimal("1") + _TAX_RATE  # 1.12

    pre_tax = (stored_total / tax_factor).quantize(Decimal("0.0001"))

    # Remove per-night and flat fees to isolate subtotal * (1 + pct_fee)
    pct_factor = Decimal("1")
    night_total = Decimal("0")
    flat_total = Decimal("0")
    for _label, kind, value in _FEE_RULES:
        if kind == "pct":
            pct_factor += value
        elif kind == "night":
            night_total += value * nights
        else:
            flat_total += value

    raw_subtotal = ((pre_tax - night_total - flat_total) / pct_factor).quantize(
        Decimal("0.0001")
    )
    rate = money(raw_subtotal / nights) if nights else Decimal("0.00")

    # Display the subtotal that matches the rate we are about to show, so that
    # rate x nights = subtotal holds on screen. Fees are derived from that same
    # displayed subtotal, so the percentage line is consistent with it too.
    subtotal = money(rate * nights)

    fee_lines: list[tuple[str, Decimal]] = []
    for label, kind, value in _FEE_RULES:
        if kind == "pct":
            amt = money(subtotal * value)
        elif kind == "night":
            amt = money(value * nights)
        else:
            amt = money(value)
        fee_lines.append((label, amt))

    fee_total = sum(a for _, a in fee_lines)

    # Tax is the REMAINDER, not a recomputation.
    #
    # The back-calculation cannot always recover the original rate exactly:
    # full_stay_total quantizes once at the end and that rounding is not
    # invertible. Measured over 5,676 rate/night combinations the recovered
    # rate is a cent out for 4.4% of them, and recomputing tax from it left
    # the displayed lines not adding up to what the guest is charged -- the
    # one invariant this endpoint exists to guarantee.
    #
    # Taking tax as (stored_total - subtotal - fees) makes the lines sum to
    # reservation.total_price exactly for every input. Any sub-cent residue
    # lands in the tax line, which is where a rounding remainder belongs.
    tax = stored_total - subtotal - fee_total
    return rate, subtotal, fee_lines, tax


@router.get("/{reservation_id}/breakdown", response_model=BreakdownResponse)
def get_breakdown(
    reservation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reservation = db.execute(
        select(Reservation).where(
            Reservation.id == reservation_id,
            Reservation.user_id == user.id,
        )
    ).scalar_one_or_none()
    if reservation is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="Reservation not found.",
        )

    nights = (reservation.check_out_date - reservation.check_in_date).days
    stored_total = money(reservation.total_price)

    # Undo any points discount BEFORE inverting. The stored total is what the
    # guest pays after the discount, and full_stay_total never produced it, so
    # inverting it directly yielded a negative nightly rate and negative fees.
    # Break down the undiscounted stay, then show the discount as its own line
    # so the lines still sum to what is actually charged.
    discount = _points_discount(db, reservation.id)
    gross_total = money(stored_total + discount)

    room = db.get(Room, reservation.room_id)
    room_rate = Decimal(str(room.price_per_night)) if room is not None else Decimal("0")

    if not _is_fee_inclusive(gross_total, nights, room_rate):
        # Pre-3.2.1 booking: total_price is a bare subtotal, and the fee split
        # is simply not recoverable. Report the real charge instead of
        # fabricating fee lines (this used to invent a $55.41/night rate for a
        # stay booked at $100/night).
        bare_rate = money(gross_total / nights) if nights else Decimal("0.00")
        fees = (
            [LineItem(label="Points discount", amount=float(-discount))]
            if discount > 0
            else []
        )
        return BreakdownResponse(
            rate_per_night=float(bare_rate),
            nights=nights,
            subtotal=float(gross_total),
            fees=fees,
            tax=0.0,
            total=float(stored_total),
            fees_itemized=False,
        )

    rate, subtotal, fee_lines, tax = _breakdown_from_stored_total(
        gross_total, nights
    )

    items = [LineItem(label=label, amount=float(amt)) for label, amt in fee_lines]
    if discount > 0:
        items.append(LineItem(label="Points discount", amount=float(-discount)))

    return BreakdownResponse(
        rate_per_night=float(rate),
        nights=nights,
        subtotal=float(subtotal),
        fees=items,
        tax=float(tax),
        total=float(stored_total),  # always matches the stored charge
    )
