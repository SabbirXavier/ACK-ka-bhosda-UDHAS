"""Easy, jargon-free Hinglish scenario tags for MARKET BRAIN outputs.

Keeps all English machine codes intact while giving clear everyday Hinglish
context on the dashboard, API, and daily reports.
"""

from __future__ import annotations

from typing import Any

REGIME_TAGS: dict[str, str] = {
    "BULLISH_EXPANSION": "Clean Tezi · Spot Aur CE Dono Upar",
    "BULLISH_DRIFT_DECAY": "Dheemi Tezi · Option Dheere Chal Raha",
    "BEARISH_EXPANSION": "Clean Mandi · Spot Aur PE Dono Tez",
    "BEARISH_DRIFT_DECAY": "Dheemi Mandi · Option Dheere Chal Raha",
    "SPOT_PREMIUM_DIVERGENCE": "Trap Risk · Spot Chal Raha Par Option Nahi",
    "OPTIONS_LEADING_PRESSURE": "Option Pehle Hil Raha · Early Ishara",
    "RANGE_COMPRESSION": "Sideways Market · Option Gal Raha Hai",
    "VOLATILITY_EXPANSION": "Tez Upar-Neeche · Risky Market",
    "NO_CLEAR_EDGE": "Koi Pakki Disha Nahi · Ruko",
    "DATA_DEGRADED": "Data Adhura Hai · Wait Karo",
}

ALIGNMENT_TAGS: dict[str, str] = {
    "FULL_BULLISH_ALIGNMENT": "5m + 3m + 1m Teeno Upar (Clean Tezi)",
    "FULL_BULLISH_ALIGNMENT_DECAY_DRAGGED": "Teeno Upar · Par Option Dheema Hai",
    "FULL_BEARISH_ALIGNMENT": "5m + 3m + 1m Teeno Neeche (Clean Mandi)",
    "FULL_BEARISH_ALIGNMENT_DECAY_DRAGGED": "Teeno Neeche · Par Option Dheema Hai",
    "BULLISH_PRESSURE_WITH_DIVERGENCE": "Tezi Hai · Par Option Poora Sath Nahi",
    "BEARISH_PRESSURE_WITH_DIVERGENCE": "Mandi Hai · Par Option Poora Sath Nahi",
    "HIGHER_TF_BULLISH_1M_PAUSE": "5m+3m Upar · 1m Thoda Ruk Raha",
    "HIGHER_TF_BULLISH_1M_PULLBACK": "5m+3m Upar · 1m Neeche Aaya Hai",
    "HIGHER_TF_BEARISH_1M_PAUSE": "5m+3m Neeche · 1m Thoda Ruk Raha",
    "HIGHER_TF_BEARISH_1M_PULLBACK": "5m+3m Neeche · 1m Upar Aaya Hai",
    "PARTIAL_BULLISH_ALIGNMENT": "5m+1m Upar · 3m Confirm Baki",
    "PARTIAL_BEARISH_ALIGNMENT": "5m+1m Neeche · 3m Confirm Baki",
    "EARLY_BULLISH_IMPULSE_UNCONFIRMED_5M": "Chhoti Tezi Shuru · 5m Confirm Baki",
    "EARLY_BEARISH_IMPULSE_UNCONFIRMED_5M": "Chhoti Mandi Shuru · 5m Confirm Baki",
    "ANCHOR_WITH_3M_DIVERGENCE_FRICTION": "5m Theek · 3m Me Option Sath Nahi",
    "HIGHER_TF_DIVERGENCE_CAUTION": "5m Me Trap Risk · Savdhaan Raho",
    "CONFLICTING_HIGHER_TIMEFRAMES": "5m Aur 3m Alag Disha Me · Side Raho",
    "MULTI_TF_RANGE_COMPRESSION": "Market Ek Jagah Ruka · Option Gal Raha",
    "VOLATILITY_EXPANSION_UNSTABLE": "Bahut Tez Halchal · Risky Zone",
    "CHOPPY_NO_CLEAR_ALIGNMENT": "Bina Disha Ka Market · Side Raho",
    "DEGRADED_TIMEFRAME_DATA": "Data Issue · Abhi Wait Karo",
}

