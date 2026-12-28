"""Bump Market Brain version, update cache-bust tags, and sync cloudflare_pages_dist.

Usage:
  python scripts/bump_version.py patch "Short change summary"
  python scripts/bump_version.py minor "Added new feature"
  python scripts/bump_version.py major "Full redesign"
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION.json"
DIST_DIR = ROOT / "cloudflare_pages_dist"
IST = timezone(timedelta(hours=5, minutes=30))


def bump_semver(version: str, part: str) -> str:
    major, minor, patch = (int(x) for x in version.strip().split("."))
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def main() -> None:
    part = sys.argv[1].lower() if len(sys.argv) > 1 else "patch"
    if part not in ("major", "minor", "patch"):
        raise SystemExit("Usage: python scripts/bump_version.py [major|minor|patch] \"note\"")
    note = sys.argv[2].strip() if len(sys.argv) > 2 else "Updated dashboard"

    data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    old_ver = data["version"]
    new_ver = bump_semver(old_ver, part)
    now_ist = datetime.now(IST)

    data["version"] = new_ver
    data["updated_at"] = now_ist.isoformat(timespec="seconds")
    data["note"] = note
    data.setdefault("history", []).append({
        "version": new_ver,
        "date": now_ist.strftime("%Y-%m-%d"),
        "note": note,
    })
    VERSION_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    # Update cache-bust query strings and fallback label in dashboard.html
    html_path = ROOT / "web" / "templates" / "dashboard.html"
    html = html_path.read_text(encoding="utf-8")
    html = re.sub(r'\?v=[0-9]+\.[0-9]+\.[0-9]+', f'?v={new_ver}', html)
    html = re.sub(r'id="appVersionBadge">v[0-9]+\.[0-9]+\.[0-9]+<', f'id="appVersionBadge">v{new_ver}<', html)
    html_path.write_text(html, encoding="utf-8")

    # Sync cloudflare_pages_dist
    (DIST_DIR / "static").mkdir(parents=True, exist_ok=True)
    dist_html = html.replace('href="/static/', 'href="./static/').replace('src="/static/', 'src="./static/')
    dist_html = dist_html.replace('href="/guide"', 'href="./guide.html"')
    (DIST_DIR / "index.html").write_text(dist_html, encoding="utf-8")
    shutil.copy2(ROOT / "web" / "static" / "dashboard.css", DIST_DIR / "static" / "dashboard.css")

    js_text = (ROOT / "web" / "static" / "dashboard.js").read_text(encoding="utf-8")
    js_text = js_text.replace(
        '$("hlApi").textContent = "UNREACHABLE";\n      $("hlApi").className = "mono bad";',
        '$("hlApi").textContent = "STATIC HOST (NO BACKEND)";\n      $("hlApi").className = "mono warn";\n      $("hlMode").textContent = "SIMULATOR";\n      $("hlExec").textContent = "LOCKED (READ-ONLY)";\n      $("hlDb").textContent = "LOCALSTORAGE ONLY";\n      $("hlFeed").textContent = "CLIENT PREVIEW";\n      $("hlSession").textContent = "09:15-15:30 IST";',
    )
    (DIST_DIR / "static" / "dashboard.js").write_text(js_text, encoding="utf-8")
    shutil.copy2(VERSION_FILE, DIST_DIR / "VERSION.json")

    guide_src = ROOT / "mobile_setup_guide.html"
    if guide_src.exists():
        shutil.copy2(guide_src, DIST_DIR / "guide.html")

    print(f"Bumped version: v{old_ver} -> v{new_ver}")
    print(f"Synced cloudflare_pages_dist/ with VERSION.json")


if __name__ == "__main__":
    main()
