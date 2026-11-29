"""backfill reservation totals to fee-inclusive (US3.2, task 3.2.1)

Revision ID: b7c1e05a92f4
Revises: 9d3f6b2e8a41
Create Date: 2026-11-29 03:55:00.000000

Why this exists
---------------
Task 3.2.1 changed what ``Reservation.total_price`` means.  It used to hold the
bare nightly subtotal (rate x nights).  It now holds the full amount the guest
is charged: subtotal + 10% service + $15/night resort + $40 cleaning + 12% tax.

Rows written before that change still hold the bare subtotal.  Nothing in the
booking code re-reads them, so they sit there looking fine until a guest
modifies the booking: ``modification.py`` reprices with ``full_stay_total`` and
the guest is suddenly billed the fee difference they were never shown.  On a
3-night $300 stay that is about $164.80 of surprise charges for moving the
booking by one day.

How a legacy row is identified
------------------------------
NOT by inspecting the number.  ``full_stay_total`` maps onto a continuous range,
so plenty of bare subtotals are also valid fee-inclusive totals for some other
rate -- a round-trip test misidentifies them (measured: 4 of 8 sample legacy
totals test as fee-inclusive).  Any such heuristic would double-charge fees on
rows that were already correct.

The reliable discriminator is time, not arithmetic: the fee-inclusive code ships
*with* this migration, so every row present when it runs was written by the old
code and is legacy by definition.  Alembic's version table ensures it runs once.

The rate is taken from each booking's own stored total (total / nights), not
from the room's current ``price_per_night``, so a booking keeps the rate it was
locked in at even if the room has been repriced since.

Reversible: ``downgrade`` applies the exact inverse.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7c1e05a92f4'
down_revision: Union[str, None] = '9d3f6b2e8a41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None

# Fee rules duplicated here on purpose: a migration must keep working even after
# app.services.pricing changes, so it never imports from the app.
_CENT = Decimal("0.01")
_TAX_RATE = Decimal("0.12")
_SERVICE_PCT = Decimal("0.10")
_RESORT_PER_NIGHT = Decimal("15.00")
_CLEANING_FLAT = Decimal("40.00")


def _money(value) -> Decimal:
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def _full_stay_total(rate: Decimal, nights: int) -> Decimal:
    """Mirror of app.services.pricing.full_stay_total at the time of writing."""
    subtotal = _money(rate * nights)
    fees = (
        _money(subtotal * _SERVICE_PCT)
        + _money(_RESORT_PER_NIGHT * nights)
        + _money(_CLEANING_FLAT)
    )
    return _money((subtotal + fees) * (Decimal("1") + _TAX_RATE))


def _bare_subtotal(total: Decimal, nights: int) -> Decimal:
    """Exact inverse of _full_stay_total: recover rate x nights from a total."""
    pre_tax = Decimal(total) / (Decimal("1") + _TAX_RATE)
    subtotal = (
        pre_tax - _RESORT_PER_NIGHT * nights - _CLEANING_FLAT
    ) / (Decimal("1") + _SERVICE_PCT)
    return _money(subtotal)


def _rows(conn):
    return conn.execute(
        sa.text(
            "SELECT id, total_price, check_in_date, check_out_date "
            "FROM reservations"
        )
    ).fetchall()


def _nights(check_in, check_out) -> int:
    # SQLite hands back strings; Postgres hands back dates.
    if isinstance(check_in, str):
        check_in = sa.Date().python_type.fromisoformat(check_in[:10])
    if isinstance(check_out, str):
        check_out = sa.Date().python_type.fromisoformat(check_out[:10])
    return (check_out - check_in).days


def upgrade() -> None:
    conn = op.get_bind()
    for row in _rows(conn):
        nights = _nights(row.check_in_date, row.check_out_date)
        if nights <= 0 or row.total_price is None:
            continue
        rate = Decimal(str(row.total_price)) / nights
        new_total = _full_stay_total(rate, nights)
        conn.execute(
            sa.text("UPDATE reservations SET total_price = :t WHERE id = :i"),
            {"t": str(new_total), "i": row.id},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for row in _rows(conn):
        nights = _nights(row.check_in_date, row.check_out_date)
        if nights <= 0 or row.total_price is None:
            continue
        old_total = _bare_subtotal(Decimal(str(row.total_price)), nights)
        conn.execute(
            sa.text("UPDATE reservations SET total_price = :t WHERE id = :i"),
            {"t": str(old_total), "i": row.id},
        )
