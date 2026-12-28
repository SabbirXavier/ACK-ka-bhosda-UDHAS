"""Read-only API response builder for combined NIFTY research."""

from datetime import datetime, timezone

from intelligence.snapshot_cache import snapshot_cache
from intelligence.combined_engine import analyze_combined


MAX_SNAPSHOTS = 1200


def build_combined_research(underlying="NIFTY", limit=MAX_SNAPSHOTS):
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise ValueError("Limit must be an integer.")
    if not 1 <= limit <= MAX_SNAPSHOTS:
        raise ValueError(f"Limit must be between 1 and {MAX_SNAPSHOTS}.")

    snapshots = snapshot_cache.get_snapshots(
        underlying=underlying,
        limit=limit,
    )

    if not snapshots:
        return {
            "configured": True,
            "status": "WAITING_FOR_DATA",
            "message": "No persisted snapshots available.",
            "oi_status": "PROVISIONAL",
            "oi_analytics_enabled": False,
            "directional_verdict_enabled": False,
            "alerts_enabled": False,
            "execution_enabled": False,
            "matrix": [],
        }

    current_time = datetime.now(timezone.utc)
    result = analyze_combined(snapshots, current_time=current_time)

    latest = snapshots[-1]
    spot = latest.get("spot")
    chain = latest.get("contracts") or []

    if spot is None or not chain:
        return {
            "configured": True,
            "status": "INSUFFICIENT_DATA",
            "engine": result,
            "matrix": [],
            "oi_status": "PROVISIONAL",
            "oi_analytics_enabled": False,
            "directional_verdict_enabled": False,
            "alerts_enabled": False,
            "execution_enabled": False,
        }

    expiries = sorted({
        c.get("expiry") for c in chain if c.get("expiry")
    })

    if len(expiries) != 1:
        return {
            "configured": True,
            "status": "EXPIRY_AMBIGUOUS",
            "expiry_candidates": expiries,
            "matrix": [],
            "oi_status": "PROVISIONAL",
            "oi_analytics_enabled": False,
            "directional_verdict_enabled": False,
            "alerts_enabled": False,
            "execution_enabled": False,
        }

    expiry = expiries[0]
    strikes = sorted({
        float(c["strike"])
        for c in chain
        if c.get("strike") is not None and c.get("expiry") == expiry
    })

    if len(strikes) < 5:
        return {
            "configured": True,
            "status": "INSUFFICIENT_STRIKES",
            "expiry": expiry,
            "matrix": [],
            "oi_status": "PROVISIONAL",
            "oi_analytics_enabled": False,
            "directional_verdict_enabled": False,
            "alerts_enabled": False,
            "execution_enabled": False,
        }

    atm = min(strikes, key=lambda x: abs(x - float(spot)))
    atm_index = strikes.index(atm)
    if atm_index < 2 or atm_index > len(strikes) - 3:
        return {
            "configured": True,
            "status": "INSUFFICIENT_ATM_RANGE",
            "atm": atm,
            "matrix": [],
            "oi_status": "PROVISIONAL",
            "oi_analytics_enabled": False,
            "directional_verdict_enabled": False,
            "alerts_enabled": False,
            "execution_enabled": False,
        }

    nearby = strikes[atm_index - 2:atm_index + 3]

    if len(nearby) != 5:
        return {
            "configured": True,
            "status": "INSUFFICIENT_ATM_RANGE",
            "atm": atm,
            "matrix": [],
            "oi_status": "PROVISIONAL",
            "oi_analytics_enabled": False,
            "directional_verdict_enabled": False,
            "alerts_enabled": False,
            "execution_enabled": False,
        }

    matrix = []
    pairing_errors = []

    for strike in nearby:
        sides = {}

        for side in ("CE", "PE"):
            matches = [
                c for c in chain
                if c.get("strike") is not None
                and float(c["strike"]) == strike
                and c.get("expiry") == expiry
                and str(c.get("option_type", "")).upper() == side
            ]

            if len(matches) != 1:
                pairing_errors.append({
                    "strike": strike,
                    "side": side,
                    "count": len(matches),
                })
                sides[side] = None
                continue

            strike_label = (
                str(int(strike))
                if float(strike).is_integer()
                else str(strike)
            )
            contract_key = f"{strike_label}_{side}_{expiry}"
            combined = result.get("contracts", {}).get(contract_key)

            if combined is None:
                sides[side] = None
                continue

            oi = combined.get("oi") or {}

            sides[side] = {
                "ltp": combined.get("ltp"),
                "premium_change": combined.get("premium_change"),
                "current_oi": oi.get("current_oi"),
                "oi_freshness": oi.get("freshness", "UNAVAILABLE"),
                "oi_observation_state": oi.get("observation_state"),
                "oi_lookbacks": {
                    label: {
                        "status": item.get("status"),
                        "delta": item.get("oi_delta"),
                        "reference_timestamp": item.get("reference_timestamp"),
                    }
                    for label, item in oi.get("lookbacks", {}).items()
                },
            }

        matrix.append({
            "strike": strike,
            "is_atm": strike == atm,
            "CE": sides["CE"],
            "PE": sides["PE"],
        })

    status = "OK" if not pairing_errors else "PAIRING_INVALID"

    return {
        "configured": True,
        "status": status,
        "underlying": underlying,
        "expiry": expiry,
        "timestamp": latest["timestamp"],
        "snapshots_used": len(snapshots),
        "spot": result.get("spot"),
        "atm": atm,
        "matrix": matrix,
        "pairing_errors": pairing_errors,
        "oi_status": "PROVISIONAL",
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "alerts_enabled": False,
        "decision_message": "OI PROVISIONAL — OI-BASED VERDICT SUSPENDED",
        "execution_enabled": False,
    }
