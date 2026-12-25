"""Change plug-in parameters and mixer controls of the open Logic project.

    python3 -m appatlas.logic_write parameters WINDOW PLUGIN
    python3 -m appatlas.logic_write parameter WINDOW PLUGIN ID RAW [--apply]
    python3 -m appatlas.logic_write strip NUMBER NAME CONTROL VALUE [--apply]

WINDOW and PLUGIN are the title and the plug-in name of an OPEN plug-in window in
Controls view ("Regler"). NUMBER and NAME are the mixer position (from 1) and name
of a strip; both must match. CONTROL is volume, pan (raw), mute, solo (0/1) or
bypass:SLOT (0/1).

Without --apply nothing is written; the answer shows current and wanted value.
With --apply the control is written once, read back and reported. An unreached
value is reported as such and never retried.
"""

import ctypes
import json
import re
import sys
import threading
import time
from ctypes import byref, c_double, c_int32, c_void_p

from . import logic_live as live
from .logic_live import LogicError, attr, kids, label, walk


def _prepare():
    live._load()
    ax, cf = live._ax, live._cf
    ax.AXUIElementSetAttributeValue.restype = c_int32
    ax.AXUIElementSetAttributeValue.argtypes = [c_void_p, c_void_p, c_void_p]
    ax.AXUIElementPerformAction.restype = c_int32
    ax.AXUIElementPerformAction.argtypes = [c_void_p, c_void_p]
    cf.CFNumberCreate.restype = c_void_p
    cf.CFNumberCreate.argtypes = [c_void_p, c_int32, c_void_p]


def _string(text):
    return live._cf.CFStringCreateWithCString(None, text.encode(), live.UTF8)


def _press(element):
    return live._ax.AXUIElementPerformAction(element, _string("AXPress")) == 0


def _write(element, raw):
    number = c_double(raw)
    ref = live._cf.CFNumberCreate(None, 13, byref(number))
    return live._ax.AXUIElementSetAttributeValue(element, _string("AXValue"), ref) == 0


def move(slider, target, still=lambda: True):
    """Logic moves one step per write, so write until the raw value arrives."""
    current = attr(slider, "AXValue")
    low, high = attr(slider, "AXMinValue"), attr(slider, "AXMaxValue")
    if current is None or low is None or high is None:
        raise LogicError("control_has_no_value")
    if not low <= target <= high:
        raise LogicError("value_out_of_range")
    for _ in range(int(high - low) + 2):
        if not still():  # a linked plug-in window follows the track selection
            raise LogicError("window_changed_target")
        if current == target:
            break
        _write(slider, current + (1 if target > current else -1))
        after = attr(slider, "AXValue")
        if after == current or (after - target) * (current - target) < 0:
            current = after
            break  # end of travel, or the target lies between two steps
        current = after
    return current


def _plugin_window(app, title, plugin):
    found = [w for w in attr(app, "AXWindows") or []
             if attr(w, "AXSubrole") == "AXDialog" and attr(w, "AXTitle") == title
             and any(attr(e, "AXRole") == "AXStaticText" and attr(e, "AXValue") == plugin
                     for e in walk(w, limit=3))]
    if len(found) != 1:
        raise LogicError("plugin_window_not_open" if not found else "plugin_window_ambiguous")
    return found[0]


def _channels_named(app, name):
    """Strips of this name in an open mixer; 0 when no mixer is open to tell."""
    found = [e for w in attr(app, "AXWindows") or [] for e in walk(w)
             if attr(e, "AXRole") == "AXLayoutArea" and label(e) == "Mixer" and len(kids(e)) > 2]
    if not found:
        return 0
    return [label(s) for s in kids(max(found, key=lambda a: len(kids(a))))].count(name)


class NothingWritten(LogicError):
    """The way to the control failed; the project is as it was."""


