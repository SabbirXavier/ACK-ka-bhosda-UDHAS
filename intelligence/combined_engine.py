"""Combined Spot, Premium and OI research layer.

Stateless integration only. No orders, signals or dashboard side effects.
"""

from __future__ import annotations

from intelligence.decision_engine import calculate_rolling_changes
from intelligence.oi_tracker import analyze_oi


ENGINE_VERSION = "0.1.0"


def analyze_combined(
    snapshots: list[dict],
    *,
    current_time=None,
) -> dict:
    """Combine normalized Spot, Premium and OI observations.

    Snapshot format:
    {
        "timestamp": ISO-8601,
        "spot": 25300.0,
        "contracts": [
            {
                "strike": 25300,
                "option_type": "CE",
                "expiry": "2026-12-29",
                "ltp": 100.0,
                "open_interest": 123456
            }
        ]
    }
    """
    if not snapshots:
        return {
            "status": "INSUFFICIENT_DATA",
            "engine_version": ENGINE_VERSION,
            "oi_analytics_enabled": False,
            "directional_verdict_enabled": False,
            "contracts": {},
        }

    ordered = sorted(snapshots, key=lambda x: x["timestamp"])
    latest = ordered[-1]

    premium_snapshots = [
        {
            "timestamp": s["timestamp"],
            "spot": s.get("spot"),
            "contracts": [
                {
                    "strike": c.get("strike"),
                    "option_type": c.get("option_type"),
                    "ltp": c.get("ltp"),
                }
                for c in s.get("contracts", [])
            ],
        }
        for s in ordered
    ]

    premium = calculate_rolling_changes(premium_snapshots, as_of=current_time)

    oi_snapshots = [
        {
            "timestamp": s["timestamp"],
            "contracts": [
                {
                    "strike": c.get("strike"),
                    "option_type": c.get("option_type"),
                    "expiry": c.get("expiry"),
                    "open_interest": c.get("open_interest"),
                }
                for c in s.get("contracts", [])
            ],
        }
        for s in ordered
    ]

    oi = analyze_oi(oi_snapshots, current_time=current_time)

    contracts = {}

    for contract in latest.get("contracts", []):
        strike = contract.get("strike")
        side = str(contract.get("option_type", "")).upper()
        expiry = str(contract.get("expiry", ""))

        if strike is None or side not in ("CE", "PE") or not expiry:
            continue

        strike_label = (
            str(int(float(strike)))
            if float(strike).is_integer()
            else str(strike)
        )
        contract_key = f"{strike_label}_{side}_{expiry}"
        oi_key = f"{float(strike)}_{side}_{expiry}"
        premium_key = f"{strike}_{side}"

        oi_item = oi["contracts"].get(oi_key)
        premium_5m = premium.get("lookbacks", {}).get("5m", {})
        premium_10m = premium.get("lookbacks", {}).get("10m", {})

        contracts[contract_key] = {
            "strike": strike,
            "option_type": side,
            "expiry": expiry,
            "ltp": contract.get("ltp"),
            "oi": oi_item,
            "premium_change": {
                "5m": premium_5m.get("premium_changes", {}).get(premium_key),
                "10m": premium_10m.get("premium_changes", {}).get(premium_key),
            },
        }

    return {
        "status": "OK",
        "engine_version": ENGINE_VERSION,
        "timestamp": latest["timestamp"],
        "spot": {
            "current": latest.get("spot"),
            "5m_change": premium.get("lookbacks", {}).get("5m", {}).get("spot_change"),
            "10m_change": premium.get("lookbacks", {}).get("10m", {}).get("spot_change"),
            "5m_status": premium.get("lookbacks", {}).get("5m", {}).get("status"),
            "10m_status": premium.get("lookbacks", {}).get("10m", {}).get("status"),
        },
        "oi_status": oi.get("oi_status", "UNVERIFIED"),
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "alerts_enabled": False,
        "contracts": contracts,
    }
