from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo

from core.exchange_calendar import get_nse_holidays


IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class MarketSession:
    state: str
    is_open: bool
    current_time: str
    trading_date: str
    timezone: str
    opens_at: str
    closes_at: str


class MarketClock:

    def __init__(
        self,
        holidays=None,
        open_time=time(9, 15),
        close_time=time(15, 30),
    ):
        supplied_holidays = {
            datetime.fromisoformat(day).date()
            if isinstance(day, str) else day
            for day in (holidays or [])
        }
        self.holidays = supplied_holidays
        self.open_time = open_time
        self.close_time = close_time

    def get_status(self, now=None):

        current = now or datetime.now(IST)

        if current.tzinfo is None:
            current = current.replace(tzinfo=IST)
        else:
            current = current.astimezone(IST)

        today = current.date()

        annual_holidays = get_nse_holidays(today.year)

        if today in annual_holidays or today in self.holidays:
            state = "HOLIDAY"

        elif today.weekday() >= 5:
            state = "CLOSED"

        elif current.time() < self.open_time:
            state = "PRE_MARKET"

        elif current.time() < self.close_time:
            state = "OPEN"

        else:
            state = "CLOSED"

        return MarketSession(
            state=state,
            is_open=(state == "OPEN"),
            current_time=current.isoformat(),
            trading_date=today.isoformat(),
            timezone="Asia/Kolkata",
            opens_at=self.open_time.strftime("%H:%M"),
            closes_at=self.close_time.strftime("%H:%M"),
        )
