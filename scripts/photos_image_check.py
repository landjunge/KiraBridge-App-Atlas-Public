"""One end-to-end pass through Apple Photos with the seven synthetic test pictures.

Import, export of the original and of the rendered picture, editing with the verified `sips`
card, re-import. Every picture goes into one album made here; no other object is addressed.
Photos cannot delete media items by script, so each run leaves its pictures in that album.

usage: python -B scripts/photos_image_check.py <folder with the test pictures and manifest.json>
"""

import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from appatlas import jxa, package, runners  # noqa: E402
from scripts.photos_library_fingerprint import open_library  # noqa: E402

PHOTOS = "/System/Applications/Photos.app"
ALBUM = f"AppAtlas-Testbilder {time.strftime('%Y-%m-%d %H%M')}"
EDITS = (  # picture, action of the sips card, parameters, check against the original pixels
    ("01-Orientierung.png", "rotate-90", {}, "rotate"),
    ("01-Orientierung.png", "flip-horizontal", {}, "flip"),
    ("05-Hochformat.png", "resize-width", {"width": 320}, "half"),
    ("06-Transparenz.png", "crop-center", {"width": 320, "height": 320}, "crop"),
)


def library_rows():
    originals = open_library() / "originals"
    rows = {str(p.relative_to(originals)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in originals.rglob("*") if p.is_file()}
    if not rows:
        raise SystemExit("originals not readable; cannot show that nothing else changed")
    return rows


def png(path):
    """(width, height, rows of RGBA tuples) of an 8 bit, non-interlaced PNG."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    pos, idat, palette, alpha = 8, b"", b"", b""
    while pos < len(data):
        size, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + size]
        pos += size + 12
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", body)
            assert depth == 8 and not interlace, f"unsupported PNG: depth {depth}"
        elif kind == b"IDAT":
            idat += body
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            alpha = body
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    raw, stride = zlib.decompress(idat), width * channels
    previous, rows = bytearray(stride), []
    for y in range(height):
        kind = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - channels] if i >= channels else 0
            b, c = previous[i], previous[i - channels] if i >= channels else 0
            p = a + b - c
            paeth = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            line[i] = (line[i] + (0, a, b, (a + b) // 2, paeth)[kind]) & 255
        previous = line
        pixels = [tuple(line[i:i + channels]) for i in range(0, stride, channels)]
        if colour == 0:
            pixels = [(v, v, v, 255) for v, in pixels]
        elif colour == 2:
            pixels = [(*v, 255) for v in pixels]
        elif colour == 3:
            pixels = [(*palette[3 * v:3 * v + 3], alpha[v] if v < len(alpha) else 255)
                      for v, in pixels]
        elif colour == 4:
            pixels = [(v, v, v, a) for v, a in pixels]
        rows.append(pixels)
    return width, height, rows


def close(a, b, tolerance=4):
    # Colour of a fully transparent pixel has no meaning.
    return a[3] == b[3] == 0 or all(abs(x - y) <= tolerance for x, y in zip(a, b, strict=True))


def edited_as_claimed(kind, before, after):
    (w, h, old), (nw, nh, new) = png(before), png(after)
    points = [(x, y) for x in range(5, nw - 5, 37) for y in range(5, nh - 5, 37)]
    source = {
        "rotate": ((h, w), lambda x, y: (y, h - 1 - x)),  # clockwise
        "flip": ((w, h), lambda x, y: (w - 1 - x, y)),
        "half": ((w // 2, h // 2), lambda x, y: (2 * x, 2 * y)),
        "crop": ((320, 320), lambda x, y: (x + (w - 320) // 2, y + (h - 320) // 2)),
    }[kind]
    size, at = source
    if (nw, nh) != size:
        return False
    hits = [close(new[y][x], old[at(x, y)[1]][at(x, y)[0]], 12) for x, y in points]
    return sum(hits) >= 0.97 * len(hits)  # resampling may soften single points on edges


def call(operation, params):
    reply = jxa.call(PHOTOS, operation, params, timeout=120)
    if not reply["ok"]:
        raise RuntimeError(f"{operation}: {reply['error']}")
    return reply["value"]


def one(cls, identifier):
    return {"$object": [{"class": cls, "id": identifier}]}


def import_picture(path, album):
    value = call("command.import", {"direct": [{"$path": str(path)}], "arguments": {
        "into": one("album", album), "skip check duplicates": True}})
    assert len(value) == 1, f"import returned {len(value)} items"
    return value[0]["id"]


def export(item, folder, originals):
    folder.mkdir(parents=True)
    call("command.export", {"direct": [one("media item", item)], "arguments": {
        "to": {"$path": str(folder)}, "using originals": originals}})
    files = [p for p in folder.iterdir() if p.is_file() and p.name != ".DS_Store"]
    assert len(files) == 1, f"export wrote {len(files)} files"
    return files[0]


def get(item, prop):
    return call("get", {"object": [{"class": "media item", "id": item}], "property": prop})


def step(results, name, action):
    try:
        detail = action()
        results.append({"check": name, "ok": True, **({"detail": detail} if detail else {})})
    except (AssertionError, RuntimeError, OSError, jxa.Blocked, jxa.Uncertain) as exc:
        results.append({"check": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}"})
    print(results[-1], flush=True)
    return results[-1]["ok"]


def main(source):
    manifest = {m["file"]: m for m in json.loads((source / "manifest.json").read_text("utf-8"))}
    card = package.read(ROOT / "dist/macos/macos.sips-2.kbcard")["card"]
    started = subprocess.run(["/usr/bin/pgrep", "-x", "Photos"],
                             capture_output=True).returncode != 0
    if started:
        subprocess.run(["/usr/bin/open", "-g", "-j", PHOTOS], check=True)
        time.sleep(8)
    before = library_rows()
    results, items, work = [], {}, Path(tempfile.mkdtemp(prefix="atlas-photos-")).resolve()
    # Photos ignores a name given to make, and answers with the id as text.
    album = call("make", {"class": "album", "properties": {"name": ALBUM}})
    album = album["id"] if isinstance(album, dict) else album
    print("album", album, flush=True)
    call("set", {"object": [{"class": "album", "id": album}], "property": "name",
                 "value": ALBUM})

    for name, meta in sorted(manifest.items()):
        copy = work / "in" / name
        copy.parent.mkdir(exist_ok=True)
        shutil.copy2(source / name, copy)
        digest = hashlib.sha256(copy.read_bytes()).hexdigest()

        def imported(copy=copy, name=name, meta=meta):
            items[name] = import_picture(copy, album)
            width, height = (int(line.split(":")[1]) for line in meta["properties"][:2])
            found = get(items[name], "filename"), get(items[name], "width"), get(
                items[name], "height")
            assert found == (name, width, height), f"Photos reports {found}"

        if not step(results, f"import {name}", imported):
            continue

        def original(name=name, digest=digest):
            out = export(items[name], work / "original" / name, True)
            assert hashlib.sha256(out.read_bytes()).hexdigest() == digest, "bytes differ"

        step(results, f"export original {name}", original)

        def rendered(name=name, copy=copy):
            out = export(items[name], work / "rendered" / name, False)
            if copy.suffix == ".png" and out.suffix.lower() == ".png":
                (w, h, old), (nw, nh, new) = png(copy), png(out)
                assert (w, h) == (nw, nh), f"size {nw}x{nh}"
                points = [(x, y) for x in range(5, w - 5, 41) for y in range(5, h - 5, 41)]
                good = sum(close(new[y][x], old[y][x], 12) for x, y in points)
                assert good >= 0.97 * len(points), f"{good}/{len(points)} points match"
                return "PNG, same size, sampled pixels and transparency match"
            return f"delivered as {out.suffix}; pixels not compared"

        step(results, f"export rendered {name}", rendered)

    for name, action, extra, kind in EDITS:
        def edit(name=name, action=action, extra=extra, kind=kind):
            source_file = next((work / "original" / name).iterdir())
            target = work / "edited" / f"{Path(name).stem}-{action}.png"
            target.parent.mkdir(exist_ok=True)
            route = next(a for a in card["actions"] if a["id"] == action)["routes"][0]
            values = {"source": str(source_file), "target": str(target),
                      **{k: str(v) for k, v in extra.items()}}
            assert runners.run(card, route, values, work)["accepted"], "sips refused"
            assert edited_as_claimed(kind, source_file, target), "pixels are not as claimed"
            item = import_picture(target, album)
            back = export(item, work / "edited-back" / f"{name}-{action}", True)
            assert back.read_bytes() == target.read_bytes(), "re-exported bytes differ"

        step(results, f"edit {action} {name} and re-import", edit)

    after = library_rows()
    untouched = all(after.get(path) == meta for path, meta in before.items())
    report = {"album": ALBUM, "checks": results,
              "library": {"before": len(before), "after": len(after),
                          "added": len(set(after) - set(before)),
                          "earlier_originals_unchanged": untouched}}
    (ROOT / "build/photos-check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.rmtree(work)
    if started:
        jxa.call(PHOTOS, "quit", {}, timeout=60)
    print(json.dumps(report["library"]), sum(r["ok"] for r in results), "/", len(results))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
