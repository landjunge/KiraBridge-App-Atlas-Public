"""Track automation points through Logic's automation event list. No playback.

A track is named by number AND name. The list is opened with Logic's default key
command Ctrl-Cmd-E and closed again, so even reading brings Logic to the front.
A point is named by parameter number (7 volume, 10 pan) and position
"bar beat division tick". Values are Logic's displayed 0..127.
"""

import ctypes
import subprocess
import time
from ctypes import c_bool, c_int32, c_uint16, c_uint64, c_void_p

from . import logic_live as live
from . import logic_tracks
from .logic_live import LogicError, attr, label, walk
from .logic_write import NothingWritten, _prepare, _press, _string, _write

KEY_E, CONTROL, COMMAND = 14, 0x40000, 0x100000


def _key(code, flags):
    graphics = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    graphics.CGEventCreateKeyboardEvent.restype = c_void_p
    graphics.CGEventCreateKeyboardEvent.argtypes = [c_void_p, c_uint16, c_bool]
    graphics.CGEventSetFlags.argtypes = [c_void_p, c_uint64]
    graphics.CGEventPostToPid.argtypes = [c_int32, c_void_p]
    pid = int(subprocess.run(["pgrep", "-x", "Logic Pro"], capture_output=True,
                             text=True).stdout.split()[0])
    for down in (True, False):
        event = graphics.CGEventCreateKeyboardEvent(None, code, down)
        graphics.CGEventSetFlags(event, flags)
        graphics.CGEventPostToPid(pid, event)
        time.sleep(0.1)


def _list_window(app, name):
    for window in attr(app, "AXWindows") or []:
        title = attr(window, "AXTitle") or ""
        if "Automation" in title and title.endswith(f":{name} - Event-Liste"):
            return window
    return None


class _List:
    """The event list of one track, open for the time of the block."""

    def __init__(self, project, number, name):
        _prepare()
        self.app, self.project, self.number, self.name = live.logic(), project, number, name

    def __enter__(self):
        logic_tracks._focus(self.app, self.project, self.number, self.name)
        self.opened = _list_window(self.app, self.name) is None
        if not self.opened or self._opens():
            return self
        # After a plug-in window was closed Logic no longer receives the key command;
        # opening and closing its ordinary event list from the menu restores that.
        logic_tracks._menu(self.app, ("Fenster", "Event-Liste öffnen"))
        time.sleep(1.5)
        for window in attr(self.app, "AXWindows") or []:
            if (attr(window, "AXTitle") or "").endswith(" - Event-Liste"):
                _press(attr(window, "AXCloseButton"))
                time.sleep(0.8)
        logic_tracks._focus(self.app, self.project, self.number, self.name)
        if self._opens():
            return self
        raise NothingWritten("event_list_did_not_open")

    def _opens(self):
        _key(KEY_E, CONTROL | COMMAND)
        for _ in range(10):
            time.sleep(0.3)
            if _list_window(self.app, self.name) is not None:
                return True
        return False

    def __exit__(self, *exc):
        window = _list_window(self.app, self.name)
        if self.opened and window is not None:
            button = attr(window, "AXCloseButton")
            if button:
                _press(button)
                time.sleep(0.5)
        return False

    def rows(self):
        window = _list_window(self.app, self.name)
        if window is None:
            raise LogicError("event_list_closed")
        found = []
        for row in (e for e in walk(window) if attr(e, "AXRole") == "AXRow"):
            parts = list(walk(row, limit=5))
            sliders = [e for e in parts if attr(e, "AXRole") == "AXSlider"]
            popups = [attr(e, "AXValue") for e in parts if attr(e, "AXRole") == "AXPopUpButton"]
            position = [label(e) for e in parts
                        if attr(e, "AXRole") == "AXGroup" and label(e)]
            if len(sliders) < 7 or not position:
                continue
            shown = attr(sliders[6], "AXValueDescription")
            found.append({
                # 1 is the channel strip itself; a plug-in's points carry its slot + 1.
                "channel": int(attr(sliders[4], "AXValue")),
                "parameter": int(attr(sliders[5], "AXValue")),
                "parameter_name": popups[0] if popups else None,
                "position": [int(attr(s, "AXValue")) for s in sliders[:4]],
                "value": int(shown) if str(shown).isdigit() else None,
                "_channel": sliders[4], "_position": sliders[:4], "_value": sliders[6]})
        return found

    def point(self, parameter, position):
        found = [r for r in self.rows()
                 if r["parameter"] == parameter and r["position"] == position]
        if len(found) != 1:
            raise NothingWritten("point_not_found" if not found else "point_ambiguous")
        return found[0]


