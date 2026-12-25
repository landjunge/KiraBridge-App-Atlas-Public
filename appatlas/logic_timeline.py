"""Transport, markers and existing regions of the open project.

The control bar shows only bar and beat of the playhead, so a position is reached from
the project start, where nothing below the beat is left over. A region is named by its
track, its name and its start exactly as `regions` reports it. No operation writes notes.
"""

import ctypes
import re
import time

from . import logic_live as live
from .logic_live import attr, kids, label, walk
from .logic_tracks import _menu, _true
from .logic_write import NothingWritten, _prepare, _press, _string, _write

POSITION = re.compile(r"Region beginnt bei (.+?)\s+und endet bei (.+?)\s*,\s*(.+?)(?:\.|$)")


def _window(app, project):
    return live.project_window(app, project)[1]


def _front(app, project):
    _true(app, "AXFrontmost")
    time.sleep(0.6)
    window = _window(app, project)
    _true(window, "AXMain")
    return window


def _bar(app, project):
    for element in walk(_window(app, project), limit=4):
        if label(element) == "Steuerungsleiste":
            return {label(e): e for e in walk(element, limit=4)
                    if attr(e, "AXRole") in ("AXSlider", "AXCheckBox", "AXButton")}
    raise NothingWritten("control_bar_not_shown")


def _position(app, project):
    bar = _bar(app, project)
    return int(attr(bar["Takt"], "AXValue")), int(attr(bar["Beat"], "AXValue"))


def _step(app, project, name, target):
    """One write is one bar or beat; the slider's limits are only its neighbours."""
    for _ in range(2000):
        element = _bar(app, project)[name]
        current = int(attr(element, "AXValue"))
        if current == target:
            return
        _write(element, current + (1 if target > current else -1))
    raise live.LogicError("position_not_reached")


def _go(app, project, bar, beat):
    # One button: "Zum Anfang gehen", or "Stoppen" while playing and when already there.
    button = _bar(app, project).get("Zum Anfang gehen")
    if button:
        _press(button)
        time.sleep(0.5)
    elif _position(app, project) != (1, 1):
        raise NothingWritten("start_not_reachable")
    _step(app, project, "Takt", bar)
    _step(app, project, "Beat", beat)


def set_playhead(project, bar, beat=1, apply=False):
    _prepare()
    app = live.logic()
    before = _position(app, project)
    result = {"before": list(before), "applied": bool(apply)}
    if not apply:
        return result
    _go(app, project, int(bar), int(beat))
    after = _position(app, project)
    result.update(after=list(after), reached=after == (int(bar), int(beat)))
    return result


def _switch(project, control, wanted, apply, off=None):
    _prepare()
    app = live.logic()
    element = _bar(app, project)[control]
    result = {"before": live.switched(element), "applied": bool(apply)}
    if not apply:
        return result
    if result["before"] != wanted:
        # Pressing play again only restarts it; playback ends with its own button.
        _press(_bar(app, project)[off] if off and not wanted else element)
    for _ in range(10):
        time.sleep(0.3)
        after = live.switched(_bar(app, project)[control])
        if after == wanted:
            break
    result.update(after=after, reached=after == wanted, dialogs=live.blocking(app))
    return result


def set_cycle(project, on, apply=False):
    return _switch(project, "Cycle", bool(on), apply)


def set_playback(project, playing, apply=False):
    return _switch(project, "Wiedergabe", bool(playing), apply, off="Stoppen")


def _lanes(app, project):
    for element in walk(_window(app, project)):
        if label(element).startswith("Spuren enthält"):
            found = []
            for lane in kids(element):
                match = live.HEADER.fullmatch(label(lane))
                if match:
                    found.append((int(match.group(1)), match.group(2), kids(lane)))
            return found
    raise NothingWritten("arrange_area_not_shown")


def _region(element):
    match = POSITION.search((attr(element, "AXHelp") or "").replace("\xa0", " "))
    if not match:
        return None
    start, end, kind = (" ".join(part.split()) for part in match.groups())
    return {"region": label(element), "start": start, "end": end, "kind": kind,
            "selected": bool(attr(element, "AXSelected"))}


def _listing(app, project):
    return [{"track": number, "name": name, **region, "_element": element}
            for number, name, elements in _lanes(app, project)
            for element in elements
            for region in [_region(element)] if region]


def _plain(listing):
    return [{k: v for k, v in r.items() if k not in ("_element", "selected")} for r in listing]


def regions(project):
    _prepare()
    app = live.logic()
    listing = _listing(app, project)
    for region in listing:
        del region["_element"]
    return {"project": project, "regions": listing, "complete": "visible_tracks_only"}


def _find(listing, track, name, region, start):
    found = [r for r in listing if (r["track"], r["name"], r["region"], r["start"])
             == (int(track), name, region, start)]
    if len(found) != 1:
        raise NothingWritten("region_not_found" if not found else "region_ambiguous")
    return found[0]


def _select_only(app, project, key):
    """Setting AXSelected of a region toggles it."""
    for entry in _listing(app, project):
        same = (entry["track"], entry["region"], entry["start"]) == key
        if entry["selected"] != same:
            _true(entry["_element"], "AXSelected")
    time.sleep(0.5)
    chosen = [(r["track"], r["region"], r["start"]) for r in _listing(app, project)
              if r["selected"]]
    if chosen != [key]:
        raise live.LogicError("region_not_selected")


