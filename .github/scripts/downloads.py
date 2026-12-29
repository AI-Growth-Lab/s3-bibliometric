"""Total PyPI downloads of s3-bibliometric (without mirror sites), for the badge and the guide.

pypistats.org keeps 180 days, so every day is also kept in history.json and the total goes on
growing. Usage: python downloads.py FOLDER  (reads and writes history.json, writes badge.json).
"""
import json
import sys
import urllib.request
from pathlib import Path

URL = "https://pypistats.org/api/packages/s3-bibliometric/overall?mirrors=false"


def update(folder: Path, rows: list) -> int:
    f = folder / "history.json"
    days = json.loads(f.read_text()) if f.exists() else {}
    days.update({r["date"]: int(r["downloads"]) for r in rows if r["category"] == "without_mirrors"})
    if not days:
        raise SystemExit("No download data received; keeping the old number.")
    total = sum(days.values())
    folder.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(dict(sorted(days.items())), indent=1) + "\n")
    (folder / "badge.json").write_text(json.dumps(
        {"schemaVersion": 1, "label": "S3 downloads", "message": f"{total:,}", "color": "0f6b74"}) + "\n")
    return total


if __name__ == "__main__":
    req = urllib.request.Request(URL, headers={"User-Agent": "s3-bibliometric-badge"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)["data"]
    print("Total downloads:", update(Path(sys.argv[1]), data))
