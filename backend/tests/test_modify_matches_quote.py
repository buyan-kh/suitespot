"""The price the modify form quotes (2.3.2) must be what modify (2.3.1) applies.

If the two ever disagree, the guest sees one total and gets another. Every scenario
is sent to both endpoints: they must make the same yes/no decision and, when
both say yes, agree on the new total and the price difference.

Skipped until the quote endpoint (#59) is merged, then it runs on its own.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

pytest.importorskip("app.requote.router", reason="needs the quote endpoint from #59")

from app.models import Hotel, Payment, Room, User  # noqa: E402
from app.security import issue_tokens  # noqa: E402
from app.services.booking_availability import place_hold  # noqa: E402

TODAY = datetime.now(timezone.utc).date()
D = lambda n: TODAY + timedelta(days=n)  # noqa: E731
IN, OUT = D(10), D(13)  # 3 nights x $100/night = $464.80 with fees+tax


def make_user(db, email):
    u = User(email=email, hashed_password="x", first_name="T", last_name="U")
    db.add(u)
    db.commit()
    return u


def auth(user):
    return {"Authorization": f"Bearer {issue_tokens(user.id)['access_token']}"}


def make_room(db, price=100, number="1", guests=2, active=True, available=True):
    hotel = Hotel(name=f"H{number}", address="1", city="SJ", country="US", is_active=active)
    db.add(hotel)
    db.flush()
    room = Room(hotel_id=hotel.id, room_number=number, price_per_night=price,
                max_guests=guests, is_available=available)
    db.add(room)
    db.commit()
    return room


def paid(c):
    c["booking"].status = "confirmed"
    c["db"].add(Payment(reservation_id=c["booking"].id, amount=464.80, payment_method="card", status="succeeded"))
    c["db"].commit()


def started(c):
    b = c["booking"]
    b.check_in_date, b.check_out_date, b.status = D(-1), D(2), "confirmed"
    c["db"].commit()


def with_status(status):
    def setup(c):
        c["booking"].status = status
        c["db"].commit()
        return {"num_guests": 2}
    return setup


SCENARIOS = {
    "extend a night": lambda c: {"check_out": D(14)},
    "shorten a night": lambda c: {"check_out": D(12)},
    "shift later": lambda c: {"check_in": D(20), "check_out": D(23)},
    "overlap own old dates": lambda c: {"check_in": D(11), "check_out": D(14)},
    "pricier room": lambda c: {"room_id": make_room(c["db"], 150, "2").id},
    "cheaper room": lambda c: {"room_id": make_room(c["db"], 60, "2").id},
    "room and dates": lambda c: {"room_id": make_room(c["db"], 150, "2").id, "check_in": D(30), "check_out": D(32)},
    "more guests": lambda c: {"num_guests": 2},
    "too many guests": lambda c: {"num_guests": 5},
    "zero guests": lambda c: {"num_guests": 0},
    "dates taken by someone else": lambda c: (
        place_hold(c["db"], user_id=c["other"].id, room_id=c["room"].id, check_in=D(20), check_out=D(23)),
        {"check_in": D(21), "check_out": D(24)})[1],
    "room booked by someone else": lambda c: (
        lambda r: (place_hold(c["db"], user_id=c["other"].id, room_id=r.id, check_in=IN, check_out=OUT),
                   {"room_id": r.id})[1])(make_room(c["db"], 100, "2")),
    "deactivated hotel": lambda c: {"room_id": make_room(c["db"], 100, "2", active=False).id},
    "unknown room": lambda c: {"room_id": "nope"},
    "check-out before check-in": lambda c: {"check_out": D(9)},
    "check-in in the past": lambda c: {"check_in": D(-3), "check_out": D(-1)},
    "same values": lambda c: {"check_in": IN, "check_out": OUT},
    "cancelled": with_status("cancelled"),
    "completed": with_status("completed"),
    "stay already started": lambda c: (started(c), {"check_out": D(4)})[1],
    "paid, two more nights": lambda c: (paid(c), {"check_out": D(15)})[1],
    "paid, one night less": lambda c: (paid(c), {"check_out": D(12)})[1],
    "overlaps a stay at another hotel": lambda c: (
        place_hold(c["db"], user_id=c["booking"].user_id, room_id=make_room(c["db"], 100, "9").id,
                   check_in=D(20), check_out=D(23)),
        {"check_in": D(21), "check_out": D(24)})[1],
    "empty request": lambda c: {},
    "unknown field": lambda c: {"num_guests": 2, "total_price": 1},
    "expired unpaid hold": lambda c: (
        c["booking"].__setattr__("created_at", datetime.now(timezone.utc) - timedelta(minutes=16)),
        c["db"].commit(), {"num_guests": 2})[2],
}


# Known differences, tracked until the quote endpoint is aligned (they start passing,
# and pytest reports XPASS, once Darren's quote is fixed; then drop the entry).
KNOWN_DIFFERENCES: dict[str, str] = {}
PARAMS = [
    pytest.param(name, marks=pytest.mark.xfail(reason=KNOWN_DIFFERENCES[name]))
    if name in KNOWN_DIFFERENCES else name
    for name in SCENARIOS
]


@pytest.mark.parametrize("name", PARAMS)
def test_modify_decides_and_prices_like_the_quote(client, db_session, name):
    me, other = make_user(db_session, "me@x.com"), make_user(db_session, "other@x.com")
    room = make_room(db_session, 100, "1")
    booking = place_hold(db_session, user_id=me.id, room_id=room.id, check_in=IN, check_out=OUT)
    ctx = {"db": db_session, "other": other, "room": room, "booking": booking}
    changes = SCENARIOS[name](ctx)
    body = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in changes.items()}

    quote = client.post(f"/reservations/{booking.id}/quote-change", json=body, headers=auth(me))
    modify = client.patch(f"/reservations/{booking.id}", json=body, headers=auth(me))

    assert (quote.status_code == 200) == (modify.status_code == 200), (quote.json(), modify.json())
    if modify.status_code == 200:
        assert quote.json()["proposed"]["total"] == modify.json()["total_price"]
        assert quote.json()["difference"] == modify.json()["price_change"]["difference"]


def test_quote_and_modify_agree_when_two_conflicts_apply_at_once(
    client, db_session
):
    """A request that trips BOTH conditions must get the same error from each.

    Regression test: requote checked room availability before the guest-level
    overlap, while modification checked the overlap first. A change that was
    simultaneously into a full room and overlapping a stay at another hotel
    therefore produced RoomUnavailable from the quote and OverlappingStay from
    modify -- the quote mispredicted the action it exists to preview.
    """
    me = make_user(db_session, "both@x.com")
    other = make_user(db_session, "rival@x.com")

    room = make_room(db_session, 100, "1")
    booking = place_hold(db_session, user_id=me.id, room_id=room.id,
                         check_in=IN, check_out=OUT)

    # A room at a different hotel, already full for the target dates.
    target = make_room(db_session, 100, "9")
    place_hold(db_session, user_id=other.id, room_id=target.id,
               check_in=D(20), check_out=D(23))
    # ...and the guest already holds a stay at yet another hotel on those nights.
    third = make_room(db_session, 100, "7")
    place_hold(db_session, user_id=me.id, room_id=third.id,
               check_in=D(20), check_out=D(23))

    body = {"room_id": target.id,
            "check_in": D(20).isoformat(),
            "check_out": D(23).isoformat()}

    quote = client.post(f"/reservations/{booking.id}/quote-change",
                        json=body, headers=auth(me))
    modify = client.patch(f"/reservations/{booking.id}",
                          json=body, headers=auth(me))

    assert quote.status_code == modify.status_code, (
        f"quote returned {quote.status_code}, modify returned {modify.status_code}"
    )


def test_a_pre_fee_booking_is_not_retariffed_by_moving_it(client, db_session):
    """A booking made before 3.2.1 must not pick up fees just by moving a date.

    Regression test: the reprice always used full_stay_total, so a 3-night
    $300 stay booked when no fees existed jumped to $464.80 when the guest
    moved it by one day -- $164.80 of charges they never agreed to, for a
    date change. Pre-3.2.1 bookings are grandfathered onto the bare basis.
    """
    me = make_user(db_session, "grandfathered@x.com")
    room = make_room(db_session, 100, "1")
    booking = place_hold(db_session, user_id=me.id, room_id=room.id,
                         check_in=IN, check_out=OUT)

    # Rewrite it the old way: bare subtotal, no fees.
    nights = (OUT - IN).days
    booking.total_price = Decimal(str(room.price_per_night)) * nights
    db_session.commit()
    before = Decimal(str(booking.total_price))

    body = {"check_in": (IN + timedelta(days=1)).isoformat(),
            "check_out": (OUT + timedelta(days=1)).isoformat()}

    quote = client.post(f"/reservations/{booking.id}/quote-change",
                        json=body, headers=auth(me))
    modify = client.patch(f"/reservations/{booking.id}",
                          json=body, headers=auth(me))

    assert modify.status_code == 200, modify.text
    after = Decimal(str(modify.json()["total_price"]))

    # Same number of nights at the same rate: the price must not move.
    assert after == before, (
        f"moving the booking re-tariffed it: {before} -> {after}"
    )
    # And the quote must have predicted exactly that.
    assert Decimal(str(quote.json()["proposed"]["total"])) == after
