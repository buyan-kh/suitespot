from datetime import date
from decimal import Decimal

import pytest

from app.models import Hotel, PointsLedger, Reservation, Room, User
from app.security import issue_tokens
from app.services.booking_confirmation import confirm_booking
from app.services.redemption import apply_redemption


@pytest.fixture
def user(db_session):
    value = User(
        email="checkout-redemption@example.com",
        hashed_password="x",
        first_name="Checkout",
        last_name="Redemption",
    )
    db_session.add(value)
    db_session.commit()
    return value


@pytest.fixture
def room(db_session):
    hotel = Hotel(name="Checkout Hotel", address="1 Main", city="San Jose", country="US")
    db_session.add(hotel)
    db_session.flush()
    value = Room(
        hotel_id=hotel.id,
        room_number="101",
        price_per_night=100,
        max_guests=2,
    )
    db_session.add(value)
    db_session.commit()
    return value


def reservation_with_points(db_session, user, room, *, total=200, points=1000):
    reservation = Reservation(
        user_id=user.id,
        room_id=room.id,
        check_in_date=date(2030, 1, 1),
        check_out_date=date(2030, 1, 3),
        num_guests=1,
        total_price=total,
        status="pending",
    )
    db_session.add(reservation)
    db_session.flush()
    db_session.add(
        PointsLedger(
            user_id=user.id,
            reservation_id=reservation.id,
            delta=points,
            reason="stay_earned",
        )
    )
    db_session.commit()
    return reservation


def auth(user):
    return {"Authorization": f"Bearer {issue_tokens(user.id)['access_token']}"}


def test_partial_redemption_changes_the_amount_that_can_be_charged(
    db_session, user, room
):
    reservation = reservation_with_points(db_session, user, room)

    quote = apply_redemption(
        db_session,
        user_id=user.id,
        reservation=reservation,
        points_requested=1000,
    )
    confirmation = confirm_booking(
        db_session,
        reservation_id=reservation.id,
        amount=quote.new_total,
        payment_method="card",
        transaction_id="redemption-partial",
    )

    assert quote.new_total == Decimal("190.00")
    assert confirmation.reservation.status == "confirmed"
    assert Decimal(str(confirmation.payment.amount)) == Decimal("190.00")


def test_full_redemption_can_confirm_a_zero_dollar_checkout(
    client, db_session, user, room
):
    reservation = reservation_with_points(
        db_session, user, room, total=10, points=5000
    )
    apply_redemption(
        db_session,
        user_id=user.id,
        reservation=reservation,
        points_requested=5000,
    )

    response = client.post(
        f"/reservations/{reservation.id}/confirm",
        json={
            "amount": 0,
            "payment_method": "points",
            "transaction_id": "redemption-free",
        },
        headers=auth(user),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "confirmed"
    assert response.json()["payment"]["amount"] == 0.0