def rows(window):
    """Controls view rows; a repeated label gets a number."""
    section, seen = "", {}
    for row in (e for e in walk(window) if attr(e, "AXRole") == "AXRow"):
        parts = [(attr(e, "AXRole"), e) for e in walk(row)]
        texts = [attr(e, "AXValue") for role, e in parts if role == "AXStaticText"]
        texts = [t for t in texts if isinstance(t, str)]
        if not texts:
            continue
        controls = [(r, e) for r, e in parts
                    if r in ("AXPopUpButton", "AXSlider", "AXCheckBox", "AXRadioButton")]
        if not controls:
            section = texts[0]
            continue
        name = texts[0].rstrip(":")
        key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "parameter"
        seen[key] = seen.get(key, 0) + 1
        role, element = controls[0]
        entry = {"id": key if seen[key] == 1 else f"{key}_{seen[key]}", "name": name,
                 "section": section, "enabled": attr(element, "AXEnabled") is not False}
        if role == "AXSlider":
            shown = [attr(e, "AXDescription") or attr(e, "AXValue")
                     for r, e in parts if r == "AXGroup"]
            shown = [s.strip() for s in shown if isinstance(s, str) and s.strip()]
            entry.update(type="number", raw=attr(element, "AXValue"),
                         raw_min=attr(element, "AXMinValue"),
                         raw_max=attr(element, "AXMaxValue"),
                         shown=shown[0] if shown else None)
        else:
            entry.update(type={"AXPopUpButton": "choice", "AXCheckBox": "switch"}.get(role, "option"),
                         shown=attr(element, "AXValue"))
        yield entry, element


def parameters(window_title, plugin):
    _prepare()
    window = _plugin_window(live.logic(), window_title, plugin)
    return {"window": window_title, "plugin": plugin,
            "parameters": [entry for entry, _ in rows(window)]}


def parameter(window_title, plugin, identifier, raw, apply=False):
    _prepare()
    app = live.logic()
    window = _plugin_window(app, window_title, plugin)
    if _channels_named(app, window_title) > 1:
        raise NothingWritten("channel_name_not_unique")
    for entry, element in rows(window):
        if entry["id"] != identifier:
            continue
        if entry["type"] != "number" or not entry["enabled"]:
            raise LogicError("parameter_not_writable")
        if not entry["raw_min"] <= raw <= entry["raw_max"]:
            raise LogicError("value_out_of_range")
        result = {"id": identifier, "before": {"raw": entry["raw"], "shown": entry["shown"]},
                  "wanted_raw": raw, "applied": bool(apply)}
        if apply:
            move(element, raw, lambda: attr(window, "AXTitle") == window_title)
            time.sleep(0.2)
            after = next(e for e, _ in rows(window) if e["id"] == identifier)
            result["after"] = {"raw": after["raw"], "shown": after["shown"]}
            result["reached"] = after["raw"] == raw
        return result
    raise LogicError("parameter_unknown")


def strip(number, name, control, value, apply=False, project=None, plugin=None):
    _prepare()
    app = live.logic()
    _, window = live.project_window(app, project)
    areas = [e for e in walk(window)
             if attr(e, "AXRole") == "AXLayoutArea" and label(e) == "Mixer" and len(kids(e)) > 2]
    if not areas:
        raise LogicError("mixer_not_open")
    strips = [s for s in kids(max(areas, key=lambda a: len(kids(a))))
              if attr(s, "AXRole") == "AXLayoutItem"]
    if not 1 <= number <= len(strips) or label(strips[number - 1]) != name:
        raise LogicError("strip_does_not_match")
    target, slider = strips[number - 1], control in ("volume", "pan")
    if slider:
        element = live._child(target, live.VOLUME if control == "volume" else live.PAN)
    elif control in ("mute", "solo"):
        element = live._child(target, live.MUTE if control == "mute" else live.SOLO)
    elif control.startswith("bypass:"):
        element = live._child(_slot(target, control[7:], plugin), {"Umgehen"})
    else:
        raise LogicError("control_unknown")
    if element is None:
        raise LogicError("control_missing")
    read = (lambda: attr(element, "AXValue")) if slider else (lambda: live.switched(element))
    wanted_value = float(value) if slider else bool(int(value))
    result = {"strip": number, "name": name, "control": control, "before": read(),
              "wanted": wanted_value, "applied": bool(apply)}
    if apply:
        if slider:
            move(element, wanted_value)
        elif read() != wanted_value:
            _press(element)
        time.sleep(0.3)
        result["after"] = read()
        result["reached"] = result["after"] == wanted_value
    return result


