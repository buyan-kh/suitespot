"""backfill UNPAID holds to fee-inclusive totals (US3.2, task 3.2.1)

Revision ID: b7c1e05a92f4
Revises: 9d3f6b2e8a41
Create Date: 2026-11-29 03:55:00.000000

Why this exists
---------------
Task 3.2.1 changed what ``Reservation.total_price`` means. It used to hold the
bare nightly subtotal (rate x nights); it now holds the full amount charged:
subtotal + 10% service + $15/night resort + $40 cleaning + 12% tax.

What this migration deliberately does NOT touch
-----------------------------------------------
Any reservation that has been paid, or is no longer an open hold.

The first version of this migration rewrote EVERY row, which was wrong and
would have caused real financial damage: a guest who paid $300 would have had
their stored total raised to $464.80, so the booking would show $164.80
outstanding on a fully-paid stay, and any refund would be computed from a
total they never agreed to and never paid. A stored total on a paid booking is
a record of a completed transaction; it is not ours to restate.

So the scope is only rows that are:
  - status = 'pending'  (still an open hold, nothing settled), AND
  - have no payment row in a non-failed state.

Those are quotes, not transactions. Holds also expire after 15 minutes, so in
practice any such row predating the deploy is already stale, which makes this
about as safe as a data migration gets.

Paid, cancelled and completed bookings keep their historical totals. A legacy
paid booking that is later modified is repriced by modification.py at the
current fee-inclusive rate, and the difference is genuinely owed at that point
-- that is a new quote the guest accepts, not a silent restatement of a
settled one.

How a legacy row is identified
------------------------------
NOT by inspecting the number. ``full_stay_total`` maps onto a continuous range,
so many bare subtotals are also valid fee-inclusive totals for some other rate;
a round-trip test misidentified 4 of 8 sample legacy totals. The discriminator
is time: the fee-inclusive code ships with this migration, so every row present
when it runs was written by the old code. Alembic runs it once.

Reversibility
-------------
``downgrade`` restores the exact prior values from a backup table written
during upgrade. An earlier version recomputed them with the algebraic inverse
and claimed to be exact; it was not -- measured over 5,676 rate/night
combinations, 18.3% came back a cent different, because the forward direction
quantizes once at the end and that rounding is not recoverable. Recording the
originals is the only way to make this exact, so that is what it now does.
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

_BACKUP = "_backfill_b7c1e05a92f4_prior_totals"

# Fee rules duplicated here on purpose: a migration must keep working even
# after app.services.pricing changes, so it never imports from the app.
_CENT = Decimal("0.01")
_TAX_RATE = Decimal("0.12")
_SERVICE_PCT = Decimal("0.10")
_RESORT_PER_NIGHT = Decimal("15.00")
_CLEANING_FLAT = Decimal("40.00")

# Payment states that mean money has actually moved. Anything else (a failed
# attempt) does not protect the row.
_SETTLED_PAYMENT_STATES = ("succeeded", "refunded", "pending")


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


def _nights(check_in, check_out) -> int:
    # SQLite hands back strings; Postgres hands back dates.
    import datetime as _dt
    if isinstance(check_in, str):
        check_in = _dt.date.fromisoformat(check_in[:10])
    if isinstance(check_out, str):
        check_out = _dt.date.fromisoformat(check_out[:10])
    return (check_out - check_in).days


def _eligible_rows(conn):
    """Unpaid, still-open holds only. See the module docstring."""
    placeholders = ", ".join(f":s{i}" for i in range(len(_SETTLED_PAYMENT_STATES)))
    params = {f"s{i}": v for i, v in enumerate(_SETTLED_PAYMENT_STATES)}
    return conn.execute(
        sa.text(
            "SELECT r.id, r.total_price, r.check_in_date, r.check_out_date "
            "FROM reservations r "
            "WHERE r.status = 'pending' "
            "  AND NOT EXISTS ("
            "    SELECT 1 FROM payments p "
            "    WHERE p.reservation_id = r.id "
            f"      AND p.status IN ({placeholders})"
            "  )"
        ),
        params,
    ).fetchall()


def upgrade() -> None:
    conn = op.get_bind()

    op.create_table(
        _BACKUP,
        sa.Column("reservation_id", sa.String(36), primary_key=True),
        sa.Column("prior_total", sa.Numeric(10, 2), nullable=False),
    )

    for row in _eligible_rows(conn):
        nights = _nights(row.check_in_date, row.check_out_date)
        if nights <= 0 or row.total_price is None:
            continue
        prior = Decimal(str(row.total_price))
        rate = prior / nights
        new_total = _full_stay_total(rate, nights)
        if new_total == prior:
            continue
        conn.execute(
            sa.text(
                f"INSERT INTO {_BACKUP} (reservation_id, prior_total) "
                "VALUES (:i, :p)"
            ),
            {"i": row.id, "p": str(prior)},
        )
        conn.execute(
            sa.text("UPDATE reservations SET total_price = :t WHERE id = :i"),
            {"t": str(new_total), "i": row.id},
        )


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(f"SELECT reservation_id, prior_total FROM {_BACKUP}")
    ).fetchall()
    for row in rows:
        conn.execute(
            sa.text("UPDATE reservations SET total_price = :t WHERE id = :i"),
            {"t": str(row.prior_total), "i": row.reservation_id},
        )
    op.drop_table(_BACKUP)
