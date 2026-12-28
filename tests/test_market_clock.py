from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from core.market_clock import MarketClock


IST = ZoneInfo("Asia/Kolkata")


def test_market_open_during_regular_session():
    clock = MarketClock()

    now = datetime(2026, 12, 23, 11, 0, tzinfo=IST)

    status = clock.get_status(now)

    assert status.state == "OPEN"
    assert status.is_open is True


def test_market_closed_after_close_time():
    clock = MarketClock()

    now = datetime(2026, 12, 23, 15, 31, tzinfo=IST)

    status = clock.get_status(now)

    assert status.state == "CLOSED"
    assert status.is_open is False


def test_market_closed_before_open():
    clock = MarketClock()

    now = datetime(2026, 12, 23, 9, 0, tzinfo=IST)

    status = clock.get_status(now)

    assert status.state == "PRE_MARKET"
    assert status.is_open is False


def test_market_open_at_opening_time():
    clock = MarketClock()

    now = datetime(2026, 12, 23, 9, 15, tzinfo=IST)

    assert clock.get_status(now).state == "OPEN"


def test_market_closed_at_closing_time():
    clock = MarketClock()

    now = datetime(2026, 12, 23, 15, 30, tzinfo=IST)

    assert clock.get_status(now).state == "CLOSED"


def test_saturday_is_closed():
    clock = MarketClock()

    now = datetime(2026, 12, 26, 11, 0, tzinfo=IST)

    assert clock.get_status(now).state == "CLOSED"


def test_sunday_is_closed():
    clock = MarketClock()

    now = datetime(2026, 12, 27, 11, 0, tzinfo=IST)

    assert clock.get_status(now).state == "CLOSED"


def test_exchange_holiday():
    clock = MarketClock(
        holidays={"2026-12-25"}
    )

    now = datetime(2026, 12, 25, 11, 0, tzinfo=IST)

    assert clock.get_status(now).state == "HOLIDAY"


def test_utc_datetime_converted_to_ist():
    clock = MarketClock()

    now = datetime(2026, 12, 23, 5, 45, tzinfo=timezone.utc)

    status = clock.get_status(now)

    assert status.state == "OPEN"
    assert "+05:30" in status.current_time


def test_session_metadata():
    clock = MarketClock()

    now = datetime(2026, 12, 23, 11, 0, tzinfo=IST)

    status = clock.get_status(now)

    assert status.timezone == "Asia/Kolkata"
    assert status.opens_at == "09:15"
    assert status.closes_at == "15:30"


def test_verified_nse_2026_holiday():
    clock = MarketClock()

    now = datetime(2026, 12, 25, 11, 0, tzinfo=IST)

    assert clock.get_status(now).state == "HOLIDAY"


def test_provisional_2027_date_does_not_close_market():
    clock = MarketClock()

    now = datetime(2027, 1, 26, 11, 0, tzinfo=IST)

    assert clock.get_status(now).state == "OPEN"


def test_manual_holiday_still_works():
    clock = MarketClock(holidays={"2026-12-24"})

    now = datetime(2026, 12, 24, 11, 0, tzinfo=IST)

    assert clock.get_status(now).state == "HOLIDAY"