def _prepare_region(project, track, name, region, start):
    _prepare()
    app = live.logic()
    before = _listing(app, project)
    _find(before, track, name, region, start)
    return app, before, (int(track), region, start)


def _result(app, project, before, extra):
    after = _listing(app, project)
    return {"before": _plain(before), "after": _plain(after), "dialogs": live.blocking(app),
            **extra}


def split_region(project, track, name, region, start, bar, apply=False):
    app, before, key = _prepare_region(project, track, name, region, start)
    entry = _find(before, track, name, region, start)
    if not int(entry["start"].split()[0]) < int(bar) < int(entry["end"].split()[0]):
        raise NothingWritten("position_outside_region")
    if not apply:
        return {"applied": False}
    _front(app, project)
    _go(app, project, int(bar), 1)
    _select_only(app, project, key)
    _menu(app, ("Bearbeiten", "Split", "Region(en) an Abspielposition"))
    time.sleep(1.5)
    result = _result(app, project, before, {"applied": True})
    mine = [r for r in result["after"] if r["track"] == int(track) and r["region"] == region]
    result["reached"] = (len(result["after"]) == len(result["before"]) + 1
                         and any(r["start"].split()[0] == str(int(bar)) for r in mine))
    return result


def move_region(project, track, name, region, start, bar, apply=False):
    app, before, key = _prepare_region(project, track, name, region, start)
    if not apply:
        return {"applied": False}
    _front(app, project)
    _go(app, project, int(bar), 1)
    _select_only(app, project, key)
    _menu(app, ("Bearbeiten", "Verschieben", "Zur Abspielposition"))
    time.sleep(1.5)
    result = _result(app, project, before, {"applied": True})
    result["reached"] = any(
        r["track"] == int(track) and r["region"] == region and r["start"].split()[0]
        == str(int(bar)) for r in result["after"]) and len(result["after"]) == len(before)
    return result


def delete_region(project, track, name, region, start, apply=False):
    app, before, key = _prepare_region(project, track, name, region, start)
    if not apply:
        return {"applied": False}
    _front(app, project)
    _select_only(app, project, key)
    _menu(app, ("Bearbeiten", "Löschen"))
    time.sleep(1.5)
    result = _result(app, project, before, {"applied": True})
    result["reached"] = len(result["after"]) == len(before) - 1 and not any(
        (r["track"], r["region"], r["start"]) == key for r in result["after"])
    return result


def _marker_window(app):
    found = [w for w in attr(app, "AXWindows") or []
             if (attr(w, "AXTitle") or "").endswith("- Marker-Liste")]
    return found[0] if found else None


def _read_markers(window):
    result = []
    for row in walk(window, limit=6):
        if attr(row, "AXRole") != "AXRow":
            continue
        groups = [label(e) for e in walk(row, limit=4) if attr(e, "AXRole") == "AXGroup"]
        names = [attr(e, "AXValue") or label(e) for e in walk(row, limit=4)
                 if attr(e, "AXRole") == "AXCell"]
        position = [int(n) for n in groups[0].split()] if groups else []
        result.append({"bar": position[0] if position else None, "position": position,
                       "name": next((n for n in names if n), "")})
    return result


class _Markers:
    """The marker list, opened for the reading and closed again if it was not open."""

    def __init__(self, app, project):
        self.app, self.project = app, project

    def __enter__(self):
        self.opened = _marker_window(self.app) is None
        if self.opened:
            _front(self.app, self.project)
            _menu(self.app, ("Navigieren", "Marker-Liste öffnen"))
            for _ in range(10):
                time.sleep(0.4)
                if _marker_window(self.app):
                    break
        if not _marker_window(self.app):
            raise NothingWritten("marker_list_did_not_open")
        return self

    def read(self):
        return _read_markers(_marker_window(self.app))

    def __exit__(self, *_):
        if not self.opened:
            return
        window = _marker_window(self.app)
        close = [e for e in kids(window) if attr(e, "AXSubrole") == "AXCloseButton"]
        if close:
            _press(close[0])
            time.sleep(0.5)


def markers(project):
    _prepare()
    app = live.logic()
    _window(app, project)
    with _Markers(app, project) as listed:
        return {"project": project, "markers": listed.read()}


def _marker_change(project, bar, apply, entry, expected):
    _prepare()
    app = live.logic()
    _window(app, project)
    bar = int(bar)
    with _Markers(app, project) as listed:
        before = listed.read()
        here = [m for m in before if m["bar"] == bar]
        if (entry == "Marker erstellen") == bool(here):
            raise NothingWritten("marker_exists" if here else "no_marker_there")
        result = {"before": before, "applied": bool(apply)}
        if not apply:
            return result
        _front(app, project)
        _go(app, project, bar, 1)
        _menu(app, ("Navigieren", entry))
        time.sleep(1)
        after = listed.read()
    result.update(after=after,
                  reached=sum(m["bar"] == bar for m in after) == expected
                  and len(after) == len(before) + (1 if expected else -1))
    return result


def create_marker(project, bar, apply=False):
    return _marker_change(project, bar, apply, "Marker erstellen", 1)


def delete_marker(project, bar, apply=False):
    return _marker_change(project, bar, apply, "Marker an Abspielposition löschen", 0)
