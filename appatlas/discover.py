"""Static, read-only discovery from installed app files. Starts no app."""

import json
import locale
import platform
import plistlib
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

ARCH = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}


def host():
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    lang = (locale.getlocale()[0] or "en_US").split("_")[0].lower()
    lang = {"german": "de", "english": "en", "c": "en"}.get(lang, lang)
    if system == "macos":
        os_version = platform.mac_ver()[0]
        prefs = Path.home() / "Library/Preferences/.GlobalPreferences.plist"
        try:
            lang = plistlib.loads(prefs.read_bytes())["AppleLanguages"][0].split("-")[0]
        except (OSError, KeyError, IndexError, plistlib.InvalidFileException):
            pass
    else:
        os_version = platform.release()
    return {"platform": system, "os": os_version,
            "arch": ARCH.get(platform.machine().lower(), platform.machine()), "locale": lang}


def slug(*parts):
    return ".".join(re.sub(r"[^a-z0-9]+", "-", p.lower()).strip("-") for p in parts)


def function(prefix, title, source, detail=""):
    return {"id": slug(prefix, title), "title": title, "detail": detail, "sources": [source]}


def macos_app(bundle):
    contents = Path(bundle) / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    app = {"id": info["CFBundleIdentifier"], "name": info.get("CFBundleName", Path(bundle).stem),
           "version": info.get("CFBundleShortVersionString", "?"),
           "build": info.get("CFBundleVersion", "?")}
    parts, gaps = [], []
    for sdef in sorted((contents / "Resources").glob("*.sdef")):
        try:
            found = [function("script", c.get("name"), sdef.name, c.get("description", ""))
                     for c in ElementTree.parse(sdef).iter("command")]
        except ElementTree.ParseError:
            gaps.append(f"unreadable: {sdef.name}")
            continue
        parts.append({"sources": [{"kind": "scripting_dictionary", "name": sdef.name}],
                      "functions": found})
    intents = contents / "Resources/Metadata.appintents/extract.actionsdata"
    if intents.is_file():
        try:
            actions = json.loads(intents.read_bytes()).get("actions", {})
            parts.append({"sources": [{"kind": "app_intents", "name": intents.name}],
                          "functions": [function("intent", n, intents.name) for n in actions]})
        except (ValueError, AttributeError):
            gaps.append("unreadable: App Intents metadata")
    if not parts:
        gaps.append("no machine-readable interface found; use handbook and UI inspection")
    gaps.append("menus, shortcuts and windows not inspected (needs a running app)")
    return app, parts, gaps


def linux_app(desktop_file):
    """A .desktop entry documents launcher actions; D-Bus and AT-SPI need a running app."""
    path = Path(desktop_file)
    sections, current = {}, None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("["):
            current = sections.setdefault(line.strip("[]"), {})
        elif "=" in line and not line.startswith("#") and current is not None:
            key, value = line.split("=", 1)
            current[key.strip()] = value.strip()
    entry = sections["Desktop Entry"]
    # The entry's Version key is the spec version, not the app version.
    app = {"id": path.stem, "name": entry.get("Name", path.stem), "version": "?", "build": "?"}
    found = [function("launcher", s.get("Name", name), path.name)
             for name, s in sections.items() if name.startswith("Desktop Action ")]
    parts = [{"sources": [{"kind": "desktop_entry", "name": path.name}], "functions": found}]
    return app, parts, ["app version and build must come from the package manager",
                        "D-Bus and AT-SPI not inspected"]


def discover(path):
    path = Path(path)
    if path.suffix == ".app":
        return macos_app(path)
    if path.suffix == ".desktop":
        return linux_app(path)
    raise ValueError("supported: macOS .app bundles and Linux .desktop files "
                     "(no Windows discovery yet)")
