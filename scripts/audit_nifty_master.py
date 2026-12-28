import csv
from collections import Counter, defaultdict
from pathlib import Path

path = Path("data/raw/nse_fo_scripmaster.csv")

def clean(row):
    return {
        str(k).strip().rstrip(";"): str(v or "").strip()
        for k, v in row.items()
        if k is not None
    }

counts = Counter()
expiries = defaultdict(Counter)
samples = defaultdict(list)
strike_counts = defaultdict(set)

with path.open("r", encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)

    print("RAW HEADER:")
    print(reader.fieldnames)

    for raw in reader:
        row = clean(raw)

        if row.get("pSymbolName", "").upper() != "NIFTY":
            continue

        if row.get("pInstType", "").upper() != "OPTIDX":
            continue

        option_type = row.get("pOptionType", "").upper()

        if option_type not in ("CE", "PE"):
            continue

        counts[option_type] += 1

        expiry = row.get("readableExpiryDate", "UNKNOWN")
        expiries[option_type][expiry] += 1

        strike = row.get("dStrikePrice", "")
        strike_counts[option_type].add(strike)

        if len(samples[option_type]) < 4:
            samples[option_type].append({
                "token": row.get("pSymbol"),
                "symbol": row.get("pTrdSymbol"),
                "type": option_type,
                "expiry_readable": expiry,
                "expiry_timestamp": row.get("pExpiryDate"),
                "strike_raw": strike,
                "permitted": row.get("iPermittedToTrade"),
            })

print("\nNIFTY OPTION COUNTS:")
print(dict(counts))

print("\nEXPIRY COUNTS:")
for option_type in ("CE", "PE"):
    print(option_type, dict(sorted(expiries[option_type].items())))

print("\nUNIQUE STRIKE COUNTS:")
for option_type in ("CE", "PE"):
    print(option_type, len(strike_counts[option_type]))

print("\nSAMPLE CONTRACTS:")
for option_type in ("CE", "PE"):
    for item in samples[option_type]:
        print(item)
