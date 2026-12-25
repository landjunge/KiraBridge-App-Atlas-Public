"""Read the open Logic project through macOS Accessibility. Never writes.

    python3 -m appatlas.logic_live tracks|mixer|transport

No mouse, keys, MIDI or focus change: only attributes are read, so a call has no
side effect. What Logic does not show is missing from the answer, not guessed:
hidden tracks and the content of closed track stacks are not listed, and the
mixer answer covers the strips of an OPEN mixer only.

Verified with Logic Pro 12.2, German UI.
"""

import ctypes
import json
import re
import subprocess
import sys
import time
from ctypes import byref, c_char_p, c_double, c_int32, c_long, c_void_p

_cf = _ax = None
UTF8 = 0x08000100
# A muted or soloed track carries a suffix: 'Spur 10 „Name“, stumm'.
HEADER = re.compile(r"Spur (\d+) „(.*)“(?:, [^“”]*)?", re.S)
# Logic answers with English identifiers instead of labels while it is playing.
MUTE, SOLO = {"Ton aus", "mute"}, {"Solo", "solo"}
VOLUME, PAN = {"Lautstärkeregler", "volumeFader"}, {"Balance", "pan"}
EMPTY_SLOT = {"Audio-Plug-in", "audioPlugIn"}
MIDI_SLOT = {"MIDI-Plug-in", "midiPlugIn"}


class LogicError(RuntimeError):
    """The message is a stable code."""


def _load():
    global _cf, _ax
    if _ax:
        return
    _cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    _ax = ctypes.CDLL(
        "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    for function, result, arguments in (
        (_cf.CFStringCreateWithCString, c_void_p, [c_void_p, c_char_p, ctypes.c_uint32]),
        (_cf.CFStringGetCString, ctypes.c_bool, [c_void_p, c_char_p, c_long, ctypes.c_uint32]),
        (_cf.CFGetTypeID, ctypes.c_ulong, [c_void_p]),
        (_cf.CFNumberGetValue, ctypes.c_bool, [c_void_p, c_int32, c_void_p]),
        (_cf.CFBooleanGetValue, ctypes.c_bool, [c_void_p]),
        (_cf.CFArrayGetCount, c_long, [c_void_p]),
        (_cf.CFArrayGetValueAtIndex, c_void_p, [c_void_p, c_long]),
        (_ax.AXIsProcessTrusted, ctypes.c_bool, []),
        (_ax.AXUIElementCreateApplication, c_void_p, [c_int32]),
        (_ax.AXUIElementCopyAttributeValue, c_int32, [c_void_p, c_void_p, c_void_p]),
    ):
        function.restype, function.argtypes = result, arguments
    for name in ("CFString", "CFNumber", "CFBoolean", "CFArray"):
        getattr(_cf, name + "GetTypeID").restype = ctypes.c_ulong


def attr(element, name):
    value = c_void_p()
    key = _cf.CFStringCreateWithCString(None, name.encode(), UTF8)
    if _ax.AXUIElementCopyAttributeValue(element, key, byref(value)) or not value.value:
        return None
    ref, kind = value.value, _cf.CFGetTypeID(value.value)
    if kind == _cf.CFStringGetTypeID():
        buffer = ctypes.create_string_buffer(4096)
        return buffer.value.decode() if _cf.CFStringGetCString(ref, buffer, 4096, UTF8) else None
    if kind == _cf.CFNumberGetTypeID():
        number = c_double()
        _cf.CFNumberGetValue(ref, 13, byref(number))
        return number.value
    if kind == _cf.CFBooleanGetTypeID():
        return bool(_cf.CFBooleanGetValue(ref))
    if kind == _cf.CFArrayGetTypeID():
        return [_cf.CFArrayGetValueAtIndex(ref, i) for i in range(_cf.CFArrayGetCount(ref))]
    return ref


def label(element):
    return attr(element, "AXDescription") or attr(element, "AXTitle") or ""


def kids(element):
    return attr(element, "AXChildren") or []


def walk(element, depth=0, limit=12):
    yield element
    if depth < limit:
        for child in kids(element):
            yield from walk(child, depth + 1, limit)


def logic():
    _load()
    if not _ax.AXIsProcessTrusted():
        raise LogicError("accessibility_permission_missing")
    found = subprocess.run(["pgrep", "-x", "Logic Pro"], capture_output=True,
                           text=True).stdout.split()
    if not found:
        raise LogicError("logic_not_running")
    return _ax.AXUIElementCreateApplication(int(found[0]))


