import json

from core.historical_price_engine import HistoricalPriceEngine


TRADE_DATE = "2026-12-23"

engine = HistoricalPriceEngine()

price_report = engine.build_price_response_report(TRADE_DATE)

if price_report.get("status") != "OK":
    print("PRICE REPORT STATUS:", price_report.get("status"))
    print("REASON:", price_report.get("reason"))
    raise SystemExit(1)

persistence = engine.build_premium_persistence_report(price_report)

print("\n========== HISTORICAL PREMIUM PERSISTENCE ==========")
print("Trade date:", persistence["trade_date"])
print("Interval:", persistence["interval"])
print("Spot candles:", price_report["spot_candles"])
print("Option contracts:", price_report["option_contracts"])
print("Nearby observations:", price_report["nearby_observation_count"])

print("\n========== OBSERVATION COUNTS ==========")
for key in (
    "active_observations",
    "inactive_observations",
    "tied_observations",
    "timestamp_gap_breaks",
    "inactive_breaks",
    "total_streaks",
):
    print(f"{key}: {persistence[key]}")

print("\n========== CATEGORY PERSISTENCE ==========")
for category, stats in persistence["summary"].items():
    print(f"\n{category}")
    for key, value in stats.items():
        print(f"  {key}: {value}")

print("\n========== RECONCILIATION ==========")
summary_total = sum(
    stats["total_observations"]
    for stats in persistence["summary"].values()
)
print("Active observations:", persistence["active_observations"])
print("Summary observations:", summary_total)
print("Reconciliation:", "PASS" if summary_total == persistence["active_observations"] else "FAIL")

output_path = "logs/premium_persistence_2026-12-23.json"
with open(output_path, "x", encoding="utf-8") as file:
    json.dump(persistence, file, indent=2)

print("\nSaved report:", output_path)
