"""Optional, server-side Firebase Realtime Database mirror for compact Market Brain summaries."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_DB_URL = "https://market-brain-70a42-default-rtdb.firebaseio.com"


def _load_service_account_token(sa_path: str) -> str | None:
    """Exchange a service account JSON for an OAuth2 bearer token if google-auth is installed."""
    try:
        from google.oauth2 import service_account  # type: ignore
        from google.auth.transport.requests import Request  # type: ignore
    except ImportError:
        return None

    scopes = [
        "https://www.googleapis.com/auth/firebase.database",
        "https://www.googleapis.com/auth/userinfo.email",
    ]
    creds = service_account.Credentials.from_service_account_file(sa_path, scopes=scopes)
    creds.refresh(Request())
    return creds.token


def push_moment_summary(
    trade_date: str,
    moment_key: str,
    payload: dict[str, Any],
    *,
    db_url: str | None = None,
    service_account_json: str | None = None,
    timeout_s: float = 5.0,
) -> dict[str, Any]:
    """Push compact summary + guide snapshot to Firebase RTDB (server-side only)."""
    url_base = (db_url or os.getenv("FIREBASE_DB_URL") or DEFAULT_DB_URL).rstrip("/")
    sa_file = service_account_json or os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON") or ""

    if not sa_file or not Path(sa_file).exists():
        return {
            "ok": False,
            "skipped": True,
            "reason": "FIREBASE_SERVICE_ACCOUNT_JSON missing; RTDB rules block unauthenticated writes.",
        }

    token = _load_service_account_token(sa_file)
    if not token:
        return {
            "ok": False,
            "skipped": True,
            "reason": "Install google-auth to sign Firebase service-account requests.",
        }

    safe_key = moment_key.replace(":", "_").replace(".", "_")
    compact = {
        "trade_date": trade_date,
        "moment": moment_key,
        "matched_ist_label": payload.get("matched_ist_label"),
        "selected_expiry": payload.get("selected_expiry"),
        "moment_summary": payload.get("moment_summary"),
        "oi_guide_ladder": {
            "status": (payload.get("oi_guide_ladder") or {}).get("status"),
            "spot": (payload.get("oi_guide_ladder") or {}).get("spot"),
            "atm": (payload.get("oi_guide_ladder") or {}).get("atm"),
            "verdict": (payload.get("oi_guide_ladder") or {}).get("verdict"),
            "logic": (payload.get("oi_guide_ladder") or {}).get("logic"),
        },
    }

    endpoint = f"{url_base}/market_brain/sessions/{trade_date}/moments/{safe_key}.json"
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(compact).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return {"ok": True, "status": resp.status, "path": endpoint}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "error": exc.read().decode("utf-8", errors="replace")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
