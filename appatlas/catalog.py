"""One static catalog per platform, signed with OpenSSH, so no extra dependency.

<dir>/<platform>/index.json        sequence, expiry, entries (digests) and revocations
<dir>/<platform>/index.json.sig
<dir>/<platform>/cards/<sha256>.kbcard
Clients download only the index and the cards of the apps they ask for.
"""

import json
import shutil
import subprocess
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import package, schema, status

NAMESPACE = "kb-appatlas"
MAX_INDEX = 4_000_000


def now():
    return datetime.now(timezone.utc)


def publish(directory, platform, packages, key, revoked=(), days=90):
    base = Path(directory) / platform
    (base / "cards").mkdir(parents=True, exist_ok=True)
    index_path = base / "index.json"
    old = json.loads(index_path.read_bytes()) if index_path.exists() else None
    entries = {(e["id"], e["version"]): e for e in old["entries"]} if old else {}
    for data in packages:
        item = package.load(data)
        card = item["card"]
        if card["platform"] != platform:
            raise schema.CardError("card belongs to another platform catalog")
        unproven = status.missing_evidence(card, item["receipts"])
        if unproven:
            raise schema.CardError(f"no native evidence for: {', '.join(unproven)}")
        previous = entries.get((card["id"], card["version"]))
        if previous and previous["sha256"] != item["sha256"]:
            raise schema.CardError("published versions are immutable")
        (base / "cards" / f"{item['sha256']}.kbcard").write_bytes(data)
        entries[(card["id"], card["version"])] = {
            "id": card["id"], "version": card["version"], "app": card["app"]["id"],
            "sha256": item["sha256"]}
    gone = {tuple(r) for r in (old["revoked"] if old else [])} | {tuple(r) for r in revoked}
    index = {
        "format": "kb-catalog/1",
        "platform": platform,
        "sequence": old["sequence"] + 1 if old else 1,
        "expires": (now() + timedelta(days=days)).isoformat(timespec="seconds"),
        "entries": [entries[k] for k in sorted(entries)],
        "revoked": sorted(gone),
    }
    index_path.write_bytes(schema.canonical(index))
    (base / "index.json.sig").unlink(missing_ok=True)
    subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", NAMESPACE, str(index_path)],
                   check=True, capture_output=True)
    return index


def fetch(source, relative, limit):
    """source: https URL or local directory."""
    if str(source).startswith("https://"):
        with urllib.request.urlopen(f"{str(source).rstrip('/')}/{relative}", timeout=30) as reply:
            data = reply.read(limit + 1)
    elif "://" in str(source):
        raise schema.CardError("only https or a local directory")
    else:
        with open(Path(source) / relative, "rb") as handle:
            data = handle.read(limit + 1)
    if len(data) > limit:
        raise schema.CardError("download too large")
    return data


def signed(index, signature, allowed_signers, identity):
    if not shutil.which("ssh-keygen"):
        raise schema.CardError("ssh-keygen is required to check catalog signatures")
    with tempfile.TemporaryDirectory() as tmp:
        sig = Path(tmp) / "index.sig"
        sig.write_bytes(signature)
        done = subprocess.run(
            ["ssh-keygen", "-Y", "verify", "-f", str(allowed_signers), "-I", identity,
             "-n", NAMESPACE, "-s", str(sig)], input=index, capture_output=True)
    return done.returncode == 0


def update(library, source, platform, allowed_signers, identity, apps=()):
    """Apply revocations, then install the newest card of each requested app."""
    raw = fetch(source, f"{platform}/index.json", MAX_INDEX)
    signature = fetch(source, f"{platform}/index.json.sig", 10_000)
    if not signed(raw, signature, allowed_signers, identity):
        raise schema.CardError("catalog signature invalid")
    index = json.loads(raw)
    if index["format"] != "kb-catalog/1" or index["platform"] != platform:
        raise schema.CardError("wrong catalog")
    seen = library.root / f"catalog-{platform}.seq"
    if seen.exists() and index["sequence"] < int(seen.read_text()):
        raise schema.CardError("catalog is older than the one already seen")
    # Revocations apply even from an expired catalog; installing does not.
    revoked = {tuple(r) for r in index["revoked"]}
    for card_id, version in revoked:
        library.revoke(platform, card_id, version)
    if datetime.fromisoformat(index["expires"]) < now():
        raise schema.CardError("catalog expired")
    newest = {}
    for entry in index["entries"]:
        if entry["app"] in apps and (entry["id"], entry["version"]) not in revoked:
            if entry["id"] not in newest or entry["version"] > newest[entry["id"]]["version"]:
                newest[entry["id"]] = entry
    for entry in newest.values():
        sha = entry["sha256"]
        if len(sha) != 64 or not set(sha) <= set("0123456789abcdef"):
            raise schema.CardError("invalid digest")
        data = fetch(source, f"{platform}/cards/{sha}.kbcard", package.MAX_TOTAL)
        item = package.load(data)
        card = item["card"]
        if (item["sha256"], card["id"], card["version"], card["platform"]) != (
                sha, entry["id"], entry["version"], platform):
            raise schema.CardError("downloaded card does not match the catalog")
        library.add(data, trusted=True)
    library.root.mkdir(parents=True, exist_ok=True)
    seen.write_text(str(index["sequence"]))
    return sorted(newest)
