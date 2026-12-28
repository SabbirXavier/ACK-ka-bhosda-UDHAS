from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from math import isfinite
from threading import RLock


class LiveResearchEngine:
    """Read-only NIFTY CE/PE premium-response research engine."""

    CATEGORIES = (
        "CE_UP_PE_DOWN",
        "CE_DOWN_PE_UP",
        "BOTH_UP",
        "BOTH_DOWN",
        "BOTH_FLAT",
        "MIXED",
    )

    def __init__(
        self,
        api_poll_interval_seconds=None,
        max_data_age_seconds=15,
        canonical_spot_symbol="NIFTY 50",
        spot_symbol_aliases=("NIFTY", "NIFTY 50", "Nifty 50-IN"),
    ):
        self.api_poll_interval_seconds = api_poll_interval_seconds
        self.max_data_age_seconds = float(max_data_age_seconds)
        self.canonical_spot_symbol = str(canonical_spot_symbol).strip()
        self.spot_symbol_aliases = frozenset(
            str(symbol).strip().casefold()
            for symbol in spot_symbol_aliases
            if str(symbol).strip()
        )
        if not self.canonical_spot_symbol or not self.spot_symbol_aliases:
            raise ValueError("A canonical NIFTY symbol and aliases are required")
        if self.canonical_spot_symbol.casefold() not in self.spot_symbol_aliases:
            raise ValueError("NIFTY aliases must include the canonical symbol")
        self._lock = RLock()
        self._previous_fingerprint = None
        self._previous_prices = {}
        self._last_snapshot_id = None
        self._last_valid_at = None
        self._last_category = None
        self._last_classification = None
        self._snapshot_streak_started = None
        self._snapshot_streak_count = 0
        self._observation_streak_count = 0
        self._observation_streak_started = None
        self._counts = {name: 0 for name in self.CATEGORIES}
        self._changed_data_observations = 0
        self._state = {
            "status": "WAITING_FOR_DATA",
            "execution_enabled": False,
            "message": "Waiting for first valid NIFTY snapshot.",
            "snapshot_id": None,
        }

    @staticmethod
    def _value(obj, name, default=None):
        if isinstance(obj, dict):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @staticmethod
    def _valid_number(value):
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and isfinite(value)
        )

    @staticmethod
    def _parse_time(value):
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except (ValueError, TypeError):
            return None

    def _suspend(self, snapshot_id, reason):
        self._previous_fingerprint = None
        self._previous_prices = {}
        self._last_category = None
        self._last_classification = None
        self._snapshot_streak_started = None
        self._snapshot_streak_count = 0
        self._observation_streak_started = None
        self._observation_streak_count = 0
        self._state = {
            "status": "SUSPENDED",
            "execution_enabled": False,
            "message": reason,
            "snapshot_id": snapshot_id,
            "classification": None,
        }
        return dict(self._state)

    def _fresh(self, status, now):
        if not status or not self._value(status, "success", False):
            return False
        fetched_at = self._parse_time(self._value(status, "fetched_at"))
        if fetched_at is None:
            return False
        age = (now - fetched_at).total_seconds()
        return 0 <= age <= self.max_data_age_seconds

    def process_snapshot(self, snapshot):
        with self._lock:
            snapshot_id = self._value(snapshot, "snapshot_id")
            if snapshot_id == self._last_snapshot_id:
                return dict(self._state)

            self._last_snapshot_id = snapshot_id
            now = datetime.now(timezone.utc)

            statuses = self._value(snapshot, "dataset_status", {}) or {}
            quote_status = statuses.get("quotes")
            chain_status = statuses.get("option_chain")

            if not self._fresh(quote_status, now):
                return self._suspend(snapshot_id, "NIFTY quote missing, failed or stale.")

            if not self._fresh(chain_status, now):
                return self._suspend(snapshot_id, "Option chain missing, failed or stale.")

            quotes = self._value(snapshot, "quotes")
            contracts = self._value(snapshot, "option_chain")

            if not isinstance(quotes, (list, tuple)) or not isinstance(contracts, (list, tuple)):
                return self._suspend(snapshot_id, "Quote or option-chain structure is invalid.")

            spot_records = [
                q for q in quotes
                if str(self._value(q, "symbol", "")).strip().casefold() in self.spot_symbol_aliases
                and self._valid_number(self._value(q, "ltp"))
                and self._value(q, "ltp") > 0
            ]
            if not spot_records:
                return self._suspend(snapshot_id, "Valid NIFTY spot LTP not found.")

            spot = float(self._value(spot_records[0], "ltp"))

            valid_contracts = []
            for contract in contracts:
                strike = self._value(contract, "strike")
                ltp = self._value(contract, "ltp")
                option_type = str(self._value(contract, "option_type", "")).upper()
                expiry = self._value(contract, "expiry")
                symbol = self._value(contract, "symbol")

                if (
                    self._valid_number(strike)
                    and strike > 0
                    and self._valid_number(ltp)
                    and ltp > 0
                    and option_type in ("CE", "PE")
                    and expiry
                    and symbol
                ):
                    valid_contracts.append(contract)

            if not valid_contracts:
                return self._suspend(snapshot_id, "No valid option contracts.")

            expiries = sorted({
                str(self._value(c, "expiry")) for c in valid_contracts
            })
            selected_expiry = expiries[0]

            expiry_contracts = [
                c for c in valid_contracts
                if str(self._value(c, "expiry")) == selected_expiry
            ]

            strikes = sorted({
                float(self._value(c, "strike")) for c in expiry_contracts
            })
            atm = min(strikes, key=lambda strike: abs(strike - spot))
            atm_index = strikes.index(atm)
            selected_strikes = strikes[max(0, atm_index - 2):atm_index + 3]

            pairs = []
            current_prices = {}

            for strike in selected_strikes:
                legs = {}
                for contract in expiry_contracts:
                    if float(self._value(contract, "strike")) != strike:
                        continue
                    option_type = str(self._value(contract, "option_type")).upper()
                    if option_type in legs:
                        return self._suspend(snapshot_id, "Duplicate CE/PE contract identity.")
                    legs[option_type] = contract

                if "CE" not in legs or "PE" not in legs:
                    continue

                ce = legs["CE"]
                pe = legs["PE"]
                ce_key = (selected_expiry, strike, "CE", self._value(ce, "symbol"))
                pe_key = (selected_expiry, strike, "PE", self._value(pe, "symbol"))

                current_prices[ce_key] = float(self._value(ce, "ltp"))
                current_prices[pe_key] = float(self._value(pe, "ltp"))

                pairs.append({
                    "strike": strike,
                    "expiry": selected_expiry,
                    "CE": ce,
                    "PE": pe,
                    "ce_key": ce_key,
                    "pe_key": pe_key,
                })

            if not pairs:
                return self._suspend(snapshot_id, "No complete CE/PE strike pairs in selected range.")

            fingerprint = (
                round(spot, 8),
                tuple(sorted(
                    (
                        key,
                        round(current_prices[key], 8),
                        self._value(contract, "open_interest"),
                        self._value(contract, "volume"),
                    )
                    for pair in pairs
                    for key, contract in (
                        (pair["ce_key"], pair["CE"]),
                        (pair["pe_key"], pair["PE"]),
                    )
                )),
            )

            if self._previous_fingerprint is None:
                self._previous_fingerprint = fingerprint
                self._previous_prices = current_prices
                self._last_valid_at = now
                self._snapshot_streak_started = now
                self._snapshot_streak_count = 1
                self._state = {
                    "status": "BASELINE",
                    "execution_enabled": False,
                    "message": "First valid snapshot stored. Waiting for changed data.",
                    "snapshot_id": snapshot_id,
                    "spot": spot,
                    "atm_strike": atm,
                    "expiry": selected_expiry,
                    "selected_strikes": selected_strikes,
                    "complete_pairs": len(pairs),
                    "classification": None,
                    "observation_type": "BASELINE",
                }
                return dict(self._state)

            changed = fingerprint != self._previous_fingerprint
            previous_prices = self._previous_prices

            pair_results = []
            category_counts = {name: 0 for name in self.CATEGORIES}

            for pair in pairs:
                ce_premium_change = current_prices[pair["ce_key"]] - previous_prices.get(pair["ce_key"], current_prices[pair["ce_key"]])
                pe_premium_change = current_prices[pair["pe_key"]] - previous_prices.get(pair["pe_key"], current_prices[pair["pe_key"]])

                ce_direction = "UP" if ce_premium_change > 0 else "DOWN" if ce_premium_change < 0 else "FLAT"
                pe_direction = "UP" if pe_premium_change > 0 else "DOWN" if pe_premium_change < 0 else "FLAT"

                if ce_direction == "UP" and pe_direction == "DOWN":
                    category = "CE_UP_PE_DOWN"
                elif ce_direction == "DOWN" and pe_direction == "UP":
                    category = "CE_DOWN_PE_UP"
                elif ce_direction == pe_direction == "UP":
                    category = "BOTH_UP"
                elif ce_direction == pe_direction == "DOWN":
                    category = "BOTH_DOWN"
                elif ce_direction == pe_direction == "FLAT":
                    category = "BOTH_FLAT"
                else:
                    category = "MIXED"

                pair_results.append({
                    "strike": pair["strike"],
                    "CE_LTP": current_prices[pair["ce_key"]],
                    "PE_LTP": current_prices[pair["pe_key"]],
                    "CE_PREMIUM_CHANGE": round(ce_premium_change, 4),
                    "PE_PREMIUM_CHANGE": round(pe_premium_change, 4),
                    "classification": category,
                })
                category_counts[category] += 1

            if changed:
                self._changed_data_observations += 1
                self._previous_fingerprint = fingerprint
                self._previous_prices = current_prices
                self._last_valid_at = now

                highest = max(category_counts.values())
                leaders = [
                    name for name, count in category_counts.items()
                    if count == highest and count > 0
                ]
                dominant = leaders[0] if len(leaders) == 1 else "TIED"

                if dominant != "TIED":
                    self._counts[dominant] += 1

                if dominant == self._last_category:
                    self._observation_streak_count += 1
                else:
                    self._last_category = dominant
                    self._observation_streak_started = now
                    self._observation_streak_count = 1

                self._last_classification = dominant

                self._snapshot_streak_started = now
                self._snapshot_streak_count = 1
                observation_type = "CHANGED_DATA"
            else:
                self._snapshot_streak_count += 1
                observation_type = "UNCHANGED_DATA"
                category_counts = {
                    name: 0 for name in self.CATEGORIES
                }

            self._state = {
                "status": "LIVE",
                "message": "Research classification active; not a trading signal.",
                "snapshot_id": snapshot_id,
                "observation_type": observation_type,
                "spot": spot,
                "atm_strike": atm,
                "expiry": selected_expiry,
                "selected_strikes": selected_strikes,
                "complete_pairs": len(pairs),
                "pair_results": pair_results,
                "category_counts": category_counts,
                "dominant_category": self._last_classification,
                "classification_is_new": changed,
                "changed_data_observations": self._changed_data_observations,
                "snapshot_persistence_count": self._snapshot_streak_count,
                "observation_persistence_count": self._observation_streak_count,
                "api_poll_interval_seconds": self.api_poll_interval_seconds,
                "exchange_frequency_status": "NOT_SPECIFIED",
                "volume_unit_status": "NOT_VERIFIED",
                "oi_status": "CURRENT_SNAPSHOT_ONLY",
                "execution_enabled": False,
            }
            return dict(self._state)

    def get_status(self):
        with self._lock:
            return dict(self._state)
