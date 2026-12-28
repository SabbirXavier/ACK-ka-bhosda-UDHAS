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

        if not all((
            settings.neo_consumer_key,
            settings.neo_mobile_number,
            settings.neo_ucc,
        )):
            raise RuntimeError("Kotak credentials are not configured.")

        mpin = getpass.getpass("Enter Kotak MPIN (hidden): ")
        totp = getpass.getpass("Enter current TOTP (hidden): ")

        if len(mpin) != 6 or not mpin.isdigit():
            raise ValueError("MPIN must contain 6 digits.")

        if len(totp) != 6 or not totp.isdigit():
            raise ValueError("TOTP must contain 6 digits.")

        auth = KotakAuthenticator(
            consumer_key=settings.neo_consumer_key,
            mobile_number=settings.neo_mobile_number,
            ucc=settings.neo_ucc,
            mpin=mpin,
        )

        print("\nAuthenticating with Kotak...")
        session = auth.authenticate(totp)
        print("Authentication successful.")

        api = KotakAPIClient(
            access_token=settings.neo_consumer_key,
            session=session,
            access_base_url=session.base_url,
        )

        print("Requesting Scrip Master file paths...")

        result = api.get(
            "script-details/1.0/masterscrip/file-paths",
            auth_type="access",
        )

        data = result.get("data", {})
        paths = data.get("filesPaths", [])

        if not isinstance(paths, list):
            raise RuntimeError("Unexpected Scrip Master response.")

        nse_fo_url = next(
            (
                url for url in paths
                if isinstance(url, str)
                and urlparse(url).path.lower().endswith("/nse_fo.csv")
            ),
            None,
        )

        if not nse_fo_url:
            raise RuntimeError("NSE F&O CSV URL was not returned.")

        parsed = urlparse(nse_fo_url)

        if (
            parsed.scheme != "https"
            or parsed.hostname != "lapi.kotaksecurities.com"
            or parsed.username
            or parsed.password
        ):
            raise RuntimeError("Scrip Master download URL failed validation.")

        print("NSE F&O file identified.")
        print("Downloading CSV...")

        response = requests.get(
            nse_fo_url,
            timeout=(10, 45),
        )
        response.raise_for_status()

        content = response.content

        if not content or len(content) > 100_000_000:
            raise RuntimeError("CSV is empty or exceeds the safety limit.")

        output = Path("data/raw/nse_fo_scripmaster.csv")
        output.write_bytes(content)

        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))

        headers = reader.fieldnames or []

        if not headers:
            raise RuntimeError("CSV column headers are missing.")

        print("\nCSV downloaded successfully.")
        print("File:", output)
        print("Size:", len(content), "bytes")
        print("\nACTUAL CSV COLUMNS:")
        for column in headers:
            print("-", column)

        print("\nFIRST FIVE NIFTY RECORDS:")

        count = 0

        for row in reader:
            searchable = " ".join(
                str(value or "") for value in row.values()
            ).upper()

            if "NIFTY" in searchable:
                print(row)
                count += 1

                if count >= 5:
                    break

        print("\nNIFTY sample records:", count)

        if count == 0:
            print("No NIFTY records found in the sample scan.")

    except Exception as exc:
        print("\nPROBE FAILED:", type(exc).__name__, str(exc))

    finally:
        if api is not None:
            api.http.close()

        if auth is not None:
            auth.clear_session()
            auth.mpin = ""
            auth.http.close()


if __name__ == "__main__":
    main()