def _public(rows):
    return [{"channel": r["channel"], "parameter": r["parameter"],
             "name": r["parameter_name"],
             "position": " ".join(map(str, r["position"])), "value": r["value"]} for r in rows]


def _position(text):
    try:
        parts = [int(p) for p in str(text).replace(".", " ").split()]
    except ValueError:
        raise NothingWritten("position_unreadable") from None
    if len(parts) != 4 or min(parts) < 1:
        raise NothingWritten("position_unreadable")
    return parts


def plugin_points(project, number, name):
    """Points that belong to a plug-in: everything above the channel strip's own."""
    with _List(project, number, name) as events:
        return [r for r in _public(events.rows()) if r["channel"] > 1]


def rechannel(project, number, name, source, target):
    """Hand every point of one plug-in channel to another one."""
    with _List(project, number, name) as events:
        for row in [r for r in events.rows() if r["channel"] == source]:
            key = (row["parameter"], row["position"], row["value"])
            current = source
            while current != target:
                # The list reorders after a write; rows with this key are interchangeable.
                found = next(r for r in events.rows() if r["channel"] == current
                             and (r["parameter"], r["position"], r["value"]) == key)
                step = current + (1 if target > current else -1)
                _write(found["_channel"], step)
                time.sleep(0.15)
                current = step
        return _public(events.rows())


def restore_values(project, number, name, wanted):
    """wanted: (channel, parameter, position, value) as the points read before."""
    with _List(project, number, name) as events:
        for channel, parameter, position, value in wanted:
            def row():
                return next((r for r in events.rows() if r["channel"] == channel
                             and r["parameter"] == parameter
                             and " ".join(map(str, r["position"])) == position), None)

            found = row()
            for _ in range(130):
                if found is None or found["value"] is None or found["value"] == value:
                    break
                current = found["value"]
                raw = attr(found["_value"], "AXValue")
                _write(found["_value"], raw + (1 if value > current else -1))
                time.sleep(0.15)
                found = row()
                if found is None or found["value"] == current:
                    break
        return _public(events.rows())


class AutoSelect:
    """Automation shown and Logic picking the touched parameter, restored afterwards."""

    SHOW = ("Mix", "Automation einblenden")
    PICK = ("Mix", "Automationsparameter im Modus „Read“ automatisch auswählen")

    def __init__(self, app, project, number, name):
        self.app, self.project, self.number, self.name = app, project, number, name

    def __enter__(self):
        logic_tracks._focus(self.app, self.project, self.number, self.name)
        self.changed = [path for path in (self.SHOW, self.PICK)
                        if not _checked(self.app, path)]
        for path in self.changed:
            logic_tracks._menu(self.app, path)
            time.sleep(0.8)
        return self

    def shown(self):
        """The lane's parameter in the track header, e.g. "2 Compressor: Threshold"."""
        header = next(h for n, _, h in logic_tracks._headers(self.app, self.project)
                      if n == self.number)
        return next((attr(e, "AXValue") for e in walk(header, limit=4)
                     if label(e) == "Automationsparameter"), "")

    def __exit__(self, *exc):
        logic_tracks._focus(self.app, self.project, self.number, self.name)
        for path in reversed(self.changed):
            logic_tracks._menu(self.app, path)
            time.sleep(0.5)
        return False


