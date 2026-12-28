import getpass
import json
from datetime import datetime, timezone
from pathlib import Path

from config import settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient
from core.data_parser import parse_quotes, unwrap_data


QUOTE_ENDPOINT = (
    "script-details/1.0/quotes/neosymbol/nse_cm|Nifty 50/all"
)
OPTION_ENDPOINT = "market-data/1.0/watchlist/option-chain"

OPTION_PARAMS = {
    "exchange": "nse_fo",
    "underlying": "NIFTY",
    "instrument_type": "option",
    "count": 40,
}


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def extract_contracts(payload):
    data = unwrap_data(payload)

    if not isinstance(data, dict):
        raise ValueError("Unexpected raw option-chain structure.")

    common = data.get("common_data") or {}
    expiry_default = common.get("expiryDt")

    instrument_keys = (
        "symbol", "neoSymbol", "strikePrice", "strkPrc",
        "optionType", "optType", "expiry", "exp", "moneyness",
    )
    quote_keys = (
        "ltp", "open", "high", "low", "close", "prevClose", "pc", "volume", "vol", "bid", "ask",
    )
    oi_keys = ("current", "cur", "previous", "prev", "change", "chg", "changePct", "chgPct")

    result = []

    for option_type, records in (
        ("CE", data.get("call", [])),
        ("PE", data.get("put", [])),
    ):
        if not isinstance(records, list):
            raise ValueError(
                f"Invalid {option_type} record collection."
            )

        for item in records:
            if not isinstance(item, dict):
                continue

            instrument = item.get("instrument", item.get("inst"))
            quote = item.get("quote")
            oi = item.get("openInterest", item.get("oi"))

            if not isinstance(instrument, dict):
                continue
            if not isinstance(quote, dict):
                continue

            strike = number(
                instrument.get(
                    "strikePrice", instrument.get("strkPrc")
                )
            )
            if strike is None:
                continue

            expiry = instrument.get(
                "expiry", instrument.get("exp", expiry_default)
            )

            result.append({
                "collection_type": option_type,
                "strike": strike,
                "expiry": str(expiry) if expiry is not None else None,
                "instrument": {
                    key: instrument[key]
                    for key in instrument_keys if key in instrument
                },
                "quote": {
                    key: quote[key]
                    for key in quote_keys if key in quote
                },
                "openInterest": {
                    key: oi[key]
                    for key in oi_keys
                    if isinstance(oi, dict) and key in oi
                },
            })

    return result

