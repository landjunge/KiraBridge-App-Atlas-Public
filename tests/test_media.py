import io
import json
import struct
import tempfile
import unittest
import wave
import zlib
from pathlib import Path

from appatlas.flags import FLAGS
from appatlas import schema
from appatlas.oracles import ORACLES

CARDS = Path(__file__).resolve().parents[1] / "cards/macos"
FOLDERS = ("afconvert", "afinfo", "iconutil", "say", "sips", "textutil-documents", "tiffutil")


def png(colors, width):
    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body)))
    rows = [colors[i:i + width] for i in range(0, len(colors), width)]
    raw = b"".join(b"\0" + bytes(v for pixel in row for v in pixel) for row in rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def silence(rate, frames):
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(bytes(2 * frames))
    return out.getvalue()


def judge(data, expect):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "result"
        path.write_bytes(data)
        return ORACLES[expect["is"]](path, expect, Path(folder))


class MediaOracleTests(unittest.TestCase):
    def test_image_checks_size_and_pixels(self):
        data = png([(1, 2, 3), (4, 5, 6)], 2)
        right = {"is": "image", "format": "png", "width": 2, "height": 1,
                 "pixels": {"1,0": [4, 5, 6]}}
        self.assertTrue(judge(data, right))
        for wrong in ({"width": 1}, {"format": "jpeg"}, {"pixels": {"0,0": [4, 5, 6]}}):
            with self.subTest(wrong=wrong):
                self.assertFalse(judge(data, {**right, **wrong}))

    def test_audio_rejects_wrong_format_and_silence(self):
        data = silence(8000, 800)
        right = {"is": "audio", "container": "wav", "rate": 8000, "frames": 800}
        self.assertTrue(judge(data, right))
        for wrong in ({"rate": 16000}, {"container": "caf"}, {"peak": [0.1, 1.0]},
                      {"tones": {"0": 440}}, {"seconds": [1, 2]}):
            with self.subTest(wrong=wrong):
                self.assertFalse(judge(data, {**right, **wrong}))

    def test_unreadable_result_fails_instead_of_crashing(self):
        for kind, extra in (("image", {}), ("audio", {}), ("icns", {"types": {}}), ("icc", {}),
                            ("document", {"kind": "docx"})):
            for data in (b"", b"broken", bytes(40)):
                with self.subTest(kind=kind, data=data):
                    self.assertFalse(judge(data, {"is": kind, **extra}))


class MediaCardTests(unittest.TestCase):
    def test_cards_are_valid_and_every_action_has_both_cases(self):
        for folder in FOLDERS:
            with self.subTest(folder=folder):
                card = schema.validate(json.loads((CARDS / folder / "card.json").read_text("utf-8")))
                plan = json.loads((CARDS / folder / "plan.json").read_text("utf-8"))
                self.assertEqual({a["id"] for a in card["actions"]}, set(plan))
                self.assertTrue(all(p["negative"]["refused"] for p in plan.values()))

    def test_no_card_runs_code_or_makes_a_sound(self):
        self.assertFalse({"-j", "--js"} & FLAGS["sips"])  # runs JavaScript
        for folder in FOLDERS:
            card = json.loads((CARDS / folder / "card.json").read_text("utf-8"))
            for action in card["actions"]:
                args = action["routes"][0]["args"]
                with self.subTest(folder=folder, action=action["id"]):
                    if folder == "sips":
                        self.assertFalse({"-j", "--js"} & set(args))
                    if folder == "say":
                        self.assertIn("-o", args)
                        self.assertFalse([a for a in args
                                          if a.startswith(("-n", "-a", "--network", "--audio"))])


if __name__ == "__main__":
    unittest.main()
