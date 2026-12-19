"""Back up every BOOKOO firmware build the vendor OTA server still lists.

Asks the server for the version list (stable, beta and internal channels), downloads
each DFU zip that is not in the backup yet, verifies it against the server's sha256
and stores the server's release notes next to it. Never overwrites or deletes files.
Anonymous read-only requests; no account, no device serial. See docs/firmware.md.

Usage:
    python tools/fetch_firmware.py BACKUP_DIR [--model sc-ultra|sc-mini]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

API = "https://fc-mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.next.bspapp.com/firmware"
USERTYPES = (0, 1, 2)  # 0 = stable, 1 = beta (superset), 2 = internal/test (observed)


def post(endpoint: str, body: dict) -> dict:
    req = urllib.request.Request(
        f"{API}/{endpoint}", data=json.dumps(body).encode(),
        headers={"content-type": "application/json", "user-agent": "bookoo-themis-ultra-backup"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"user-agent": "bookoo-themis-ultra-backup"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def version_str(code: int) -> str:
    # 400051215 -> 4.0.5 (build 1215): MAJOR MINOR(2) PATCH(2) BUILD(4)
    s = f"{code:09d}"
    return f"{int(s[0])}.{int(s[1:3])}.{int(s[3:5])} build {s[5:]}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("backup_dir", type=Path)
    ap.add_argument("--model", default="sc-ultra")
    a = ap.parse_args()
    out = a.backup_dir / a.model
    out.mkdir(parents=True, exist_ok=True)

    versions: dict[int, set[int]] = {}
    for ut in USERTYPES:
        res = post("list", {"devmodel": a.model, "usertype": ut})
        for code in res.get("url_list", {}):
            versions.setdefault(int(code), set()).add(ut)

    for code in sorted(versions):
        detail = post("detail", {"devmodel": a.model, "usertype": max(versions[code]), "version": code})
        url = detail["url"]
        name = url.rsplit("/", 1)[1]
        if name.startswith("bk_"):  # old-style path: .../v1.0.1/bk_scale_dfu_application.zip
            name = f"{url.rsplit('/', 2)[1]}_{name}"
        dst = out / name
        meta = dst.with_suffix(".detail.json")
        if not meta.exists():
            meta.write_text(json.dumps(detail, ensure_ascii=False, indent=2))
        status = "exists"
        if not dst.exists():
            blob = get(url)
            sha = hashlib.sha256(blob).hexdigest()
            if sha != detail.get("artifact_sha256"):
                print(f"!! {name}: sha256 mismatch ({sha}), not saved")
                continue
            dst.write_bytes(blob)
            status = "downloaded"
        print(f"{code}  v{version_str(code):<18} channels {sorted(versions[code])}  {status:10}  {name}")


if __name__ == "__main__":
    main()
