import csv
import io
import getpass
from pathlib import Path
from urllib.parse import urlparse

import requests

from config import load_settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient


def main():
    auth = None
    api = None

    try:
        settings = load_settings()

        mpin = getpass.getpass("Enter Kotak MPIN (hidden): ")
        totp = getpass.getpass("Enter current TOTP (hidden): ")

        auth = KotakAuthenticator(
            consumer_key=settings.neo_consumer_key,
            mobile_number=settings.neo_mobile_number,
            ucc=settings.neo_ucc,
            mpin=mpin,
        )

        print("Authenticating...")
        session = auth.authenticate(totp)
        print("Authentication successful.")

        api = KotakAPIClient(
            access_token=settings.neo_consumer_key,
            session=session,
            access_base_url=session.base_url,
        )

        result = api.get(
            "script-details/1.0/masterscrip/file-paths",
            auth_type="access",
        )

        paths = result.get("data", {}).get("filesPaths", [])

        print("\nAVAILABLE CSV FILES:")
        for url in paths:
            if isinstance(url, str):
                parsed = urlparse(url)
                print("-", Path(parsed.path).name)

        cm_url = next(
            (
                url for url in paths
                if isinstance(url, str)
                and urlparse(url).path.lower().endswith("/nse_cm-v1.csv")
            ),
            None,
        )

        if not cm_url:
            print("\nNSE CM CSV was not returned.")
            return

        parsed = urlparse(cm_url)

        if (
            parsed.scheme != "https"
            or parsed.hostname != "lapi.kotaksecurities.com"
            or parsed.username
            or parsed.password
        ):
            raise RuntimeError("Download URL validation failed.")

        print("\nDownloading NSE CM Master...")

        response = requests.get(cm_url, timeout=(10, 45))
        response.raise_for_status()

        if not response.content or len(response.content) > 100_000_000:
            raise RuntimeError("Invalid CSV size.")

        output = Path("data/raw/nse_cm_scripmaster.csv")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(response.content)

        reader = csv.DictReader(
            io.StringIO(response.content.decode("utf-8-sig"))
        )

        print("SAVED:", output)
        print("SIZE:", len(response.content), "bytes")
        print("COLUMNS:", reader.fieldnames)

        print("\n=== NIFTY INDEX MATCHES ===")

        count = 0

        for row in reader:
            text = " ".join(
                str(value or "") for value in row.values()
            ).upper()

            if "NIFTY 50" in text or "NIFTY50" in text:
                print({
                    key: value
                    for key, value in row.items()
                    if key in (
                        "pSymbol", "pSymbolName", "pTrdSymbol",
                        "pExchSeg", "pInstType", "pSegment",
                        "pInstrumentInfo", "pDesc"
                    )
                })
                count += 1

        print("TOTAL MATCHES:", count)

    except Exception as exc:
        print("PROBE FAILED:", type(exc).__name__, str(exc))

    finally:
        if api:
            api.http.close()
        if auth:
            auth.clear_session()
            auth.mpin = ""
            auth.http.close()


if __name__ == "__main__":
    main()
