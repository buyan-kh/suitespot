"""US3.1, task 3.1.2 — Payment confirmation endpoint.
US7.1, task 7.1.2 — Award points on confirmation (earn_points called here).

POST /reservations/{id}/confirm
  Marks a pending reservation as confirmed once a successful charge is reported.
  The caller (front-end or webhook) supplies the amount, payment method, and the
  provider's transaction ID.  The service layer re-checks the amount so the
  charged amount always matches what the guest was shown.

Intentionally simple: this project uses a mock / sandbox payment provider, so
there is no real Stripe/Braintree SDK call here.  The front-end calls the
provider directly, gets a transaction_id back, and then POSTs it here to
finalise the booking.  Real-money integration (3.1.7) lives in a separate task.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models import User
from app.services.points import earn_points
from app.services.booking_confirmation import (
    AmountMismatch,
    Confirmation,
    DuplicatePayment,
    NotPayable,
    ReservationNotFound,
    confirm_booking,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reservations", tags=["payment"])


class ConfirmPaymentBody(BaseModel):
    amount: float = Field(..., gt=0, description="Amount charged in dollars (must match reservation total).")
    payment_method: str = Field(..., min_length=1, max_length=50, description="e.g. 'card', 'paypal'")
    transaction_id: str = Field(..., min_length=1, max_length=255, description="Provider-issued transaction ID.")


@router.post("/{reservation_id}/confirm")
def confirm_payment(
    reservation_id: str,
    body: ConfirmPaymentBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Confirm a reservation after a successful payment charge.

    - **200** — reservation is now confirmed (or was already confirmed by a
      previous identical request — idempotent on the same transaction_id).
    - **404** — reservation not found or belongs to a different user.
    - **409** — reservation is not in a payable state, amount doesn't match,
      or the transaction ID is already used by another reservation.
    - **422** — missing / invalid request body fields.
    """
    # Ownership check: look up the reservation first to verify it belongs to this user.
    # We import here to avoid a circular dependency on the models package.
    from sqlalchemy import select as _select
    from app.models.reservation import Reservation as _Reservation
    _res = db.execute(
        _select(_Reservation).where(_Reservation.id == reservation_id)
    ).scalar_one_or_none()
    if _res is None or _res.user_id != user.id:
        # Return 404 for both "not found" and "not yours" — avoids leaking existence.
        raise HTTPException(404, "Reservation not found.")

    try:
        result: Confirmation = confirm_booking(
            db,
            reservation_id=reservation_id,
            amount=body.amount,
            payment_method=body.payment_method,
            transaction_id=body.transaction_id,
        )
    except ReservationNotFound:
        raise HTTPException(404, "Reservation not found.")
    except AmountMismatch as exc:
        raise HTTPException(409, {
            "code": "amount_mismatch",
            "message": "The charged amount does not match the reservation total.",
            "expected": float(exc.expected),
            "charged": float(exc.charged),
        })
    except DuplicatePayment as exc:
        raise HTTPException(409, {"code": "duplicate_payment", "message": str(exc)})
    except NotPayable as exc:
        raise HTTPException(409, {"code": "not_payable", "message": str(exc)})

    res = result.reservation
    pay = result.payment

    # 7.1.2 — Award loyalty points on first confirmation (idempotent via
    # UniqueConstraint on reservation_id + reason; second call is a no-op).
    if not result.already_confirmed:
        try:
            # earn_points does not commit, so the caller must. Without this
            # commit the ledger row is flushed and never persisted, and the
            # guest silently earns nothing.
            #
            # These are TWO separate commits, not one transaction.
            # confirm_booking has already committed the confirmed status and
            # the payment row by the time we get here, so the points land in a
            # second transaction that can fail on its own. An earlier version
            # of this comment claimed the two were atomic; they are not, and
            # saying so hid the gap. Making them atomic means moving the award
            # inside confirm_booking, which is a wider change than this PR
            # should make unreviewed. Until then the except block below logs
            # the loss so it is at least recoverable.
            earn_points(db, reservation=res)
            db.commit()
        except Exception:
            # Points are a loyalty perk, not a payment blocker.  If the ledger
            # write fails for any reason (e.g. race condition, constraint hit),
            # the payment is still confirmed and we swallow the error.
            # Roll back first: without it the session stays in a failed
            # transaction and reading res.id below would raise.
            db.rollback()
            # Log it. confirm_booking has already committed, so a failure here
            # means the guest is silently short those points with no record
            # anywhere. This log is the only trace that they are owed.
            logger.exception(
                "Reservation %s was confirmed but awarding loyalty points "
                "failed. The guest is owed %s points.",
                res.id, res.total_price,
            )

    return {
        "reservation_id": res.id,
        "status": res.status,
        "already_confirmed": result.already_confirmed,
        "payment": {
            "transaction_id": pay.transaction_id,
            "amount": float(pay.amount),
            "payment_method": pay.payment_method,
            "paid_at": pay.paid_at.isoformat() if pay.paid_at else None,
        },
    }
