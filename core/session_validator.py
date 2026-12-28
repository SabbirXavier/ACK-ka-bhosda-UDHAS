"""Read-only market-session data validation and reporting."""

import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from database.db import get_market_snapshots


class SessionValidationError(ValueError):
    pass


class SessionValidator:
    def __init__(self, snapshot_reader=None):
        self.snapshot_reader = snapshot_reader or get_market_snapshots

    @staticmethod
    def _parse_time(value):
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _number(value):
        if isinstance(value, bool):
            return None
        if not isinstance(value, (int, float)):
            return None
        if not math.isfinite(value):
            return None
        return float(value)

    @staticmethod
    def _contract_key(item):
        return (
            item.get("expiry"),
            item.get("strike"),
            item.get("option_type"),
        )

    @classmethod
    def _contract_map(cls, chain):
        if not isinstance(chain, list):
            return {}

        result = {}
        for item in chain:
            if not isinstance(item, dict):
                continue

            key = cls._contract_key(item)
            if (
                key[0] is None
                or key[1] is None
                or key[2] not in ("CE", "PE")
            ):
                continue

            result[key] = item

        return result

    @staticmethod
    def _duration_summary(values):
        if not values:
            return {
                "samples": 0,
                "mean_seconds": None,
                "max_seconds": None,
            }

        return {
            "samples": len(values),
            "mean_seconds": round(sum(values) / len(values), 6),
            "max_seconds": round(max(values), 6),
        }

    def build_report(
        self,
        session_start,
        session_end,
        underlying="NIFTY",
        max_observation_gap_seconds=10,
    ):
        start = self._parse_time(session_start)
        end = self._parse_time(session_end)

        if start is None or end is None:
            raise SessionValidationError(
                "Valid ISO timestamps are required."
            )

        if end <= start:
            raise SessionValidationError(
                "Session end must be later than session start."
            )

        if not isinstance(underlying, str) or not underlying.strip():
            raise SessionValidationError("Underlying is required.")

        if (
            isinstance(max_observation_gap_seconds, bool)
            or not isinstance(max_observation_gap_seconds, (int, float))
            or not math.isfinite(max_observation_gap_seconds)
            or max_observation_gap_seconds <= 0
        ):
            raise SessionValidationError(
                "Maximum observation gap must be positive."
            )

        underlying = underlying.strip()

        snapshots = self.snapshot_reader(
            underlying,
            limit=100000,
            ascending=True,
        )

        selected = []

        for snapshot in snapshots:
            if not isinstance(snapshot, dict):
                continue

            timestamp = self._parse_time(snapshot.get("timestamp"))
            if timestamp is not None and start <= timestamp <= end:
                selected.append((timestamp, snapshot))

        selected.sort(
            key=lambda item: (
                item[0],
                item[1].get("id", 0)
                if isinstance(item[1].get("id"), int)
                else 0,
            )
        )

        if len(selected) < 2:
            raise SessionValidationError(
                "At least two snapshots are required in the session."
            )

        sides = ("CE", "PE")

        oi_stats = {
            side: {
                "contracts": set(),
                "observations": 0,
                "changed": 0,
                "unchanged": 0,
                "increased": 0,
                "decreased": 0,
                "invalid_values": 0,
                "missing_contracts": 0,
                "spacing_values": [],
            }
            for side in sides
        }

        ltp_stats = {
            side: {
                "changed": 0,
                "unchanged": 0,
                "invalid_values": 0,
                "missing_contracts": 0,
            }
            for side in sides
        }

        request_durations = {
            "quotes": [],
            "option_chain": [],
            "positions": [],
        }

        failed_datasets = defaultdict(int)
        dataset_observations = defaultdict(int)

        source_metadata_samples = []
        api_poll_intervals = set()
        exchange_frequencies = set()
        exchange_frequency_statuses = set()

        timing_coverage = {
            "timed_snapshots": 0,
            "legacy_no_timing_metadata": 0,
            "partial_timing_metadata": 0,
        }

        for _, snapshot in selected:
            market_data = snapshot.get("market_data")
            if not isinstance(market_data, dict):
                continue

            statuses = market_data.get("dataset_status", {})
            if not isinstance(statuses, dict):
                statuses = {}

            timing_flags = []
            for dataset in request_durations:
                status = statuses.get(dataset, {})
                duration = (
                    self._number(status.get("request_duration_seconds"))
                    if isinstance(status, dict) else None
                )
                timing_flags.append(duration is not None and duration >= 0)

            if all(timing_flags):
                timing_coverage["timed_snapshots"] += 1
            elif not any(timing_flags):
                timing_coverage["legacy_no_timing_metadata"] += 1
            else:
                timing_coverage["partial_timing_metadata"] += 1

            for dataset in request_durations:
                status = statuses.get(dataset, {})
                if not isinstance(status, dict):
                    continue

                if status.get("success") is False:
                    failed_datasets[dataset] += 1

                if status.get("success") is True:
                    dataset_observations[dataset] += 1

                duration = self._number(
                    status.get("request_duration_seconds")
                )
                if duration is not None and duration >= 0:
                    request_durations[dataset].append(duration)

            metadata = market_data.get("source_metadata")
            if isinstance(metadata, dict):
                source_metadata_samples.append(metadata)

                interval = self._number(
                    metadata.get("api_poll_interval_seconds")
                )
                if interval is not None:
                    api_poll_intervals.add(interval)

                frequency = self._number(
                    metadata.get("exchange_published_frequency_seconds")
                )
                if frequency is not None:
                    exchange_frequencies.add(frequency)

                frequency_status = metadata.get(
                    "exchange_frequency_status"
                )
                if isinstance(frequency_status, str):
                    exchange_frequency_statuses.add(frequency_status)

        valid_pairs = 0
        excluded_pairs = 0
        duplicate_or_invalid_pairs = 0
        timestamp_gaps = []

        # Per-contract last change timestamp. A missing/invalid observation
        # or an excluded time gap resets the continuity for that contract.
        last_change_time = {}

        for (old_time, old), (new_time, new) in zip(
            selected, selected[1:]
        ):
            gap = (new_time - old_time).total_seconds()

            if gap > 3:
                timestamp_gaps.append(gap)

            if gap <= 0:
                duplicate_or_invalid_pairs += 1
                last_change_time.clear()
                continue

            if gap > max_observation_gap_seconds:
                excluded_pairs += 1
                last_change_time.clear()
                continue

            valid_pairs += 1

            old_data = old.get("market_data")
            new_data = new.get("market_data")

            if not isinstance(old_data, dict):
                old_data = {}
            if not isinstance(new_data, dict):
                new_data = {}

            old_map = self._contract_map(
                old_data.get("option_chain", [])
            )
            new_map = self._contract_map(
                new_data.get("option_chain", [])
            )

            all_keys = old_map.keys() | new_map.keys()

            for key in all_keys:
                side = key[2]
                old_item = old_map.get(key)
                new_item = new_map.get(key)

                if old_item is None or new_item is None:
                    oi_stats[side]["missing_contracts"] += 1
                    ltp_stats[side]["missing_contracts"] += 1
                    last_change_time.pop(key, None)
                    continue

                old_oi = self._number(
                    old_item.get("open_interest")
                )
                new_oi = self._number(
                    new_item.get("open_interest")
                )

                if old_oi is None or new_oi is None:
                    oi_stats[side]["invalid_values"] += 1
                    last_change_time.pop(key, None)
                else:
                    stats = oi_stats[side]
                    stats["contracts"].add(key)
                    stats["observations"] += 1

                    if new_oi > old_oi:
                        stats["changed"] += 1
                        stats["increased"] += 1

                    elif new_oi < old_oi:
                        stats["changed"] += 1
                        stats["decreased"] += 1

                    else:
                        stats["unchanged"] += 1

                    if new_oi != old_oi:
                        previous_change = last_change_time.get(key)

                        if previous_change is not None:
                            spacing = (
                                new_time - previous_change
                            ).total_seconds()

                            if spacing > 0:
                                stats["spacing_values"].append(spacing)

                        last_change_time[key] = new_time

                old_ltp = self._number(old_item.get("ltp"))
                new_ltp = self._number(new_item.get("ltp"))

                if old_ltp is None or new_ltp is None:
                    ltp_stats[side]["invalid_values"] += 1
                elif new_ltp != old_ltp:
                    ltp_stats[side]["changed"] += 1
                else:
                    ltp_stats[side]["unchanged"] += 1

        oi_report = {}

        for side in sides:
            stats = oi_stats[side]
            spacing_values = stats["spacing_values"]

            oi_report[side] = {
                "contracts_observed": len(stats["contracts"]),
                "observations": stats["observations"],
                "changed_observations": stats["changed"],
                "unchanged_observations": stats["unchanged"],
                "oi_increased": stats["increased"],
                "oi_decreased": stats["decreased"],
                "missing_contract_observations": stats[
                    "missing_contracts"
                ],
                "invalid_oi_observations": stats["invalid_values"],
                "mean_update_spacing_seconds": (
                    round(
                        sum(spacing_values) / len(spacing_values),
                        3,
                    )
                    if spacing_values
                    else None
                ),
                "update_spacing_samples": len(spacing_values),
            }

        ltp_report = {
            side: {
                "changed": ltp_stats[side]["changed"],
                "unchanged": ltp_stats[side]["unchanged"],
                "changed_observations": ltp_stats[side]["changed"],
                "unchanged_observations": ltp_stats[side]["unchanged"],
                "missing_contract_observations": ltp_stats[side][
                    "missing_contracts"
                ],
                "invalid_ltp_observations": ltp_stats[side][
                    "invalid_values"
                ],
            }
            for side in sides
        }

        first_time = selected[0][0]
        last_time = selected[-1][0]

        exchange_frequency = (
            next(iter(exchange_frequencies))
            if len(exchange_frequencies) == 1
            else None
        )

        if exchange_frequency is None:
            frequency_status = "NOT_SPECIFIED"
        elif len(exchange_frequency_statuses) == 1:
            frequency_status = next(iter(exchange_frequency_statuses))
        else:
            frequency_status = "SOURCE_METADATA_INCONSISTENT"

        source_names = sorted({
            metadata.get("source")
            for metadata in source_metadata_samples
            if isinstance(metadata.get("source"), str)
        })

        api_poll_interval = (
            next(iter(api_poll_intervals))
            if len(api_poll_intervals) == 1
            else None
        )

        return {
            "report_type": "MARKET_SESSION_VALIDATION",
            "report_version": 2,
            "underlying": underlying,
            "session": {
                "requested_start": start.isoformat(),
                "requested_end": end.isoformat(),
                "first_snapshot": first_time.isoformat(),
                "last_snapshot": last_time.isoformat(),
                "duration_seconds": round(
                    (last_time - first_time).total_seconds(),
                    3,
                ),
                "snapshot_count": len(selected),
            },
            "observation_quality": {
                "valid_pairs": valid_pairs,
                "excluded_gap_pairs": excluded_pairs,
                "duplicate_or_invalid_pairs": duplicate_or_invalid_pairs,
                "max_observation_gap_seconds": (
                    max_observation_gap_seconds
                ),
            },
            "oi": oi_report,
            "ltp": ltp_report,
            "api_request_timing": {
                name: self._duration_summary(values)
                for name, values in request_durations.items()
            },
            "timing_metadata_coverage": {
                **timing_coverage,
                "total_snapshots": len(selected),
                "timing_coverage_percentage": round(
                    timing_coverage["timed_snapshots"]
                    / len(selected) * 100,
                    2,
                ),
                "timestamp_gap_threshold_seconds": 3,
                "timestamp_gap_count": len(timestamp_gaps),
                "max_timestamp_gap_seconds": (
                    round(max(timestamp_gaps), 3)
                    if timestamp_gaps else None
                ),
            },
            "dataset_health": {
                "successful_observations": dict(dataset_observations),
                "failed_observations": dict(failed_datasets),
            },
            "source_metadata": {
                "sources": source_names,
                "api_poll_interval_seconds": api_poll_interval,
                "exchange_published_frequency_seconds": (
                    exchange_frequency
                ),
                "exchange_frequency_status": frequency_status,
            },
            "interpretation_hinglish": {
                "oi_increased": "Nayi positions add hui.",
                "oi_decreased": "Existing positions close hui.",
                "oi_unchanged": "Observed OI same raha.",
                "missing_data": (
                    "Contract missing tha; continuity reset ki gayi."
                ),
                "invalid_data": (
                    "OI/LTP value invalid thi; comparison skip kiya."
                ),
                "update_spacing": (
                    "Do valid OI changes ke beech ka observed time."
                ),
            },
        }

    @staticmethod
    def save_report(report, directory="reports/sessions"):
        if not isinstance(report, dict):
            raise SessionValidationError(
                "Report must be a dictionary."
            )

        try:
            session = report["session"]
            session_start = session["requested_start"]
            session_end = session["requested_end"]
            underlying = report["underlying"]
        except (KeyError, TypeError):
            raise SessionValidationError(
                "Report is missing required session information."
            )

        safe_underlying = "".join(
            char for char in underlying
            if char.isalnum() or char in ("-", "_")
        )

        if not safe_underlying:
            raise SessionValidationError(
                "Invalid underlying in report."
            )

        start = SessionValidator._parse_time(session_start)
        end = SessionValidator._parse_time(session_end)

        if start is None or end is None:
            raise SessionValidationError(
                "Invalid report session timestamps."
            )

        Path(directory).mkdir(parents=True, exist_ok=True)

        start_tag = start.strftime("%Y%m%dT%H%M%S")
        end_tag = end.strftime("%H%M%S")

        filename = (
            f"{safe_underlying}_{start_tag}_{end_tag}_"
            f"session_validation.json"
        )

        path = Path(directory) / filename

        with path.open("x", encoding="utf-8") as file:
            json.dump(
                report,
                file,
                indent=2,
                allow_nan=False,
            )

        return str(path)
