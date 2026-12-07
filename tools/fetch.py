"""Fetch each service's source files from the vendor.

    python tools/fetch.py [name ...]      every service in services.yaml, or the ones named

Each source in services.yaml names a `url` and the `file` it is kept as under
sources/<name>/. What was fetched is recorded beside it in source.json: the
URL, the day, the size and the sha256, so a later fetch shows what changed.
A file already there is kept unless --refresh is given.
"""

import datetime
import hashlib
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "sources"
LIMIT = 80_000_000


def fetch(job):
    name, source, refresh = job
    target = SOURCES / name / source["file"]
    if "url" not in source:
        return name, source["file"], "written here" if target.exists() else "MISSING (written by hand, no url)"
    if target.exists() and not refresh:
        return name, source["file"], "kept"
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        request = urllib.request.Request(source["url"], headers={"User-Agent": "store-fetch/1.0", "Accept": "*/*"})
        with urllib.request.urlopen(request, timeout=180) as response:
            data = response.read(LIMIT)
    except Exception as error:  # noqa: BLE001 -- any failure is reported, never fatal to the rest
        return name, source["file"], f"FAILED {str(error)[:90]}"
    target.write_bytes(data)
    record_path = SOURCES / name / "source.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else {}
    record[source["file"]] = {
        "url": source["url"],
        "fetched": datetime.date.today().isoformat(),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    record_path.write_text(json.dumps(record, indent=2) + "\n")
    return name, source["file"], f"{len(data):>10} bytes"


def main():
    arguments = [a for a in sys.argv[1:] if a != "--refresh"]
    recipes = yaml.safe_load((ROOT / "services.yaml").read_text())
    jobs = [
        (name, source, "--refresh" in sys.argv)
        for name in (arguments or list(recipes))
        for source in recipes[name]["sources"]
        if source.get("url")
    ]
    # One service's files are fetched one after another, so its source.json is never written twice at once.
    by_name = {}
    for job in jobs:
        by_name.setdefault(job[0], []).append(job)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for results in pool.map(lambda group: [fetch(job) for job in group], by_name.values()):
            for name, file, outcome in results:
                print(f"{name:<22} {file:<44} {outcome}", flush=True)


if __name__ == "__main__":
    main()