DIVERGENCE_TAGS: dict[str, str] = {
    "CONFIRMED_BULLISH_ALIGNMENT": "Spot Aur CE Sath Chal Rahe",
    "CONFIRMED_BEARISH_ALIGNMENT": "Spot Aur PE Sath Chal Rahe",
    "SPOT_UP_CE_LAGGING": "Spot Upar · Par CE Peeche Hai (Trap)",
    "SPOT_DOWN_PE_LAGGING": "Spot Neeche · Par PE Peeche Hai (Trap)",
    "OPTIONS_LEADING_BULLISH": "Spot Ruka Hai · CE Pehle Bhaga",
    "OPTIONS_LEADING_BEARISH": "Spot Ruka Hai · PE Pehle Bhaga",
    "VOLATILITY_EXPANSION_UNCONFIRMED_BY_SPOT": "CE Aur PE Dono Jump · Achanak Halchal",
    "PREMIUM_DECAY_COMPRESSION": "CE Aur PE Dono Gir Rahe · Option Gal Raha",
    "NEUTRAL_NO_DIVERGENCE": "Normal · Spot-Option Theek Hai",
}

BREADTH_TAGS: dict[str, str] = {
    "BROAD_CE_UP_PE_DOWN": "Zyadatar CE Upar · PE Neeche",
    "BROAD_CE_DOWN_PE_UP": "Zyadatar PE Upar · CE Neeche",
    "BROAD_BOTH_UP": "CE Aur PE Dono Upar",
    "BROAD_BOTH_DOWN": "CE Aur PE Dono Neeche",
    "MIXED_BREADTH": "Mixed · Koi Ek Side Strong Nahi",
}

TRANSITION_TAGS: dict[str, str] = {
    "DIRECTIONAL_REVERSAL": "Disha Palat Gayi",
    "COMPRESSION_BREAKOUT": "Ruka Hua Market Bahar Nikla",
    "DIVERGENCE_ONSET": "Trap / Gap Shuru Hua",
    "DIVERGENCE_RESOLUTION": "Trap Khatam · Sync Wapas",
    "DIRECTIONAL_EMERGENCE": "Naya Trend Shuru",
    "TREND_EXHAUSTION_TO_NEUTRAL": "Move Thanda Pad Gaya",
    "DATA_DEGRADATION": "Data Kharab Hua",
    "DATA_RECOVERY": "Data Theek Hua",
    "REGIME_SHIFT": "Market Ka Mood Badla",
}

POSTURE_TAGS: dict[str, str] = {
    "OBSERVE_ALIGNED_STRUCTURE": "Sab Match Ho Raha Hai · Dhyan Se Dekho",
    "OBSERVE_ALIGNED_WITH_DECAY_DRAG": "Disha Theek Hai · Par Option Dheema Hai",
    "OBSERVE_WITH_CAUTION_DIVERGENT_LEG": "Savdhaan · Ek Side Sath Nahi De Rahi",
    "OBSERVE_HIGHER_TF_ANCHOR_1M_PAUSING": "Bada Timeframe Strong · 1m Ruk Raha",
    "OBSERVE_PULLBACK_WAIT_FOR_1M_RESOLUTION": "1m Wapas Aaya Hai · Clear Hone Do",
    "OBSERVE_WITH_CAUTION_3M_DIVERGENCE": "3m Me Option Sath Nahi · Dhyan Rakho",
    "OBSERVE_WAIT_FOR_3M_CONFIRMATION": "3m Confirm Hone Ka Wait Karo",
    "OBSERVE_EARLY_IMPULSE_AWAIT_5M": "Shuruati Move · 5m Confirm Baki",
    "STAND_ASIDE_5M_DIVERGENCE": "Side Raho · 5m Me Trap Risk Hai",
    "STAND_ASIDE_HIGHER_TF_CONFLICT": "Side Raho · 5m Aur 3m Alag Hain",
    "STAND_ASIDE_DECAY_COMPRESSION": "Side Raho · Option Gal Raha Hai",
    "STAND_ASIDE_VOLATILITY_UNSTABLE": "Side Raho · Risky Upar-Neeche",
    "STAND_ASIDE_NO_CLEAR_EDGE": "Side Raho · Koi Pakki Disha Nahi",
    "STAND_ASIDE_DATA_DEGRADED": "Side Raho · Data Issue Hai",
}

