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
from app.models import Reservation, User
from app.services.pricing import _FEE_RULES, _TAX_RATE, money, stay_total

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


def _breakdown_from_stored_total(
    stored_total: Decimal, nights: int
) -> tuple[Decimal, list[tuple[str, Decimal]], Decimal]:
    """Back-calculate rate_per_night and fee lines from the stored total_price.

    Because total_price was computed from the rate that was locked in at
    booking time, this always agrees with what the guest was charged — even
    if the room's nightly rate has changed since.

    Returns (rate_per_night, fee_lines[(label, amount)], tax).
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

    subtotal = ((pre_tax - night_total - flat_total) / pct_factor).quantize(
        Decimal("0.0001")
    )
    rate = money(subtotal / nights) if nights else Decimal("0.00")

    # Now build fee lines from the derived rate (matches what was stored).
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
    tax = money((subtotal + fee_total) * _TAX_RATE)
    return rate, fee_lines, tax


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

    rate, fee_lines, tax = _breakdown_from_stored_total(stored_total, nights)
    subtotal = stay_total(rate, nights)

    return BreakdownResponse(
        rate_per_night=float(rate),
        nights=nights,
        subtotal=float(subtotal),
        fees=[LineItem(label=label, amount=float(amt)) for label, amt in fee_lines],
        tax=float(tax),
        total=float(stored_total),  # always matches the stored charge
    )
