import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from appatlas import package, status

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import photokit_check  # noqa: E402


class FakeLibrary:
    """Just enough of the adapter's behaviour to drive the scenario without Photos."""

    def __init__(self):
        self.assets, self.albums, self.count = {}, {}, 0

    def new(self, prefix):
        self.count += 1
        return f"{prefix}{self.count}"

    def __call__(self, route, values):
        op = route["operation"]
        v = {k: values[t[1:-1]] for k, t in route["params"].items()}
        try:
            value = getattr(self, "do_" + op)(**v)
        except (KeyError, ValueError, OSError, TypeError) as exc:
            return {"accepted": False, "value": None, "error": str(exc), "metrics": {"ms": 1}}
        return {"accepted": True, "value": value, "error": None, "metrics": {"ms": 1}}

    def do_status(self):
        return {"authorization": "authorized"}

    def do_album_create(self, name):
        if not name:
            raise ValueError("empty")
        key = self.new("album")
        self.albums[key] = []
        return {"album": key}

    def do_import(self, files, album):
        data = Path(files).read_bytes()
        key = self.new("asset")
        self.assets[key] = {"original": data, "current": data, "favorite": False}
        self.albums[album].append(key)
        return {"ids": [key]}

    def do_asset(self, id, hashes):
        a = self.assets[id]
        return {"id": id, "favorite": a["favorite"], "edited": a["current"] != a["original"],
                "sha256_original": hashlib.sha256(a["original"]).hexdigest(),
                "sha256_current": hashlib.sha256(a["current"]).hexdigest()}

    def do_album_assets(self, album, limit):
        return {"assets": [{"id": i} for i in self.albums[album] if i in self.assets]}

    def do_set_favorite(self, id, favorite):
        self.assets[id]["favorite"] = favorite == "true"

    def do_export(self, id, path, version):
        if Path(path).exists():
            raise ValueError("target exists")
        Path(path).write_bytes(self.assets[id]["original"])

    def do_edit(self, id, image):
        self.assets[id]["current"] = Path(image).read_bytes()

    def do_revert(self, id):
        self.assets[id]["current"] = self.assets[id]["original"]

    def do_album_add(self, album, ids):
        self.albums[album].append(ids)

    def do_delete_album(self, album):
        del self.albums[album]

    def do_delete_assets(self, ids):
        del self.assets[ids]

    def scripting(self, operation, params):
        ref = params["object"][0]
        if operation == "exists":
            return ref["id"] in self.albums
        return self.assets[ref["id"]]["favorite"]


class ScenarioTests(unittest.TestCase):
    def test_all_twelve_routes_get_one_receipt_and_nothing_is_left_behind(self):
        fake = FakeLibrary()
        host = {"platform": "macos", "os": "15", "arch": "x86_64", "locale": "de",
                "version": "10.0", "build": "1"}
        with tempfile.TemporaryDirectory() as folder:
            work, out = Path(folder) / "work", Path(folder) / "out"
            work.mkdir()
            for name in ("01-Orientierung.png", "02-Farbtafel.png"):
                (Path(folder) / name).write_bytes(name.encode())
            check = photokit_check.Check(out, fake, fake.scripting, host, "code")
            check.card["compat"] = {"builds": [{"version": "10.0", "build": "1"}],
                                    "archs": ["x86_64"], "locales": ["de"]}
            with mock.patch.object(photokit_check, "mirror",
                                   lambda source, target, work: target.write_bytes(b"other")):
                check.scenario(folder, work)
            item = package.read(check.package())
        self.assertEqual(12, len(item["receipts"]))
        self.assertEqual([], status.missing_evidence(item["card"], item["receipts"]))
        self.assertEqual({}, fake.assets)
        self.assertEqual({}, fake.albums)