def project_window(app, project=None):
    """The one tracks window; with `project`, exactly that one."""
    found = []
    for window in attr(app, "AXWindows") or []:
        title = attr(window, "AXTitle") or ""
        if title.endswith(" - Spuren") or title.endswith(" - Tracks"):
            name = title.rsplit(" - ", 1)[0]
            if project is None or name in (project, project + ".logicx"):
                found.append((name, window))
    if len(found) != 1:
        raise LogicError("project_not_open" if not found else "project_ambiguous")
    return found[0]


def blocking(app):
    """Titles of windows that are not the tracks window: dialogs, notices, editors."""
    return [{"title": attr(w, "AXTitle"), "kind": attr(w, "AXSubrole")}
            for w in attr(app, "AXWindows") or []
            if attr(w, "AXSubrole") != "AXStandardWindow"]


def _child(element, names, role=None):
    for child in kids(element):
        if label(child) in names and (role is None or attr(child, "AXRole") == role):
            return child
    return None


class _Point(ctypes.Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


def top(element):
    """Screen height of an element, for controls Accessibility does not nest."""
    value = attr(element, "AXPosition")
    point = _Point()
    _ax.AXValueGetValue.argtypes = [c_void_p, c_int32, c_void_p]
    _ax.AXValueGetValue.restype = ctypes.c_bool
    if not value or not _ax.AXValueGetValue(value, 1, byref(point)):
        return None
    return point.y


def bus_name(text):
    """Logic shortens "Bus 10" to "B 10" on narrow strips."""
    return re.sub(r"^B (\d+)$", r"Bus \1", text)


def decibels(text):
    """"-95,0" -> -95.0, "-∞" -> -inf."""
    if not isinstance(text, str):
        return None
    text = text.replace("dB", "").replace("\xa0", "").strip().replace(",", ".")
    try:
        return float(text.replace("∞", "inf"))
    except ValueError:
        return None


def _help(element):
    return attr(element, "AXHelp") or ""


def switched(element):
    """Logic's switches answer 0/1, or the words "aus"/"ein" on mixer buttons."""
    value = None if element is None else attr(element, "AXValue")
    if value in ("aus", "off"):
        return False
    if value in ("ein", "an", "on"):
        return True
    return value if value is None else bool(value)


def _value(element, names):
    child = _child(element, names)
    return None if child is None else attr(child, "AXValue")


def tracks(project=None):
    app = logic()
    name, window = project_window(app, project)
    result = []
    for group in walk(window):
        if label(group) != "Spuren Titel":
            continue
        for header in kids(group):
            match = HEADER.fullmatch(label(header))
            if not match:
                continue
            focus = _value(header, {"Hat Fokus"})
            result.append({
                "number": int(match.group(1)), "name": match.group(2),
                "focused": bool(focus),
                "mute": switched(_child(header, {"Mute"} | MUTE)),
                "solo": switched(_child(header, SOLO)),
                "volume_raw": _value(header, {"Volume"}),
            })
        break
    else:
        raise LogicError("track_list_not_visible")
    return {"project": name, "tracks": result,
            "complete": "visible_headers_only", "dialogs": blocking(app)}


def _strip(element, keep_elements=False):
    """Accessibility lists the effect slots bottom up; `slot` counts in signal order."""
    strip = {"name": label(element), "inserts": [], "sends_button": False, "sends": []}
    midi_seen = False
    knobs = []
    for child in kids(element):
        text, role = label(child), attr(child, "AXRole")
        if text in MUTE:
            strip["mute"] = switched(child)
        elif text in SOLO:
            strip["solo"] = switched(child)
        elif text in VOLUME:
            strip["volume_raw"] = attr(child, "AXValue")
        elif text in PAN:
            strip["pan_raw"] = attr(child, "AXValue")
        elif text in MIDI_SLOT:
            midi_seen = True
        elif text == "Taste „Send“" or text == "sendButton":
            strip["sends_button"] = True
        elif text == "Drehregler „Send“" or (role == "AXSlider" and "Send-" in _help(child)):
            knobs.append(child)
        elif role == "AXButton" and "Output-Slot" in _help(child):
            strip["output"] = bus_name(text)
        elif role == "AXButton" and "Input-Slot" in _help(child):
            strip["input"] = bus_name(text)
        elif text.endswith("Automation aktiviert"):
            strip["automation"] = text.split(",")[0]
        elif role == "AXTextField" and isinstance(attr(child, "AXValue"), str):
            shown = attr(child, "AXValue")
            if "dB" in shown or re.fullmatch(r"-?[\d,.∞]+", shown):
                strip.setdefault("volume_shown", shown)
        elif role == "AXGroup":
            bypass = _child(child, {"Umgehen"})
            opens = [c for c in kids(child)
                     if attr(c, "AXRole") == "AXButton" and label(c) != "Liste"]
            if bypass is not None and not opens:  # a plug-in slot can be opened, a send cannot
                strip["sends"].append({"bus": bus_name(text), "_element": child,
                                       "bypassed": switched(bypass)})
            elif bypass is not None:
                strip["inserts"].append({
                    "plugin": text, "_element": child,
                    "bypassed": switched(bypass),
                    "before_midi_slot": not midi_seen,
                })
    # On an instrument channel the last group before the MIDI slot is the instrument.
    ahead = [s for s in strip["inserts"] if s.pop("before_midi_slot")]
    if midi_seen and ahead:
        strip["instrument"] = ahead[-1]["plugin"]
        strip["inserts"] = [s for s in strip["inserts"] if s is not ahead[-1]]
    strip["inserts"] = [{"slot": n, **s} for n, s in enumerate(reversed(strip["inserts"]), 1)]
    if strip["sends"]:  # knob and slot are siblings; the screen row pairs them
        heights = [(top(s["_element"]), s) for s in strip["sends"]]
        strip["sends"] = []
        for slot, (height, send) in enumerate(sorted(heights, key=lambda h: h[0] or 0), 1):
            row = [k for k in knobs if height is not None and top(k) is not None
                   and abs(top(k) - height) < 4]
            knob = row[0] if len(row) == 1 else None
            strip["sends"].append({
                "slot": slot, **send, "_knob": knob,
                "level_db": None if knob is None
                else decibels(attr(knob, "AXValueDescription"))})
    if not keep_elements:
        for insert in strip["inserts"]:
            del insert["_element"]
        for send in strip["sends"]:
            del send["_element"]
            send.pop("_knob", None)
            if send.get("level_db") == float("-inf"):
                send["level_db"] = "-inf"
    return strip


def mixer(project=None):
    app = logic()
    name, window = project_window(app, project)
    areas = [e for e in walk(window)
             if attr(e, "AXRole") == "AXLayoutArea" and label(e) == "Mixer"]
    # The inspector is a small mixer of two strips; the opened mixer has them all.
    areas = [a for a in areas if len(kids(a)) > 2]
    if not areas:
        raise LogicError("mixer_not_open")
    best = max(areas, key=lambda a: len(kids(a)))
    strips = [_strip(s) for s in kids(best) if attr(s, "AXRole") == "AXLayoutItem"]
    # Faders follow automation and controller data: compare two readings only at one position.
    now = transport(project)
    return {"project": name, "playhead": {k: now.get(k) for k in ("bar", "beat", "playing")},
            "strips": strips, "dialogs": blocking(app)}


def transport(project=None):
    app = logic()
    name, window = project_window(app, project)
    result = {"project": name}
    wanted = {"Wiedergabe": "playing", "Aufnahme": "recording", "Cycle": "cycle"}
    sliders = {"Takt": "bar", "Beat": "beat", "Tempo": "tempo"}
    for element in walk(window, limit=6):
        role, text = attr(element, "AXRole"), label(element)
        if role == "AXCheckBox" and text in wanted:
            result.setdefault(wanted[text], bool(attr(element, "AXValue")))
        elif role == "AXSlider" and text in sliders:
            result.setdefault(sliders[text], attr(element, "AXValue"))
        elif text == "Taktart":
            result.setdefault("time_signature", attr(element, "AXValue"))
    result["dialogs"] = blocking(app)
    return result


OPERATIONS = {"tracks": tracks, "mixer": mixer, "transport": transport}


def main(argv):
    if not argv or argv[0] not in OPERATIONS:
        sys.exit(__doc__)
    started = time.time()
    try:
        value = OPERATIONS[argv[0]](argv[1] if len(argv) > 1 else None)
    except LogicError as error:
        sys.exit(str(error))
    value["seconds"] = round(time.time() - started, 2)
    print(json.dumps(value, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
