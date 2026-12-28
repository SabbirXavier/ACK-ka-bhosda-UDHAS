"""Read-only historical market snapshot comparison engine."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from database.db import get_market_snapshots


class HistoricalEngineError(ValueError):
    """Raised for invalid historical comparison input."""


class HistoricalEngine:
    WINDOWS_SECONDS = (3, 5, 10)

    def __init__(self, snapshot_reader=None):
        self.snapshot_reader = snapshot_reader or get_market_snapshots

    @staticmethod
    def _parse_timestamp(value):
        try:
            result = datetime.fromisoformat(value)
        except (TypeError, ValueError):
            return None

        if result.tzinfo is None:
            return result.replace(tzinfo=timezone.utc)

        return result.astimezone(timezone.utc)

    @staticmethod
    def _contract_key(contract):
        return (
            contract.get("expiry"),
            contract.get("strike"),
            contract.get("option_type"),
        )

    @staticmethod
    def _percentage(change, previous):
        if previous is None or previous == 0:
            return None
        return round((change / previous) * 100, 2)

    @staticmethod
    def _number(value):
        if isinstance(value, bool):
            return None

        if not isinstance(value, (int, float)):
            return None

        return float(value)

    def _compare_contracts(self, earlier, later):
        earlier_chain = earlier["market_data"].get("option_chain", [])
        later_chain = later["market_data"].get("option_chain", [])

        earlier_map = {
            self._contract_key(c): c
            for c in earlier_chain
            if isinstance(c, dict)
        }

        later_map = {
            self._contract_key(c): c
            for c in later_chain
            if isinstance(c, dict)
        }

        comparisons = []

        for key, current in later_map.items():
            previous = earlier_map.get(key)

            if previous is None:
                continue

            old_oi = self._number(previous.get("open_interest"))
            new_oi = self._number(current.get("open_interest"))
            old_ltp = self._number(previous.get("ltp"))
            new_ltp = self._number(current.get("ltp"))

            oi_change = None
            oi_change_pct = None
            price_change = None
            price_change_pct = None

            if old_oi is not None and new_oi is not None:
                oi_change = new_oi - old_oi
                oi_change_pct = self._percentage(oi_change, old_oi)

            if old_ltp is not None and new_ltp is not None:
                price_change = new_ltp - old_ltp
                price_change_pct = self._percentage(
                    price_change, old_ltp
                )

            comparisons.append({
                "expiry": key[0],
                "strike": key[1],
                "option_type": key[2],
                "symbol": current.get("symbol"),
                "previous_oi": old_oi,
                "current_oi": new_oi,
                "oi_change": oi_change,
                "oi_change_pct": oi_change_pct,
                "previous_ltp": old_ltp,
                "current_ltp": new_ltp,
                "price_change": price_change,
                "price_change_pct": price_change_pct,
            })

        return comparisons

    @staticmethod
    def _aggregate(comparisons, option_type):
        selected = [
            item for item in comparisons
            if item["option_type"] == option_type
        ]

        valid_oi = [
            item["oi_change"]
            for item in selected
            if item["oi_change"] is not None
        ]

        return {
            "contracts_matched": len(selected),
            "oi_change": sum(valid_oi) if valid_oi else None,
            "contracts_with_oi_data": len(valid_oi),
        }

    def compare_window(self, underlying="NIFTY", seconds=3):
        if not isinstance(underlying, str) or not underlying.strip():
            raise HistoricalEngineError("Underlying is required.")

        if isinstance(seconds, bool) or not isinstance(seconds, int):
            raise HistoricalEngineError("Window must be an integer.")

        if seconds <= 0:
            raise HistoricalEngineError("Window must be positive.")

        snapshots = self.snapshot_reader(
            underlying.strip(),
            limit=500,
            ascending=False,
        )

        if len(snapshots) < 2:
            return {
                "status": "INSUFFICIENT_HISTORY",
                "window_seconds": seconds,
                "reason": "At least two snapshots are required.",
            }

        latest = snapshots[0]
        latest_time = self._parse_timestamp(latest.get("timestamp"))

        if latest_time is None:
            raise HistoricalEngineError("Invalid latest snapshot timestamp.")

        target_time = latest_time - timedelta(seconds=seconds)

        candidates = []

        for snapshot in snapshots[1:]:
            timestamp = self._parse_timestamp(snapshot.get("timestamp"))

            if timestamp is not None and timestamp <= target_time:
                candidates.append((timestamp, snapshot))

        if not candidates:
            return {
                "status": "INSUFFICIENT_HISTORY",
                "window_seconds": seconds,
                "latest_timestamp": latest["timestamp"],
                "target_timestamp": target_time.isoformat(),
                "reason": "No snapshot exists at or before the target time.",
            }

        earlier_time, earlier = max(candidates, key=lambda item: item[0])

        comparisons = self._compare_contracts(earlier, latest)

        elapsed = (latest_time - earlier_time).total_seconds()

        return {
            "status": "OK",
            "underlying": underlying.strip(),
            "window_seconds": seconds,
            "actual_elapsed_seconds": round(elapsed, 3),
            "latest_snapshot_id": latest["id"],
            "earlier_snapshot_id": earlier["id"],
            "latest_timestamp": latest["timestamp"],
            "earlier_timestamp": earlier["timestamp"],
            "contracts_compared": len(comparisons),
            "CE": self._aggregate(comparisons, "CE"),
            "PE": self._aggregate(comparisons, "PE"),
            "contracts": comparisons,
        }

    def measure_oi_updates(
        self,
        underlying="NIFTY",
        max_observation_gap_seconds=10,
    ):
        """Measure observed OI changes across valid consecutive snapshots."""

        if not isinstance(underlying, str) or not underlying.strip():
            raise HistoricalEngineError("Underlying is required.")

        if (
            isinstance(max_observation_gap_seconds, bool)
            or not isinstance(max_observation_gap_seconds, (int, float))
            or max_observation_gap_seconds <= 0
        ):
            raise HistoricalEngineError(
                "Maximum observation gap must be positive."
            )

        snapshots = self.snapshot_reader(
            underlying.strip(),
            limit=500,
            ascending=False,
        )

        parsed = []
        for snapshot in snapshots:
            timestamp = self._parse_timestamp(snapshot.get("timestamp"))
            if timestamp is not None:
                parsed.append((timestamp, snapshot))

        parsed.sort(key=lambda item: item[0])

        if len(parsed) < 2:
            return {
                "status": "INSUFFICIENT_HISTORY",
                "underlying": underlying.strip(),
                "max_observation_gap_seconds": max_observation_gap_seconds,
                "reason": "At least two valid timestamped snapshots are required.",
            }

        stats = {}

        valid_pairs = 0
        excluded_pairs = 0
        continuity_segment = 0

        for (old_time, old_snapshot), (new_time, new_snapshot) in zip(
            parsed, parsed[1:]
        ):
            gap = (new_time - old_time).total_seconds()

            if gap <= 0:
                continue

            if gap > max_observation_gap_seconds:
                excluded_pairs += 1
                continuity_segment += 1
                continue

            valid_pairs += 1

            old_chain = old_snapshot["market_data"].get("option_chain", [])
            new_chain = new_snapshot["market_data"].get("option_chain", [])

            old_map = {
                self._contract_key(item): item
                for item in old_chain
                if isinstance(item, dict)
            }
            new_map = {
                self._contract_key(item): item
                for item in new_chain
                if isinstance(item, dict)
            }

            for key in old_map.keys() & new_map.keys():
                old_oi = self._number(
                    old_map[key].get("open_interest")
                )
                new_oi = self._number(
                    new_map[key].get("open_interest")
                )

                if old_oi is None or new_oi is None:
                    continue

                if key not in stats:
                    stats[key] = {
                        "expiry": key[0],
                        "strike": key[1],
                        "option_type": key[2],
                        "symbol": new_map[key].get("symbol"),
                        "observations": 0,
                        "changed_observations": 0,
                        "unchanged_observations": 0,
                        "change_events": [],
                    }

                item = stats[key]
                item["observations"] += 1

                if new_oi != old_oi:
                    item["changed_observations"] += 1
                    item["change_events"].append({
                        "timestamp": new_time.isoformat(),
                        "segment": continuity_segment,
                    })
                else:
                    item["unchanged_observations"] += 1

        contracts = []

        for item in stats.values():
            events = item["change_events"]

            spacings = [
                (
                    datetime.fromisoformat(current["timestamp"])
                    - datetime.fromisoformat(previous["timestamp"])
                ).total_seconds()
                for previous, current in zip(events, events[1:])
                if previous["segment"] == current["segment"]
            ]

            contracts.append({
                "expiry": item["expiry"],
                "strike": item["strike"],
                "option_type": item["option_type"],
                "symbol": item["symbol"],
                "observations": item["observations"],
                "changed_observations": item["changed_observations"],
                "unchanged_observations": item["unchanged_observations"],
                "last_change_timestamp": (
                    item["change_events"][-1]["timestamp"]
                    if item["change_events"] else None
                ),
                "observed_change_spacing_seconds": (
                    round(sum(spacings) / len(spacings), 3)
                    if spacings else None
                ),
                "change_spacing_samples": len(spacings),
            })

        side_summary = {}

        for option_type in ("CE", "PE"):
            selected = [
                item for item in contracts
                if item["option_type"] == option_type
            ]

            spacing_values = [
                item["observed_change_spacing_seconds"]
                for item in selected
                if item["observed_change_spacing_seconds"] is not None
            ]

            side_summary[option_type] = {
                "contracts_observed": len(selected),
                "observations": sum(
                    item["observations"] for item in selected
                ),
                "changed_observations": sum(
                    item["changed_observations"] for item in selected
                ),
                "unchanged_observations": sum(
                    item["unchanged_observations"] for item in selected
                ),
                "mean_contract_change_spacing_seconds": (
                    round(
                        sum(spacing_values) / len(spacing_values), 3
                    )
                    if spacing_values else None
                ),
            }

        return {
            "status": "OK" if valid_pairs else "INSUFFICIENT_HISTORY",
            "underlying": underlying.strip(),
            "max_observation_gap_seconds": max_observation_gap_seconds,
            "valid_snapshot_pairs": valid_pairs,
            "excluded_snapshot_pairs": excluded_pairs,
            "CE": side_summary["CE"],
            "PE": side_summary["PE"],
            "contracts": contracts,
        }

    def compare_all_windows(self, underlying="NIFTY"):
        return {
            f"{seconds}s": self.compare_window(underlying, seconds)
            for seconds in self.WINDOWS_SECONDS
        }
