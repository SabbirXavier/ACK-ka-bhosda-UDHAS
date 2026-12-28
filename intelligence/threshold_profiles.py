"""Timeframe-scaled threshold profiles for MARKET BRAIN Sprint 2.

Default profile (SCALED_STRICT) is calibrated from 2-day empirical replay
(2026-12-23 volatile session + 2026-12-28 quiet session) and remains marked
PROVISIONAL until validated across >= 5 sessions.
"""

from __future__ import annotations

from typing import Any

DEFAULT_PROFILE_NAME = "SCALED_STRICT"

PROFILES: dict[str, dict[str, Any]] = {
    "SCALED_STRICT": {
        "status": "PROVISIONAL_2DAY_CALIBRATED",
        "description": "Timeframe-scaled 1m/3m/5m thresholds (cuts 3m/5m churn, sharpens 5m divergence).",
        "hinglish_tag": "Scaled 1m/3m/5m · Kam Noise",
        "timeframes": {
            "1m": {
                "straddle_flat_pts": 0.80,
                "spot_move_threshold_pts": 6.0,
                "basis_lag_threshold_pts": 4.0,
                "strong_basis_gap_pts": 7.5,
            },
            "3m": {
                "straddle_flat_pts": 1.40,
                "spot_move_threshold_pts": 10.0,
                "basis_lag_threshold_pts": 5.0,
                "strong_basis_gap_pts": 9.5,
            },
            "5m": {
                "straddle_flat_pts": 1.50,
                "spot_move_threshold_pts": 13.0,
                "basis_lag_threshold_pts": 6.0,
                "strong_basis_gap_pts": 11.0,
            },
        },
        "default": {
            "straddle_flat_pts": 0.80,
            "spot_move_threshold_pts": 6.0,
            "basis_lag_threshold_pts": 4.0,
            "strong_basis_gap_pts": 7.5,
        },
    },
    "FLAT_LEGACY": {
        "status": "PROVISIONAL_FLAT_BASELINE",
        "description": "Original unscaled flat defaults across 1m/3m/5m (kept for A/B replay).",
        "hinglish_tag": "Purana Flat Default (A/B Only)",
        "timeframes": {
            "1m": {
                "straddle_flat_pts": 0.50,
                "spot_move_threshold_pts": 5.0,
                "basis_lag_threshold_pts": 4.0,
                "strong_basis_gap_pts": 8.0,
            },
            "3m": {
                "straddle_flat_pts": 0.50,
                "spot_move_threshold_pts": 5.0,
                "basis_lag_threshold_pts": 4.0,
                "strong_basis_gap_pts": 8.0,
            },
            "5m": {
                "straddle_flat_pts": 0.50,
                "spot_move_threshold_pts": 5.0,
                "basis_lag_threshold_pts": 4.0,
                "strong_basis_gap_pts": 8.0,
            },
        },
        "default": {
            "straddle_flat_pts": 0.50,
            "spot_move_threshold_pts": 5.0,
            "basis_lag_threshold_pts": 4.0,
            "strong_basis_gap_pts": 8.0,
        },
    },
}


def get_threshold_profile(profile_name: str = DEFAULT_PROFILE_NAME) -> dict[str, Any]:
    key = str(profile_name or "").strip().upper()
    if key not in PROFILES:
        valid = ", ".join(sorted(PROFILES))
        raise ValueError(f"Unknown threshold profile '{profile_name}'. Valid: {valid}")
    return {"name": key, **PROFILES[key]}


def get_timeframe_thresholds(
    tf_label: str,
    profile_name: str = DEFAULT_PROFILE_NAME,
) -> dict[str, float]:
    prof = get_threshold_profile(profile_name)
    tfs = prof["timeframes"]
    return dict(tfs.get(tf_label, prof["default"]))
