"""One place that works out what a stay costs (US3.2, task 3.2.2)"""

from decimal import ROUND_HALF_UP, Decimal

_CENT = Decimal("0.01")

# ── Fee rules (must stay in sync with breakdown.py display) ───────────────────
# (label, kind, value)
#   kind "pct"   → fraction of subtotal
#   kind "night" → flat amount per night
#   kind "stay"  → flat amount for the whole stay
_TAX_RATE = Decimal("0.12")
_FEE_RULES = [
    ("Service fee",  "pct",   Decimal("0.10")),
    ("Resort fee",   "night", Decimal("15.00")),
    ("Cleaning fee", "stay",  Decimal("40.00")),
]


class TotalMismatch(Exception):  # -> 409
    def __init__(self, expected: Decimal, displayed: Decimal):
        super().__init__(f"Displayed {displayed} but the total is {expected}.")
        self.expected = expected
        self.displayed = displayed


def money(value) -> Decimal:
    """Any number-like value as an exact amount in cents."""
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def stay_total(price_per_night, nights: int) -> Decimal:
    """Nightly subtotal only (rate × nights). Does NOT include fees or tax."""
    return money(Decimal(str(price_per_night)) * nights)


def full_stay_total(price_per_night, nights: int) -> Decimal:
    """Total amount the guest is charged: subtotal + fees + tax.

    This is what gets stored in ``Reservation.total_price`` so the breakdown
    endpoint and the payment-confirmation service always agree.

    Fee rules
    ---------
    - Service fee: 10 % of subtotal
    - Resort fee:  $15 per night
    - Cleaning fee: $40 flat per stay
    - Tax: 12 % of (subtotal + fees)
    """
    subtotal = stay_total(price_per_night, nights)

    fee_total = Decimal("0.00")
    for _label, kind, value in _FEE_RULES:
        if kind == "pct":
            fee_total += money(subtotal * value)
        elif kind == "night":
            fee_total += money(value * nights)
        else:  # stay
            fee_total += money(value)

    pre_tax = subtotal + fee_total
    tax = money(pre_tax * _TAX_RATE)
    return pre_tax + tax


def is_fee_inclusive_total(total, nights: int, room_rate) -> bool:
    """Was this total produced by full_stay_total, or is it a bare subtotal?

    Pre-3.2.1 rows store the bare nightly subtotal; since 3.2.1 they store
    subtotal + fees + tax. Nothing marks which is which, and it cannot be
    decided from the number alone -- full_stay_total maps onto a continuous
    range, so many bare subtotals are also valid fee-inclusive totals for some
    other rate. The room's own nightly rate is the external evidence that
    settles it.

    Two signals, either of which rules a total OUT:

    1. The back-calculated subtotal is <= 0. A total below the fixed fees
       (resort + cleaning, plus tax) cannot have come from full_stay_total at
       any positive rate. A points-discounted total looks like this.
    2. total / nights lands exactly on the room's nightly rate. A fee-inclusive
       total essentially never does, since it carries roughly a third again in
       fees and tax; a legacy bare total does so by definition.

    Known limit: if a room's rate later changes to exactly total/nights, a
    genuine fee-inclusive booking is reported as legacy. That degrades to
    showing the real charge without a fee split, never to a wrong number.
    """
    total = Decimal(str(total))
    if nights <= 0:
        return False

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

    pre_tax = total / (Decimal("1") + _TAX_RATE)
    subtotal = (pre_tax - night_total - flat_total) / pct_factor
    if subtotal <= 0:
        return False

    if room_rate and money(total / nights) == money(room_rate):
        return False

    return True


def verify_displayed_total(reservation, displayed_total) -> Decimal:
    """Return the reservation's total if the displayed one matches it to the cent.

    Raises TotalMismatch otherwise, carrying the real total so the screen can
    refresh itself instead of charging a different number than the guest saw.
    """
    expected = money(reservation.total_price)
    displayed = money(displayed_total)
    if displayed != expected:
        raise TotalMismatch(expected, displayed)
    return expected