def points(project, number, name):
    with _List(project, number, name) as events:
        return {"track": name, "points": _public(events.rows())}


def set_value(project, number, name, parameter, position, value, apply=False):
    if not 0 <= value <= 127:
        raise NothingWritten("value_out_of_range")
    at = _position(position)
    with _List(project, number, name) as events:
        point = events.point(parameter, at)
        result = {"track": name, "parameter": parameter, "position": position,
                  "before": point["value"], "wanted": value, "applied": bool(apply)}
        if not apply:
            return result
        for _ in range(130):
            current = point["value"]
            if current is None or current == value:
                break
            raw = attr(point["_value"], "AXValue")
            _write(point["_value"], raw + (1 if value > current else -1))
            time.sleep(0.15)
            point = events.point(parameter, at)
            if point["value"] == current:
                break
        result.update(after=point["value"], reached=point["value"] == value)
        return result


def move_point(project, number, name, parameter, position, to, apply=False):
    at, target = _position(position), _position(to)
    with _List(project, number, name) as events:
        point = events.point(parameter, at)
        if any(r["parameter"] == parameter and r["position"] == target for r in events.rows()):
            raise NothingWritten("target_position_occupied")
        result = {"track": name, "parameter": parameter, "before": position, "wanted": to,
                  "value": point["value"], "applied": bool(apply)}
        if not apply:
            return result
        current = at
        for field in range(4):  # bar first, then beat, division, tick
            for _ in range(2000):
                if current[field] == target[field]:
                    break
                slider = events.point(parameter, current)["_position"][field]
                step = 1 if target[field] > current[field] else -1
                _write(slider, current[field] + step)
                time.sleep(0.15)
                moved = list(current)
                moved[field] += step
                if not any(r["parameter"] == parameter and r["position"] == moved
                           for r in events.rows()):
                    result.update(after=None, reached=False)
                    return result
                current = moved
        result.update(after=" ".join(map(str, current)), reached=current == target)
        return result


def _checked(app, path):
    """The check mark of a menu bar toggle; its title stays the same in both states."""
    node = attr(app, "AXMenuBar")
    for position, name in enumerate(path):
        items = logic_tracks.kids(node) if position == 0 else logic_tracks.kids(
            logic_tracks.kids(node)[0])
        node = next(i for i in items if attr(i, "AXTitle") == name)
    return bool(attr(node, "AXMenuItemMarkChar"))


def create_points(project, number, name, apply=False):
    """Logic's own command: one point each for volume, pan and sends."""
    with _List(project, number, name) as events:
        before = _public(events.rows())
    result = {"track": name, "before": before, "applied": bool(apply)}
    if apply:
        app = live.logic()
        logic_tracks._focus(app, project, number, name)
        show = ("Mix", "Automation einblenden")
        hidden = not _checked(app, show)
        if hidden:  # the command below is only enabled while automation is shown
            logic_tracks._menu(app, show)
        try:
            logic_tracks._focus(app, project, number, name)
            logic_tracks._menu(app, ("Mix", "Spurautomation erstellen",
                                     "1 Automationspunkt jeweils für Lautstärke, Panorama "
                                     "und Sends erstellen"))
        finally:
            if hidden:
                try:
                    logic_tracks._menu(app, show)
                except NothingWritten:  # the points stand; only the view stayed open
                    pass
        with _List(project, number, name) as events:
            after = _public(events.rows())
        result.update(after=after, reached=len(after) > len(before))
    return result


def clear_track(project, number, name, apply=False):
    with _List(project, number, name) as events:
        before = _public(events.rows())
    result = {"track": name, "before": before, "applied": bool(apply)}
    if apply:
        app = live.logic()
        logic_tracks._focus(app, project, number, name)
        logic_tracks._menu(app, ("Mix", "Automationsdaten löschen",
                                 "Alle Automationsdaten der ausgewählten Spur löschen"))
        with _List(project, number, name) as events:
            after = _public(events.rows())
        result.update(after=after, reached=not after, dialogs=live.blocking(app))
    return result
