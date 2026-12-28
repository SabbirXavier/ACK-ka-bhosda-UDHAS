"""Read-only historical spot and option price analysis V2."""

import math
import re
import re
from datetime import datetime, time
from zoneinfo import ZoneInfo

from database.db import get_connection


IST = ZoneInfo("Asia/Kolkata")


class HistoricalPriceEngineError(ValueError):
    """Invalid historical price analysis input."""


class HistoricalPriceEngine:

    SUPPORTED_INTERVALS = {
        "1min": 60,
        "3min": 180,
        "5min": 300,
        "10min": 600,
        "15min": 900,
        "30min": 1800,
        "60min": 3600,
    }

    def __init__(self, connection_provider=None):
        self.connection_provider = connection_provider or get_connection

    @staticmethod
    def _parse_timestamp(value):
        try:
            result = datetime.fromisoformat(value)
            if result.tzinfo is None:
                return None
            return result.astimezone(IST)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _valid_number(value):
        if isinstance(value, bool):
            return False
        if not isinstance(value, (int, float)):
            return False
        return math.isfinite(value)

    @staticmethod
    def _extract_strike(symbol):
        if not isinstance(symbol, str):
            return None

        match = re.fullmatch(
            r"NIFTY\d{2}[A-Z]{3}(\d+)(CE|PE)",
            symbol,
        )

        if match is None:
            return None

        return int(match.group(1))

    @staticmethod
    def _premium_response(ce, pe):
        if ce is None or pe is None:
            return "INACTIVE_OR_INCOMPLETE"

        if ce["zero_volume"] or pe["zero_volume"]:
            return "INACTIVE_OR_INCOMPLETE"

        ce_change = ce["change"]
        pe_change = pe["change"]

        if ce_change > 0 and pe_change < 0:
            return "CE_UP_PE_DOWN"

        if ce_change < 0 and pe_change > 0:
            return "CE_DOWN_PE_UP"

        if ce_change > 0 and pe_change > 0:
            return "BOTH_UP"

        if ce_change < 0 and pe_change < 0:
            return "BOTH_DOWN"

        if ce_change == 0 and pe_change == 0:
            return "BOTH_FLAT"

        return "MIXED"

    @staticmethod
    def _moneyness(option_type, strike, spot):
        if option_type == "CE":
            if strike < spot:
                return "ITM"
            if strike > spot:
                return "OTM"
            return "ATM"

        if option_type == "PE":
            if strike > spot:
                return "ITM"
            if strike < spot:
                return "OTM"
            return "ATM"

        return "UNKNOWN"

    @staticmethod
    def _percentage(current, previous):
        if previous is None or previous == 0:
            return None
        return round((current - previous) / previous * 100, 4)

    @staticmethod
    def _regular_session(timestamp):
        return time(9, 15) <= timestamp.time().replace(tzinfo=None) < time(15, 30)

    @classmethod
    def _valid_candle(cls, row, option=False):
        price_fields = ("open", "high", "low", "close")

        for field in price_fields:
            if not cls._valid_number(row.get(field)):
                return False

        if not cls._valid_number(row.get("volume")):
            return False

        if any(row[field] < 0 for field in price_fields):
            return False

        if row["high"] < max(row["open"], row["close"], row["low"]):
            return False

        if row["low"] > min(row["open"], row["close"], row["high"]):
            return False

        if row["volume"] < 0:
            return False

        return True

    def load_spot_candles(self, trade_date, interval="1min"):
        with self.connection_provider() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM historical_spot_candles
                WHERE trade_date = ?
                  AND symbol = 'Nifty 50'
                  AND interval = ?
                ORDER BY candle_timestamp ASC
                """,
                (trade_date, interval),
            ).fetchall()

        result = []

        for row in rows:
            item = dict(row)
            timestamp = self._parse_timestamp(item["candle_timestamp"])

            if timestamp is None or not self._regular_session(timestamp):
                continue

            if not self._valid_candle(item):
                continue

            result.append(item)

        return result

    def load_option_candles(self, trade_date, interval="1min"):
        with self.connection_provider() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM historical_option_candles
                WHERE trade_date = ?
                  AND interval = ?
                  AND session_class = 'REGULAR_SESSION'
                ORDER BY candle_timestamp ASC
                """,
                (trade_date, interval),
            ).fetchall()

        result = []

        for row in rows:
            item = dict(row)
            timestamp = self._parse_timestamp(item["candle_timestamp"])

            if timestamp is None or not self._regular_session(timestamp):
                continue

            if not self._valid_candle(item, option=True):
                continue

            result.append(item)

        return result

    def build_price_response_report(self, trade_date, interval="1min"):
        if not isinstance(trade_date, str):
            raise HistoricalPriceEngineError("Trade date must be a string.")

        try:
            parsed_date = datetime.strptime(trade_date, "%Y-%m-%d")
            if parsed_date.strftime("%Y-%m-%d") != trade_date:
                raise ValueError
        except ValueError as exc:
            raise HistoricalPriceEngineError("Invalid trade date.") from exc

        if interval not in self.SUPPORTED_INTERVALS:
            raise HistoricalPriceEngineError("Unsupported candle interval.")

        interval_seconds = self.SUPPORTED_INTERVALS[interval]

        spot = self.load_spot_candles(trade_date, interval)
        options = self.load_option_candles(trade_date, interval)

        if not spot:
            return {
                "status": "INSUFFICIENT_DATA",
                "reason": "No valid regular-session spot candles.",
                "trade_date": trade_date,
                "interval": interval,
                "spot_candles": 0,
                "option_contracts": 0,
                "spot_returns": [],
                "CE": {
                    "contracts": 0,
                    "aligned_changes": 0,
                    "zero_volume_observations": 0,
                    "active_volume_observations": 0,
                },
                "PE": {
                    "contracts": 0,
                    "aligned_changes": 0,
                    "zero_volume_observations": 0,
                    "active_volume_observations": 0,
                },
                "oi_status": "OI_UNAVAILABLE",
                "contracts": [],
            }

        spot_map = {
            row["candle_timestamp"]: row
            for row in spot
        }

        spot_returns = []
        spot_gap_count = 0

        for previous, current in zip(spot, spot[1:]):
            previous_time = self._parse_timestamp(previous["candle_timestamp"])
            current_time = self._parse_timestamp(current["candle_timestamp"])

            elapsed = (current_time - previous_time).total_seconds()

            if elapsed != interval_seconds:
                spot_gap_count += 1
                continue

            previous_close = previous["close"]
            current_close = current["close"]

            spot_returns.append({
                "timestamp": current["candle_timestamp"],
                "previous_close": previous_close,
                "current_close": current_close,
                "change": round(current_close - previous_close, 4),
                "change_pct": self._percentage(
                    current_close, previous_close
                ),
            })

        option_groups = {}

        for row in options:
            key = (
                row["instrument_token"],
                row["trading_symbol"],
                row["option_type"],
                row["expiry"],
            )
            option_groups.setdefault(key, []).append(row)

        contract_reports = []

        for key, candles in option_groups.items():
            token, symbol, option_type, expiry = key
            strike = self._extract_strike(symbol)

            candles.sort(key=lambda row: row["candle_timestamp"])

            aligned = []
            gap_count = 0
            missing_spot_count = 0

            for previous, current in zip(candles, candles[1:]):
                previous_timestamp = previous["candle_timestamp"]
                current_timestamp = current["candle_timestamp"]

                previous_time = self._parse_timestamp(previous_timestamp)
                current_time = self._parse_timestamp(current_timestamp)

                elapsed = (current_time - previous_time).total_seconds()

                if elapsed != interval_seconds:
                    gap_count += 1
                    continue

                previous_spot = spot_map.get(previous_timestamp)
                current_spot = spot_map.get(current_timestamp)

                if previous_spot is None or current_spot is None:
                    missing_spot_count += 1
                    continue

                previous_close = previous["close"]
                current_close = current["close"]
                volume = current["volume"]

                zero_volume = volume == 0
                unchanged_price = current_close == previous_close

                aligned.append({
                    "timestamp": current_timestamp,
                    "spot_close": current_spot["close"],
                    "spot_change": round(
                        current_spot["close"] - previous_spot["close"], 4
                    ),
                    "spot_change_pct": self._percentage(
                        current_spot["close"], previous_spot["close"]
                    ),
                    "option_previous_close": previous_close,
                    "option_close": current_close,
                    "option_change": round(
                        current_close - previous_close, 4
                    ),
                    "option_change_pct": self._percentage(
                        current_close, previous_close
                    ),
                    "volume": volume,
                    "zero_volume": zero_volume,
                    "unchanged_price": unchanged_price,
                    "active_price_observation": not zero_volume,
                })

            active = [
                item for item in aligned
                if not item["zero_volume"]
            ]

            zero_volume_count = sum(
                item["zero_volume"] for item in aligned
            )

            unchanged_count = sum(
                item["unchanged_price"] for item in aligned
            )

            active_price_changes = sum(
                not item["zero_volume"]
                and item["option_change"] != 0
                for item in aligned
            )

            contract_reports.append({
                "instrument_token": token,
                "symbol": symbol,
                "option_type": option_type,
                "expiry": expiry,
                "strike": strike,
                "candles": len(candles),
                "aligned_changes": len(aligned),
                "timestamp_gap_count": gap_count,
                "missing_spot_count": missing_spot_count,
                "zero_volume_candles": zero_volume_count,
                "unchanged_price_observations": unchanged_count,
                "active_volume_observations": len(active),
                "active_price_change_observations": active_price_changes,
                "aligned_data": aligned,
            })

        side_summary = {}

        for option_type in ("CE", "PE"):
            selected = [
                item for item in contract_reports
                if item["option_type"] == option_type
            ]

            side_summary[option_type] = {
                "contracts": len(selected),
                "aligned_changes": sum(
                    item["aligned_changes"] for item in selected
                ),
                "timestamp_gap_count": sum(
                    item["timestamp_gap_count"] for item in selected
                ),
                "missing_spot_count": sum(
                    item["missing_spot_count"] for item in selected
                ),
                "zero_volume_observations": sum(
                    item["zero_volume_candles"] for item in selected
                ),
                "active_volume_observations": sum(
                    item["active_volume_observations"] for item in selected
                ),
                "active_price_change_observations": sum(
                    item["active_price_change_observations"]
                    for item in selected
                ),
            }

        available_strikes = sorted({
            item["strike"]
            for item in contract_reports
            if item["strike"] is not None
        })

        observations_by_timestamp = {}

        for contract in contract_reports:
            strike = contract["strike"]
            if strike is None:
                continue

            side = contract["option_type"]

            for observation in contract["aligned_data"]:
                timestamp = observation["timestamp"]
                observations_by_timestamp.setdefault(
                    timestamp, {}
                ).setdefault(strike, {})[side] = {
                    "change": observation["option_change"],
                    "change_pct": observation["option_change_pct"],
                    "close": observation["option_close"],
                    "volume": observation["volume"],
                    "zero_volume": observation["zero_volume"],
                    "unchanged_price": observation["unchanged_price"],
                }

        atm_observations = []
        missing_atm_pairs = 0

        for timestamp in sorted(observations_by_timestamp):
            strike_data = observations_by_timestamp[timestamp]

            spot_row = spot_map.get(timestamp)
            if spot_row is None or not available_strikes:
                continue

            spot_price = spot_row["close"]

            atm_strike = min(
                available_strikes,
                key=lambda strike: (abs(strike - spot_price), strike),
            )

            pair = strike_data.get(atm_strike, {})
            ce = pair.get("CE")
            pe = pair.get("PE")

            if ce is None or pe is None:
                missing_atm_pairs += 1
                continue

            atm_observations.append({
                "timestamp": timestamp,
                "spot": spot_price,
                "atm_strike": atm_strike,
                "distance_from_spot": round(
                    atm_strike - spot_price, 4
                ),
                "ce": ce,
                "pe": pe,
                "ce_moneyness": self._moneyness(
                    "CE", atm_strike, spot_price
                ),
                "pe_moneyness": self._moneyness(
                    "PE", atm_strike, spot_price
                ),
            })

        nearby_observations = []
        nearby_missing_pairs = 0

        spot_return_map = {
            item["timestamp"]: item
            for item in spot_returns
        }

        for timestamp in sorted(observations_by_timestamp):
            strike_data = observations_by_timestamp[timestamp]
            spot_row = spot_map.get(timestamp)

            if spot_row is None or not available_strikes:
                continue

            spot_price = spot_row["close"]

            atm_strike = min(
                available_strikes,
                key=lambda strike: (abs(strike - spot_price), strike),
            )

            atm_index = available_strikes.index(atm_strike)
            strike_window = []

            for offset in range(-2, 3):
                index = atm_index + offset

                if index < 0 or index >= len(available_strikes):
                    continue

                strike = available_strikes[index]
                pair = strike_data.get(strike, {})
                ce = pair.get("CE")
                pe = pair.get("PE")

                if ce is None or pe is None:
                    nearby_missing_pairs += 1

                strike_window.append({
                    "position": offset,
                    "strike": strike,
                    "distance_from_spot": round(
                        strike - spot_price, 4
                    ),
                    "ce_moneyness": self._moneyness(
                        "CE", strike, spot_price
                    ),
                    "pe_moneyness": self._moneyness(
                        "PE", strike, spot_price
                    ),
                    "ce": ce,
                    "pe": pe,
                    "pair_available": ce is not None and pe is not None,
                    "premium_response": self._premium_response(ce, pe),
                })

            spot_return = spot_return_map.get(timestamp)

            if spot_return is None:
                spot_change = None
                spot_change_pct = None
                spot_direction = "UNAVAILABLE"
            else:
                spot_change = spot_return["change"]
                spot_change_pct = spot_return["change_pct"]

                if spot_change > 0:
                    spot_direction = "UP"
                elif spot_change < 0:
                    spot_direction = "DOWN"
                else:
                    spot_direction = "FLAT"

            combined = {
                "active_pairs": 0,
                "inactive_pairs": 0,
                "ce_up": 0,
                "ce_down": 0,
                "ce_flat": 0,
                "pe_up": 0,
                "pe_down": 0,
                "pe_flat": 0,
                "ce_up_pe_down": 0,
                "ce_down_pe_up": 0,
                "both_up": 0,
                "both_down": 0,
                "both_flat": 0,
                "mixed": 0,
            }

            for strike_item in strike_window:
                ce = strike_item["ce"]
                pe = strike_item["pe"]

                if ce is None or pe is None:
                    combined["inactive_pairs"] += 1
                    continue

                if ce["zero_volume"] or pe["zero_volume"]:
                    combined["inactive_pairs"] += 1
                    continue

                combined["active_pairs"] += 1

                if ce["change"] > 0:
                    combined["ce_up"] += 1
                elif ce["change"] < 0:
                    combined["ce_down"] += 1
                else:
                    combined["ce_flat"] += 1

                if pe["change"] > 0:
                    combined["pe_up"] += 1
                elif pe["change"] < 0:
                    combined["pe_down"] += 1
                else:
                    combined["pe_flat"] += 1

                response = strike_item["premium_response"]

                response_key = {
                    "CE_UP_PE_DOWN": "ce_up_pe_down",
                    "CE_DOWN_PE_UP": "ce_down_pe_up",
                    "BOTH_UP": "both_up",
                    "BOTH_DOWN": "both_down",
                    "BOTH_FLAT": "both_flat",
                    "MIXED": "mixed",
                }.get(response)

                if response_key is not None:
                    combined[response_key] += 1

            nearby_observations.append({
                "timestamp": timestamp,
                "spot": spot_price,
                "spot_change": spot_change,
                "spot_change_pct": spot_change_pct,
                "spot_direction": spot_direction,
                "atm_strike": atm_strike,
                "strikes": strike_window,
                "combined_ce_pe": combined,
            })

        return {
            "status": "OK",
            "trade_date": trade_date,
            "interval": interval,
            "spot_candles": len(spot),
            "spot_timestamp_gap_count": spot_gap_count,
            "option_contracts": len(contract_reports),
            "available_strikes": available_strikes,
            "atm_observation_count": len(atm_observations),
            "missing_atm_pairs": missing_atm_pairs,
            "atm_observations": atm_observations,
            "nearby_observation_count": len(nearby_observations),
            "nearby_missing_pairs": nearby_missing_pairs,
            "nearby_observations": nearby_observations,
            "spot_returns": spot_returns,
            "CE": side_summary["CE"],
            "PE": side_summary["PE"],
            "oi_status": "OI_UNAVAILABLE",
            "oi_reason": "Historical provider candles did not return OI.",
            "volume_unit_status": "NOT_VERIFIED",
            "contracts": contract_reports,
        }

    def build_premium_persistence_report(self, price_report):
        """Measure consecutive premium-response persistence."""
        if not isinstance(price_report, dict):
            raise HistoricalPriceEngineError("price_report must be a dictionary.")

        interval = price_report.get("interval")
        if interval not in self.SUPPORTED_INTERVALS:
            raise HistoricalPriceEngineError("Unsupported report interval.")

        observations = price_report.get("nearby_observations")
        if not isinstance(observations, list):
            raise HistoricalPriceEngineError("nearby_observations must be a list.")

        categories = (
            "ce_up_pe_down",
            "ce_down_pe_up",
            "both_up",
            "both_down",
            "both_flat",
            "mixed",
        )

        interval_seconds = self.SUPPORTED_INTERVALS[interval]
        interval_minutes = interval_seconds / 60

        streaks = []
        current_category = None
        current_length = 0
        previous_timestamp = None
        timestamp_gap_breaks = 0
        inactive_breaks = 0
        active_observations = 0
        inactive_observations = 0
        tied_observations = 0

        def close_streak():
            nonlocal current_category, current_length
            if current_category is not None and current_length:
                streaks.append({
                    "category": current_category,
                    "observations": current_length,
                    "duration_minutes": current_length * interval_minutes,
                })
            current_category = None
            current_length = 0

        ordered = []
        for item in observations:
            if not isinstance(item, dict):
                raise HistoricalPriceEngineError("Invalid observation record.")

            timestamp = self._parse_timestamp(item.get("timestamp"))
            if timestamp is None:
                raise HistoricalPriceEngineError("Invalid observation timestamp.")

            ordered.append((timestamp, item))

        ordered.sort(key=lambda entry: entry[0])

        for timestamp, item in ordered:
            if previous_timestamp is not None:
                elapsed = (timestamp - previous_timestamp).total_seconds()
                if elapsed != interval_seconds:
                    close_streak()
                    timestamp_gap_breaks += 1

            previous_timestamp = timestamp
            combined = item.get("combined_ce_pe")

            if not isinstance(combined, dict):
                raise HistoricalPriceEngineError("Missing combined CE/PE summary.")

            active = combined.get("active_pairs", 0)
            inactive = combined.get("inactive_pairs", 0)

            if not isinstance(active, int) or not isinstance(inactive, int):
                raise HistoricalPriceEngineError("Invalid active/inactive pair counts.")

            if active < 0 or inactive < 0:
                raise HistoricalPriceEngineError("Negative pair count.")

            if active == 0:
                close_streak()
                inactive_observations += 1
                inactive_breaks += 1
                continue

            counts = {}
            for category in categories:
                value = combined.get(category, 0)
                if not isinstance(value, int) or value < 0:
                    raise HistoricalPriceEngineError(
                        "Invalid premium-response category count."
                    )
                counts[category] = value

            if sum(counts.values()) != active:
                raise HistoricalPriceEngineError(
                    "Premium-response counts do not reconcile with active_pairs."
                )

            active_observations += 1
            maximum = max(counts.values())
            leaders = [
                category for category in categories
                if counts[category] == maximum
            ]

            if len(leaders) == 1:
                category = leaders[0].upper()
            else:
                category = "TIED"
                tied_observations += 1

            if category == current_category:
                current_length += 1
            else:
                close_streak()
                current_category = category
                current_length = 1

        close_streak()

        summary_categories = [category.upper() for category in categories]
        summary_categories.append("TIED")

        summary = {}
        for category in summary_categories:
            durations = [
                streak["duration_minutes"]
                for streak in streaks
                if streak["category"] == category
            ]
            lengths = sorted(durations)
            count = len(lengths)

            if count:
                middle = count // 2
                median = (
                    lengths[middle]
                    if count % 2
                    else (lengths[middle - 1] + lengths[middle]) / 2
                )
            else:
                median = 0

            summary[category] = {
                "streak_count": count,
                "total_observations": sum(
                    streak["observations"]
                    for streak in streaks
                    if streak["category"] == category
                ),
                "average_duration_minutes": (
                    sum(lengths) / count if count else 0
                ),
                "median_duration_minutes": median,
                "maximum_duration_minutes": max(lengths) if lengths else 0,
                "streaks_2plus_minutes": sum(
                    duration >= 2 for duration in lengths
                ),
                "streaks_3plus_minutes": sum(
                    duration >= 3 for duration in lengths
                ),
                "streaks_5plus_minutes": sum(
                    duration >= 5 for duration in lengths
                ),
            }

        return {
            "status": "OK",
            "trade_date": price_report.get("trade_date"),
            "interval": interval,
            "active_observations": active_observations,
            "inactive_observations": inactive_observations,
            "tied_observations": tied_observations,
            "timestamp_gap_breaks": timestamp_gap_breaks,
            "inactive_breaks": inactive_breaks,
            "total_streaks": len(streaks),
            "summary": summary,
            "streak_details": streaks,
            "oi_status": price_report.get("oi_status", "OI_UNAVAILABLE"),
        }
