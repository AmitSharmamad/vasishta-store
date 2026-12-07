"""Pack every package version into its .agent file and rebuild the catalog.

    python tools/pack.py            pack, then write catalog.json
    python tools/pack.py --check    change nothing; fail if dist/ or catalog.json would differ

A .agent file is a zip of the version's manifest.json and service/service.json.
The packed manifest gains a `files` map giving each file's sha256, which the
installer checks. The zip is built the same way every time (fixed order, fixed
timestamps, no extra fields), so the same sources always give the same bytes
and the same sha256. catalog.json lists each package once, at its highest
version, with the file's size and sha256.
"""

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ROOT / "packages"
DIST = ROOT / "dist"
LIMIT = 64 * 1024 * 1024  # what the installer accepts, unpacked
EPOCH = (1980, 1, 1, 0, 0, 0)
NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
VERSION = re.compile(r"^\d+(\.\d+)*$")


def sha(data):
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def problems(manifest, service, folder):
    """What would make the installer refuse this version."""
    found = []
    if not NAME.match(str(manifest.get("name", ""))) or manifest.get("name") != folder.parent.name:
        found.append("name is not the package folder's")
    if not VERSION.match(str(manifest.get("version", ""))) or manifest.get("version") != folder.name:
        found.append("version is not the version folder's")
    if not manifest.get("description"):
        found.append("no description")
    if set(manifest) - {"name", "version", "description", "service", "app", "files"}:
        found.append("unknown manifest fields")
    config, auth, documents = service.get("config") or {}, service.get("auth") or {}, service.get("documents") or []
    if not str(config.get("url", "")).startswith("https://") or "{" in str(config.get("url")):
        found.append("config.url is not a fixed https address")
    if not auth.get("type") or not auth.get("allowed_hosts") or not all(auth["allowed_hosts"]):
        found.append("auth has no type or no allowed hosts")
    if not documents:
        found.append("no documents")
    keys = [d.get("key") for d in documents]
    if len(keys) != len(set(keys)):
        found.append("duplicate document keys")
    for d in documents:
        if not all(isinstance(d.get(f), str) and d.get(f) for f in ("key", "searchable", "content")):
            found.append(f"document {d.get('key')} lacks key, searchable or content")
            break
        if not isinstance(d.get("hitl"), bool) or not d.get("label"):
            found.append(f"document {d.get('key')} lacks hitl or label")
            break
    return found


def packed(folder):
    """One version as the bytes of its .agent file, and its catalog row."""
    manifest = json.loads((folder / "manifest.json").read_text())
    service_bytes = (folder / manifest["service"]).read_bytes()
    service = json.loads(service_bytes)
    found = problems(manifest, service, folder)
    if len(service_bytes) > LIMIT - 4096:
        found.append(f"{len(service_bytes) / 1e6:.0f} MB unpacked is over the installer's 64 MB")
    if found:
        raise ValueError("; ".join(found))
    full = {**manifest, "files": {manifest["service"]: sha(service_bytes)}}
    manifest_bytes = (json.dumps(full, indent=2, ensure_ascii=False) + "\n").encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, data in (("manifest.json", manifest_bytes), (manifest["service"], service_bytes)):
            entry = zipfile.ZipInfo(path, EPOCH)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, data)
    data = buffer.getvalue()
    file = f"dist/{manifest['name']}-{manifest['version']}.agent"
    icon = folder.parent / "icon.svg"
    row = {
        "name": manifest["name"],
        "version": manifest["version"],
        "description": manifest["description"],
        "icon": str(icon.relative_to(ROOT)) if icon.exists() else None,
        "service": {
            "auth": service["auth"]["type"],
            "documents": len(service["documents"]),
            "asks_first": sum(1 for d in service["documents"] if d["hitl"]),
        },
        "app": None,
        "file": file,
        "bytes": len(data),
        "sha256": sha(data),
    }
    return data, row


def order(version):
    return tuple(int(part) for part in version.split("."))


def main():
    check = "--check" in sys.argv
    latest, failed, stale = {}, 0, 0
    for folder in sorted(PACKAGES.glob("*/*/")):
        if not (folder / "manifest.json").exists():
            continue
        try:
            data, row = packed(folder)
        except (ValueError, KeyError, FileNotFoundError) as error:
            failed += 1
            print(f"{folder.relative_to(ROOT)}: REFUSED: {error}")
            continue
        target = ROOT / row["file"]
        if not target.exists() or target.read_bytes() != data:
            stale += 1
            if not check:
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(data)
        if row["name"] not in latest or order(row["version"]) > order(latest[row["name"]]["version"]):
            latest[row["name"]] = row
    catalog = json.dumps({"packages": [latest[name] for name in sorted(latest)]}, indent=2, ensure_ascii=False) + "\n"
    catalog_path = ROOT / "catalog.json"
    if catalog_path.read_text() != catalog:
        stale += 1
        if not check:
            catalog_path.write_text(catalog)
    total = sum(row["bytes"] for row in latest.values())
    print(f"{len(latest)} packages, {total / 1e6:.1f} MB packed, {failed} refused, {stale} {'out of date' if check else 'written'}")
    sys.exit(1 if failed or (check and stale) else 0)


if __name__ == "__main__":
    main()