OI_LEG_TAGS: dict[str, str] = {
    "LONG_BUILDUP": "Naye Buyers Aa Rahe",
    "SHORT_BUILDUP": "Naye Sellers Dabaa Rahe",
    "SHORT_COVERING": "Sellers Bhaag Rahe",
    "LONG_UNWINDING": "Buyers Nikal Rahe",
    "OI_FLAT": "OI Shant Hai",
}

OI_SCENARIO_TAGS: dict[str, str] = {
    "BULLISH_OI_SUPPORT": "Neeche Support Ban Raha · Upar Kharidari",
    "BULLISH_OI_WRITER_SUPPORT": "PE Sellers Strong · Neeche Support Hai",
    "BULLISH_OI_SHORT_COVERING": "CE Sellers Bhaag Rahe · Upar Khinchav",
    "BEARISH_OI_PRESSURE": "Upar Rukawat Ban Rahi · Neeche Dabav",
    "BEARISH_OI_WRITER_RESISTANCE": "CE Sellers Strong · Upar Rukawat Hai",
    "BEARISH_OI_SHORT_COVERING": "PE Sellers Bhaag Rahe · Neeche Khinchav",
    "RANGE_WRITING_BOTH_SIDES": "Dono Side Selling · Market Phasega",
    "VOLATILE_BOTH_SIDES_ACTIVE": "Dono Side Halchal · Jhatke Aa Sakte Hain",
    "UNWINDING_COOLOFF": "Dono Side Positions Kat Rahi · Thanda Market",
    "OI_QUIET": "OI Me Khas Badlav Nahi · Shant Hai",
    "MIXED_OI_CONTEXT": "OI Mixed Hai · Price Pe Dhyan Do",
    "EXCLUDED_1M_CADENCE": "1m Me OI Nahi Dekhte (1 Min Update Speed)",
    "NO_OI_DATA": "Is Bar Me OI Data Nahi Mila",
}


def tag_regime(label: Any) -> str:
    key = str(label or "").strip()
    return REGIME_TAGS.get(key, key or "--")


def tag_alignment(state: Any) -> str:
    key = str(state or "").strip()
    return ALIGNMENT_TAGS.get(key, key or "--")


def tag_divergence(div_type: Any) -> str:
    key = str(div_type or "").strip()
    return DIVERGENCE_TAGS.get(key, key or "--")


def tag_breadth(cluster_state: Any) -> str:
    key = str(cluster_state or "").strip()
    return BREADTH_TAGS.get(key, key or "--")


def tag_transition(trans_type: Any) -> str:
    key = str(trans_type or "").strip()
    return TRANSITION_TAGS.get(key, key or "--")


def tag_posture(posture: Any) -> str:
    key = str(posture or "").strip()
    return POSTURE_TAGS.get(key, key or "--")


def tag_oi_leg(state: Any) -> str:
    key = str(state or "").strip()
    return OI_LEG_TAGS.get(key, key or "--")


def tag_oi_scenario(code: Any) -> str:
    key = str(code or "").strip()
    return OI_SCENARIO_TAGS.get(key, key or "--")
