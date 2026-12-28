from datetime import date


# NSE published weekday trading holidays.
# Sources:
# 2026: NSE/CMTR/71775, dated 12 December 2025
# 2027: NSE/CMTR/78111, dated 22 December 2026
#
# These are regular weekday closures.
# Weekend observances are already handled by MarketClock.
# Special sessions must be configured separately.

NSE_VERIFIED_TRADING_HOLIDAYS = {
    2026: {
        "2026-01-26": "Republic Day",
        "2026-03-03": "Holi",
        "2026-03-26": "Shri Ram Navami",
        "2026-03-31": "Shri Mahavir Jayanti",
        "2026-04-03": "Good Friday",
        "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
        "2026-05-01": "Maharashtra Day",
        "2026-05-28": "Bakri Id",
        "2026-06-26": "Muharram",
        "2026-09-14": "Ganesh Chaturthi",
        "2026-10-02": "Mahatma Gandhi Jayanti",
        "2026-10-20": "Dussehra",
        "2026-11-10": "Diwali-Balipratipada",
        "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev",
        "2026-12-25": "Christmas",
    },

}


# Provisional dates: not activated for automatic market closure.
NSE_PROVISIONAL_HOLIDAYS = {
    2027: {
        "2027-01-26": "Republic Day",
        "2027-03-10": "Id-Ul-Fitr (Ramadan Eid)",
        "2027-03-22": "Holi",
        "2027-03-26": "Good Friday",
        "2027-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
        "2027-04-15": "Shri Ram Navami",
        "2027-04-19": "Shri Mahavir Jayanti",
        "2027-05-17": "Bakri Id",
        "2027-06-16": "Muharram",
        "2027-10-29": "Diwali Laxmi Pujan",
    },
}


def get_nse_holidays(year: int) -> dict:
    """Return published weekday holidays for the requested year."""
    return {
        date.fromisoformat(day): name
        for day, name in NSE_VERIFIED_TRADING_HOLIDAYS.get(year, {}).items()
    }


def get_provisional_nse_holidays(year: int) -> dict:
    """Return provisional dates without activating market closures."""
    return {
        date.fromisoformat(day): name
        for day, name in NSE_PROVISIONAL_HOLIDAYS.get(year, {}).items()
    }


def get_calendar_data(year: int) -> dict:
    """Return verified and provisional calendar records."""
    verified = get_nse_holidays(year)
    provisional = get_provisional_nse_holidays(year)

    return {
        "year": year,
        "exchange": "NSE",
        "verified_count": len(verified),
        "provisional_count": len(provisional),
        "verified_holidays": [
            {
                "date": day.isoformat(),
                "name": name,
                "status": "VERIFIED",
            }
            for day, name in sorted(verified.items())
        ],
        "provisional_holidays": [
            {
                "date": day.isoformat(),
                "name": name,
                "status": "PROVISIONAL",
            }
            for day, name in sorted(provisional.items())
        ],
    }
