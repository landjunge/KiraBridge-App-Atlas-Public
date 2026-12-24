"""Public macOS frameworks as candidate routes next to Apple events.

A candidate is not a proven route: it says where a direct way may exist and what it can reach.
Only an adapter with native receipts turns it into a card route. Private frameworks are never
listed.
"""

import plistlib
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

# Lower is preferred. Only the first two reach the app's own data or objects.
DATA_API, APP_INTERFACE, FILES, EXTENSION, UI = 1, 2, 3, 4, 5
KINDS = {DATA_API: "public data API", APP_INTERFACE: "app interface",
         FILES: "own files, not the app", EXTENSION: "needs an app extension",
         UI: "user interface fallback"}

# framework: (tier, permission the user would have to grant, what it reaches)
CATALOG = {
    "Photos": (DATA_API, "Photos", "assets, albums, metadata, editing, deletion"),
    "Contacts": (DATA_API, "Contacts", "people and groups"),
    "EventKit": (DATA_API, "Calendars, Reminders", "events, calendars, reminders"),
    "iTunesLibrary": (DATA_API, "Media library", "music library, read only"),
    "MusicKit": (DATA_API, "Media library", "catalog and library; not the whole Music app"),
    "ScriptingBridge": (APP_INTERFACE, "Automation", "scripting dictionary of an app"),
    "OSAKit": (APP_INTERFACE, "Automation", "scripting dictionary of an app"),
    "AppIntents": (APP_INTERFACE, None, "only intents an app offers to the system"),
    "AppKit": (APP_INTERFACE, None, "start, activate and quit apps"),
    "Foundation": (FILES, None, "files and metadata search"),
    "CoreServices": (FILES, None, "file metadata and default apps"),
    "UniformTypeIdentifiers": (FILES, None, "file types"),
    "PDFKit": (FILES, None, "PDF content"),
    "ImageIO": (FILES, None, "image files and metadata"),
    "CoreImage": (FILES, None, "image processing"),
    "QuickLookThumbnailing": (FILES, None, "previews of files"),
    "AVFoundation": (FILES, None, "audio and video files"),
    "Vision": (FILES, None, "recognition in images"),
    "Speech": (FILES, "Speech recognition", "transcription"),
    "NaturalLanguage": (FILES, None, "text analysis"),
    "MapKit": (FILES, None, "own map queries, not the Maps app"),
    "WebKit": (FILES, None, "own web views, not Safari"),
    "SafariServices": (EXTENSION, None, "Safari extensions"),
    "MailKit": (EXTENSION, None, "Mail extensions"),
    "FinderSync": (EXTENSION, None, "Finder badges and menus"),
    "FileProvider": (EXTENSION, None, "own cloud storage"),
    "ApplicationServices": (UI, "Accessibility", "windows, menus and controls (AXUIElement)"),
    "ScreenCaptureKit": (UI, "Screen recording", "pictures of windows, to check results"),
}

BY_APP = {
    "com.apple.Photos": ("Photos",),
    "com.apple.AddressBook": ("Contacts",),
    "com.apple.iCal": ("EventKit",),
    "com.apple.reminders": ("EventKit",),
    "com.apple.Music": ("iTunesLibrary", "MusicKit"),
    "com.apple.Safari": ("SafariServices",),
    "com.apple.mail": ("MailKit",),
    "com.apple.finder": ("Foundation", "CoreServices", "FinderSync"),
    "com.apple.Maps": ("MapKit",),
}

# Document types an app declares: what else can be done with the same files.
BY_TYPE = {
    "com.adobe.pdf": ("PDFKit",), "public.image": ("ImageIO", "CoreImage", "Vision"),
    # Apps often name the concrete formats only, not the type they conform to.
    **{f"public.{ext}": ("ImageIO", "CoreImage", "Vision") for ext in ("png", "jpeg", "tiff")},
    "public.mpeg-4": ("AVFoundation",), "com.apple.quicktime-movie": ("AVFoundation",),
    "public.movie": ("AVFoundation",), "public.audio": ("AVFoundation",),
    "public.text": ("Foundation", "NaturalLanguage"),
    "public.plain-text": ("Foundation", "NaturalLanguage"),
}


@lru_cache(maxsize=1)
def sdk_frameworks():
    """Names of the public frameworks of the installed SDK; empty without developer tools."""
    if not shutil.which("xcrun"):
        return frozenset()
    found = subprocess.run(["xcrun", "--sdk", "macosx", "--show-sdk-path"],
                           capture_output=True, text=True)
    root = Path(found.stdout.strip()) / "System/Library/Frameworks"
    if found.returncode or not root.is_dir():
        return frozenset()
    return frozenset(p.stem for p in root.glob("*.framework"))


def document_types(info):
    return {t for d in info.get("CFBundleDocumentTypes", [])
            for t in d.get("LSItemContentTypes", [])}


def evaluate(bundle, available=None):
    """Candidate routes for one installed app, best first. Read only, starts nothing."""
    contents = Path(bundle) / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    available = sdk_frameworks() if available is None else available
    reasons = {}
    for name in BY_APP.get(info["CFBundleIdentifier"], ()):
        reasons.setdefault(name, "data or extension point of this app")
    if any((contents / "Resources").glob("*.sdef")):
        reasons.setdefault("ScriptingBridge", "ships a scripting dictionary")
    if (contents / "Resources/Metadata.appintents").is_dir():
        reasons.setdefault("AppIntents", "ships App Intents metadata")
    for kind in sorted(document_types(info)):
        for name in BY_TYPE.get(kind, ()):
            reasons.setdefault(name, f"opens {kind}")
    reasons.setdefault("AppKit", "process control")
    reasons.setdefault("ApplicationServices", "last resort for what nothing else reaches")
    return sorted(
        ({"framework": name, "tier": CATALOG[name][0], "kind": KINDS[CATALOG[name][0]],
          "permission": CATALOG[name][1], "reaches": CATALOG[name][2], "why": why,
          "in_sdk": name in available if available else None, "status": "candidate"}
         for name, why in reasons.items()),
        key=lambda c: (c["tier"], c["framework"]))