def main():
    if settings.trading_mode != "PAPER":
        raise RuntimeError("Audit requires TRADING_MODE=PAPER.")

    if settings.is_live_execution_authorized:
        raise RuntimeError("Live execution must remain disabled.")

    required = (
        settings.neo_consumer_key,
        settings.neo_mobile_number,
        settings.neo_ucc,
    )
    if not all(required):
        raise RuntimeError("Required Kotak credentials are missing.")

    mpin = getpass.getpass("Enter Kotak MPIN: ")
    totp = getpass.getpass("Enter current 6-digit TOTP: ")

    authenticator = KotakAuthenticator(
        consumer_key=settings.neo_consumer_key,
        mobile_number=settings.neo_mobile_number,
        ucc=settings.neo_ucc,
        mpin=mpin,
    )

    api = None

    try:
        session = authenticator.authenticate(totp)

        api = KotakAPIClient(
            access_token=settings.neo_consumer_key,
            session=session,
            access_base_url=session.base_url,
        )

        quote_payload = api.get(
            QUOTE_ENDPOINT,
            auth_type="access",
        )
        quotes = parse_quotes(quote_payload)

        aliases = {
            value.strip().casefold()
            for value in settings.nifty_symbol_aliases
        }

        spots = [
            quote for quote in quotes
            if quote.symbol.strip().casefold() in aliases
            and number(quote.ltp) is not None
            and number(quote.ltp) > 0
        ]

        if not spots:
            raise RuntimeError("No valid NIFTY spot quote found.")

        spot = float(spots[0].ltp)

        option_payload = api.get(
            OPTION_ENDPOINT,
            auth_type="access",
            params=OPTION_PARAMS,
        )

        contracts = extract_contracts(option_payload)

        if not contracts:
            raise RuntimeError(
                "No raw CE/PE contracts found in the response."
            )

        expiries = sorted({
            item["expiry"] for item in contracts if item["expiry"]
        })
        if not expiries:
            raise RuntimeError("No expiry information found.")

        if len(expiries) != 1:
            raise RuntimeError(
                "Multiple expiries found; refusing ambiguous selection: "
                + ", ".join(expiries)
            )

        selected_expiry = expiries[0]
        expiry_contracts = [
            item for item in contracts
            if item["expiry"] == selected_expiry
        ]

        strikes = sorted({
            item["strike"] for item in expiry_contracts
        })

        atm = min(strikes, key=lambda value: abs(value - spot))
        atm_index = strikes.index(atm)

        if atm_index < 2 or atm_index + 2 >= len(strikes):
            raise RuntimeError(
                "ATM is too close to the option-chain boundary "
                "for a complete ATM±2 audit."
            )

        selected_strikes = strikes[atm_index - 2:atm_index + 3]

        if len(selected_strikes) != 5:
            raise RuntimeError(
                "Insufficient strikes for ATM±2 audit. "
                f"Found {len(selected_strikes)}; expected 5."
            )

        selected = [
            item for item in expiry_contracts
            if item["strike"] in selected_strikes
        ]

        selected.sort(
            key=lambda item: (item["strike"], item["collection_type"])
        )

        if len(selected) != 10:
            raise RuntimeError(
                f"Expected 10 contracts; received {len(selected)}."
            )

        pairing = {}
        for strike in selected_strikes:
            legs = {
                item["collection_type"]
                for item in selected
                if item["strike"] == strike
            }
            pairing[str(strike)] = {
                "CE_present": "CE" in legs,
                "PE_present": "PE" in legs,
                "complete": legs == {"CE", "PE"},
            }

        missing_pairs = [
            strike for strike, status in pairing.items()
            if not status["complete"]
        ]

        duplicate_legs = []
        for strike in selected_strikes:
            for side in ("CE", "PE"):
                count = sum(
                    1 for item in selected
                    if item["strike"] == strike
                    and item["collection_type"] == side
                )
                if count != 1:
                    duplicate_legs.append(
                        f"{strike}:{side}={count}"
                    )

        if duplicate_legs:
            raise RuntimeError(
                "Missing or duplicate option legs: "
                + ", ".join(duplicate_legs)
            )

        if missing_pairs:
            raise RuntimeError(
                "Incomplete CE/PE pairs at strikes: "
                + ", ".join(missing_pairs)
                + ". No audit file saved."
            )

        capture = {
            "audit_type": "KOTAK_RAW_OPTION_CHAIN_FIELD_AUDIT",
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "spot_symbol": spots[0].symbol,
            "spot_ltp": spot,
            "selected_expiry": selected_expiry,
            "atm_strike": atm,
            "selected_strikes": selected_strikes,
            "contract_count": len(selected),
            "pairing_validation": pairing,
            "missing_pair_strikes": missing_pairs,
            "all_selected_pairs_complete": not missing_pairs,
            "contracts": selected,
            "notes": [
                "Raw selected instrument, quote and openInterest objects preserved.",
                "No authentication headers, tokens, cookies or positions captured.",
                "Field meanings have not been independently verified.",
            ],
        }

        output_dir = Path("logs")
        output_dir.mkdir(parents=True, exist_ok=True)

        filename = (
            "option_chain_raw_audit_"
            + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + ".json"
        )
        output_path = output_dir / filename

        output_path.write_text(
            json.dumps(capture, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        print("RAW AUDIT CAPTURE SUCCESSFUL")
        print("File:", output_path)
        print("Spot:", spot)
        print("ATM:", atm)
        print("Expiry:", selected_expiry)
        print("Selected strikes:", selected_strikes)
        print("Captured contracts:", len(selected))
        print("Complete CE/PE pairs:", len(selected_strikes) - len(missing_pairs))
        print("Missing pair strikes:", missing_pairs or "None")

        for item in selected:
            print(
                item["strike"],
                item["collection_type"],
                "quote_keys=", sorted(item["quote"].keys()),
                "oi_keys=", sorted(item["openInterest"].keys()),
            )

    finally:
        if api is not None:
            api.http.close()

        authenticator.clear_session()
        authenticator.mpin = ""
        authenticator.http.close()


if __name__ == "__main__":
    main()
