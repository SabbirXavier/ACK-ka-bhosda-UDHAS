import sqlite3
import json
from datetime import datetime, timezone

from intelligence.combined_engine import analyze_combined

DB = "market_brain.db"
LIMIT = 1200

db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
db.row_factory = sqlite3.Row

rows = db.execute("""
    SELECT timestamp, spot_price, expiry, market_data
    FROM market_snapshots
    WHERE underlying = 'NIFTY'
    ORDER BY id DESC
    LIMIT ?
""", (LIMIT,)).fetchall()

db.close()

if not rows:
    raise SystemExit("FAIL: No NIFTY snapshots found.")

snapshots = []

for row in reversed(rows):
    data = json.loads(row["market_data"])
    quotes = data.get("quotes") or []
    spot = row["spot_price"]

    if spot is None and quotes:
        spot = quotes[0].get("ltp")

    contracts = []
    for item in data.get("option_chain") or []:
        contracts.append({
            "strike": item.get("strike"),
            "option_type": item.get("option_type"),
            "expiry": item.get("expiry"),
            "ltp": item.get("ltp"),
            "open_interest": item.get("open_interest"),
        })

    snapshots.append({
        "timestamp": row["timestamp"],
        "spot": spot,
        "contracts": contracts,
    })

latest = snapshots[-1]
result = analyze_combined(
    snapshots,
    current_time=datetime.now(timezone.utc),
)

print("ENGINE STATUS:", result.get("status"))
print("SNAPSHOTS LOADED:", len(snapshots))
print("LATEST TIMESTAMP:", latest["timestamp"])
print("LATEST SPOT:", latest["spot"])
print("LATEST CONTRACTS:", len(latest["contracts"]))
print("COMBINED CONTRACTS:", len(result.get("contracts", {})))
print("SPOT RESEARCH:", result.get("spot"))
print("OI STATUS:", result.get("oi_status"))
print("OI ENABLED:", result.get("oi_analytics_enabled"))
print("DIRECTIONAL VERDICT ENABLED:", result.get("directional_verdict_enabled"))
print("ALERTS ENABLED:", result.get("alerts_enabled"))

contracts = result.get("contracts", {})
oi_items = [v["oi"] for v in contracts.values() if v.get("oi")]

print("OI CONTRACT MATCHES:", len(oi_items))
print("OI FRESH:", sum(x.get("freshness") == "FRESH" for x in oi_items))
print("OI DELAYED:", sum(x.get("freshness") == "DELAYED" for x in oi_items))
print("OI STALE:", sum(x.get("freshness") == "STALE" for x in oi_items))
print("OI UNAVAILABLE:", sum(x.get("freshness") == "UNAVAILABLE" for x in oi_items))

print("5M OI REFERENCES:", sum(
    x.get("lookbacks", {}).get("5m", {}).get("status") == "OK"
    for x in oi_items
))
print("10M OI REFERENCES:", sum(
    x.get("lookbacks", {}).get("10m", {}).get("status") == "OK"
    for x in oi_items
))

if result.get("directional_verdict_enabled") is not False:
    raise SystemExit("FAIL: Directional verdict must remain disabled.")

print("SAFETY CHECK: PASS")
