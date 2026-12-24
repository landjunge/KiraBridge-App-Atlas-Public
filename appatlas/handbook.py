"""Reads the topic list of the vendor's online user guide. One request per app, cached."""

import html
import re
import urllib.error
import urllib.request
from pathlib import Path

GUIDES = {"com.apple.Notes": "notes", "com.apple.finder": "mac-help",
          "com.apple.iCal": "calendar", "com.apple.TextEdit": "textedit",
          "com.apple.logic10": "logicpro"}
ATTRIBUTE = re.compile(r"""([a-z-]+)=(['"])(.*?)\2""", re.S)
BODY = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S)
LIMIT = 3_000_000


def topics(page, guide):
    """Table-of-contents entries and in-page links that belong to this guide."""
    article = re.compile(rf"/guide/{re.escape(guide)}/(?:[^?#]*/)?([a-z]{{3,}}[0-9a-f]{{6,}})(?=[/?#]|$)")
    found = {}
    for tag, label in BODY.findall(page):
        attributes = {name: value for name, _, value in ATTRIBUTE.findall(tag)}
        url = attributes.get("href", "")
        match = article.search(url)
        title = attributes.get("data-ss-analytics-link-text") or re.sub(r"<[^>]+>", " ", label)
        title = " ".join(html.unescape(title).split())
        if match and title:
            found.setdefault(match[1], (title, url.split("#")[0]))
    return found


def guide_version(guide, app_version, os_version):
    """Apple versions guides by app (major.minor) or, for the Mac user guide, by macOS."""
    system = os_version.split(".")[0] + ".0"
    app = system if guide == "mac-help" else ".".join(app_version.split(".")[:2])
    return f"{app}/mac/{system}"


def download(url, path):
    """Returns None or the reason. Cached; one attempt, no retry against rate limits."""
    if path.exists():
        return None
    request = urllib.request.Request(url, headers={"User-Agent": "appatlas"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            data = reply.read(LIMIT)
    except urllib.error.URLError as exc:
        return str(getattr(exc, "code", exc.reason))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return None


def load(app, locale, os_version, cache, fetch=True):
    """Returns (part for inventory.merge or None, gap or None)."""
    guide = GUIDES.get(app["id"])
    if not guide:
        return None, "no user guide known for this app"
    region = {"de": "de-de/"}.get(locale, "")
    base = f"https://support.apple.com/{region}guide/{guide}/welcome"
    version = guide_version(guide, app["version"], os_version)
    gap = None
    path = Path(cache) / f"{guide}.{locale}.{version.replace('/', '-')}.html"
    url = f"{base}/{version}"
    if not path.exists():
        reason = download(url, path) if fetch else "offline run"
        if reason == "404":
            url, path = f"{base}/mac", Path(cache) / f"{guide}.{locale}.latest.html"
            gap = f"no user guide for version {version}; latest guide used, may differ"
            reason = download(url, path)
        if reason:
            return None, f"user guide unavailable: {reason}"
    found = topics(path.read_text(encoding="utf-8", errors="replace"), guide)
    if not found:
        return None, "user guide page had no readable topics"
    name = f"{guide}: {url}"
    return {"sources": [{"kind": "handbook", "name": name}],
            "functions": [{"id": f"topic.{key}", "title": title, "detail": link, "sources": [name]}
                          for key, (title, link) in sorted(found.items())]}, gap
