import plistlib
import tempfile
import unittest
from pathlib import Path

from appatlas import frameworks


class FrameworkTests(unittest.TestCase):
    def test_a_data_api_ranks_before_scripting_and_the_user_interface_comes_last(self):
        with tempfile.TemporaryDirectory() as folder:
            resources = Path(folder) / "Contents/Resources"
            resources.mkdir(parents=True)
            (resources / "Photos.sdef").write_text("<dictionary/>")
            (Path(folder) / "Contents/Info.plist").write_bytes(plistlib.dumps({
                "CFBundleIdentifier": "com.apple.Photos",
                "CFBundleDocumentTypes": [{"LSItemContentTypes": ["public.image"]}]}))
            found = frameworks.evaluate(folder, available=frozenset({"Photos"}))
        names = [c["framework"] for c in found]
        self.assertEqual("Photos", names[0])
        self.assertLess(names.index("ScriptingBridge"), names.index("ImageIO"))
        self.assertEqual("ApplicationServices", names[-1])
        self.assertTrue(all(c["status"] == "candidate" for c in found))