def _popup(app, depth=0):
    for child in kids(app):
        role = attr(child, "AXRole")
        if role == "AXMenu":
            yield child
        elif depth < 3 and role != "AXMenuBar":
            yield from _popup(child, depth + 1)


def _open(app, button):
    """A menu button only returns from AXPress when its menu closes again."""
    for menu in list(_popup(app)):
        live._ax.AXUIElementPerformAction(menu, _string("AXCancel"))
    threading.Thread(target=_press, args=(button,), daemon=True).start()
    for _ in range(30):
        time.sleep(0.3)
        menu = next(_popup(app), None)
        if menu is not None:
            return menu
    raise NothingWritten("menu_did_not_open")


def _entry(app, menu, names):
    """Walk a menu path; a plug-in entry ends in its channel formats, Stereo if offered."""
    item = None
    for name in names:
        # A bus in use reads "Bus 9 → Aux 1" in the send, output and input menus.
        found = [i for i in kids(menu) if attr(i, "AXTitle") == name
                 or (attr(i, "AXTitle") or "").startswith(name + " → ")]
        if not found:
            for popup in list(_popup(app)):
                live._ax.AXUIElementPerformAction(popup, _string("AXCancel"))
            raise NothingWritten("menu_entry_missing")
        item = found[0]
        below = [c for c in kids(item) if attr(c, "AXRole") == "AXMenu"]
        if below and not kids(below[0]):
            _press(item)
            time.sleep(0.5)
        menu = below[0] if below else None
    if menu is not None:
        variants = kids(menu)
        stereo = [v for v in variants if attr(v, "AXTitle") == "Stereo"]
        item = (stereo or variants or [item])[0]
    return item


def _find_strip(app, project, number, name):
    _, window = live.project_window(app, project)
    areas = [e for e in walk(window)
             if attr(e, "AXRole") == "AXLayoutArea" and label(e) == "Mixer" and len(kids(e)) > 2]
    if not areas:
        raise LogicError("mixer_not_open")
    strips = [s for s in kids(max(areas, key=lambda a: len(kids(a))))
              if attr(s, "AXRole") == "AXLayoutItem"]
    if not 1 <= number <= len(strips) or label(strips[number - 1]) != name:
        raise LogicError("strip_does_not_match")
    return strips[number - 1]


def _slot(target, number, plugin=None):
    """The slot at this position of the signal chain, also among equal plug-ins."""
    found = [s for s in live._strip(target, True)["inserts"] if str(s["slot"]) == str(int(number))]
    if not found:
        raise NothingWritten("slot_unknown")
    if plugin is not None and found[0]["plugin"] != plugin:
        raise NothingWritten("slot_holds_other_plugin")
    return found[0]["_element"]


def _append_slot(target):
    """The free slot right under the last plug-in. Removing from the middle leaves a gap,
    and Accessibility lists that gap after the slots at the end."""
    empty = [c for c in kids(target) if label(c) in live.EMPTY_SLOT
             and attr(c, "AXRole") == "AXButton"]
    lowest = max((live.top(s["_element"]) for s in live._strip(target, True)["inserts"]),
                 default=None)
    if lowest is not None:
        empty = [c for c in empty if live.top(c) > lowest]
    if not empty:
        raise NothingWritten("no_empty_slot")
    return min(empty, key=live.top)


def _plugins(target):
    return [s["plugin"] for s in live._strip(target)["inserts"]]


def effect(number, name, change, what, apply=False, project=None, plugin=None):
    """change "insert": what is the menu path "Delay/Tape Delay" -> appended to the chain.
    change "remove": what is the slot number."""
    _prepare()
    app = live.logic()
    target = _find_strip(app, project, number, name)
    before = _plugins(target)
    result = {"strip": number, "name": name, "change": change, "before": before,
              "applied": bool(apply)}
    if change == "insert":
        button, names = _append_slot(target), str(what).split("/")
    elif change == "remove":
        button, names = live._child(_slot(target, what, plugin), {"Liste"}), ["Kein Plug-in"]
    else:
        raise LogicError("control_unknown")
    result["wanted"] = what
    if not apply:
        return result
    item = _entry(app, _open(app, button), names)
    # Loading a plug-in opens its window and only then returns.
    threading.Thread(target=_press, args=(item,), daemon=True).start()
    expected = len(before) + (1 if change == "insert" else -1)
    after = before
    for _ in range(30):
        time.sleep(0.4)
        try:  # Logic may show no window at all while a plug-in loads
            after = _plugins(_find_strip(app, project, number, name))
        except LogicError:
            continue
        if len(after) == expected:
            break
    result["after"] = after
    wanted = (before if change == "insert" else
              before[:int(what) - 1] + before[int(what):])
    result["reached"] = len(after) == expected and after[:len(wanted)] == wanted
    return result


def _windows(app, title):
    return [w for w in attr(app, "AXWindows") or []
            if attr(w, "AXSubrole") == "AXDialog" and attr(w, "AXTitle") == title]


def close_windows():
    """Close every open plug-in window."""
    _prepare()
    for window in attr(live.logic(), "AXWindows") or []:
        if attr(window, "AXSubrole") == "AXDialog":
            button = live._child(window, {"Schließen"})
            if button:
                _press(button)
    time.sleep(1)


def open_window(number, name, apply=False, project=None):
    """Open the instrument window of one strip, in Controls view.

    A plug-in window is only titled like its channel. With two channels of one name,
    or another plug-in window of that title, the window could not be told apart."""
    _prepare()
    app = live.logic()
    target = _find_strip(app, project, number, name)
    _, window = live.project_window(app, project)
    names = [label(s) for a in walk(window)
             if attr(a, "AXRole") == "AXLayoutArea" and label(a) == "Mixer" and len(kids(a)) > 2
             for s in kids(a)]
    if names.count(name) != 1:
        raise NothingWritten("channel_name_not_unique")
    if _windows(app, name):
        raise NothingWritten("window_of_that_title_already_open")
    state = live._strip(target, True)
    if "instrument" not in state:
        raise NothingWritten("strip_has_no_instrument")
    result = {"strip": number, "name": name, "plugin": state["instrument"],
              "applied": bool(apply)}
    if not apply:
        return result
    siblings = kids(target)
    midi = next(i for i, c in enumerate(siblings) if label(c) in live.MIDI_SLOT)
    group = [c for c in siblings[:midi] if attr(c, "AXRole") == "AXGroup"
             and live._child(c, {"Umgehen"}) is not None][-1]
    button = [c for c in kids(group) if attr(c, "AXRole") == "AXButton" and label(c) != "Liste"]
    threading.Thread(target=_press, args=(button[0],), daemon=True).start()
    for _ in range(30):
        time.sleep(0.4)
        found = _windows(app, name)
        if found:
            break
    else:
        result["reached"] = False
        return result
    views = [c for c in kids(found[0]) if attr(c, "AXRole") == "AXMenuButton"]
    if views and attr(views[0], "AXTitle") != "Regler":
        threading.Thread(target=_press, args=(views[0],), daemon=True).start()
        time.sleep(1)
        items = [e for e in walk(views[0]) if attr(e, "AXRole") == "AXMenuItem"
                 and attr(e, "AXTitle") == "Regler"]
        if items:
            threading.Thread(target=_press, args=(items[0],), daemon=True).start()
            time.sleep(1.5)
    links = [c for c in kids(_windows(app, name)[0]) if label(c) == "Link"]
    result.update(reached=True, linked=live.switched(links[0]) if links else None,
                  controls_view=any(attr(e, "AXRole") == "AXRow" for e in walk(found[0])))
    return result


def main(argv):
    apply = "--apply" in argv
    argv = [a for a in argv if a != "--apply"]
    started = time.time()
    try:
        if argv[:1] == ["parameters"] and len(argv) == 3:
            value = parameters(argv[1], argv[2])
        elif argv[:1] == ["parameter"] and len(argv) == 5:
            value = parameter(argv[1], argv[2], argv[3], float(argv[4]), apply)
        elif argv[:1] == ["strip"] and len(argv) == 5:
            value = strip(int(argv[1]), argv[2], argv[3], argv[4], apply)
        else:
            sys.exit(__doc__)
    except LogicError as error:
        sys.exit(str(error))
    value["seconds"] = round(time.time() - started, 2)
    print(json.dumps(value, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
