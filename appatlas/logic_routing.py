"""Sends, outputs and inputs of one channel strip in the open mixer.

A send or output to an unused bus makes Logic create an aux channel, which shifts
the strip numbers behind it; every result names the channels that appeared.
Logic shows a send's mode only inside the slot's menu, so a mode is read back by
opening that menu again.
"""

import re
import threading
import time

from . import logic_live as live
from .logic_live import attr, kids, label
from .logic_write import (NothingWritten, _entry, _find_strip, _open, _popup, _prepare,
                          _press, _string, _write)

MODES = {"post_pan": "Post-Pan", "post_fader": "Post-Fader", "pre_fader": "Pre-Fader"}


def _bus_path(bus):
    match = re.fullmatch(r"Bus ([1-9]\d{0,2})", str(bus))
    if not match or int(match.group(1)) > 256:
        raise NothingWritten("bus_invalid")
    number = int(match.group(1))
    if number <= 32:
        return ("Bus", bus)
    low = (number - 1) // 32 * 32 + 1
    return ("Bus", f"{low} - {low + 31}", bus)


def _names(app, project):
    _, window = live.project_window(app, project)
    areas = [e for e in live.walk(window) if attr(e, "AXRole") == "AXLayoutArea"
             and label(e) == "Mixer" and len(kids(e)) > 2]
    best = max(areas, key=lambda a: len(kids(a)))
    return [label(s) for s in kids(best) if attr(s, "AXRole") == "AXLayoutItem"]


def _start(number, name, project):
    _prepare()
    app = live.logic()
    return app, _find_strip(app, project, number, name)


def _state(app, project, number, name):
    """Strip numbers move when an aux appears in front; the name stays unique enough."""
    names = _names(app, project)
    if number > len(names) or names[number - 1] != name:
        if names.count(name) != 1:
            raise live.LogicError("strip_does_not_match")
        number = names.index(name) + 1
    return live._strip(_find_strip(app, project, number, name), True)


def _receivers(app, project, bus):
    """The channels whose input is this bus, read from the mixer; [] if none shows it."""
    _, window = live.project_window(app, project)
    areas = [e for e in live.walk(window) if attr(e, "AXRole") == "AXLayoutArea"
             and label(e) == "Mixer" and len(kids(e)) > 2]
    strips = [live._strip(s, True) for s in kids(max(areas, key=lambda a: len(kids(a))))
              if attr(s, "AXRole") == "AXLayoutItem"]
    return [s["name"] for s in strips if s.get("input") == bus]


def _plain(sends):
    return [{"slot": s["slot"], "bus": s["bus"], "bypassed": s["bypassed"],
             "level_db": "-inf" if s["level_db"] == float("-inf") else s["level_db"]}
            for s in sends]


def _send(state, slot, bus):
    found = [s for s in state["sends"] if s["slot"] == int(slot)]
    if not found:
        raise NothingWritten("send_slot_unknown")
    if found[0]["bus"] != bus:
        raise NothingWritten("send_goes_elsewhere")
    return found[0]


def _close(app):
    for popup in list(_popup(app)):
        live._ax.AXUIElementPerformAction(popup, _string("AXCancel"))
    time.sleep(0.5)


def _choose(app, button, path):
    item = _entry(app, _open(app, button), path)
    threading.Thread(target=_press, args=(item,), daemon=True).start()


def _marked(app, button):
    menu = _open(app, button)
    marked = [attr(i, "AXTitle") for i in kids(menu) if attr(i, "AXMenuItemMarkChar")]
    _close(app)
    return marked


def _wait(read, good):
    value = None
    for _ in range(20):
        time.sleep(0.4)
        try:
            value = read()
        except live.LogicError:
            continue
        if good(value):
            return value, True
    return value, False


def add_send(number, name, bus, apply=False, project=None):
    app, target = _start(number, name, project)
    path = _bus_path(bus)
    before = live._strip(target, True)
    if any(s["bus"] == bus for s in before["sends"]):
        raise NothingWritten("send_already_exists")
    empty = [c for c in kids(target) if label(c) in ("Taste „Send“", "sendButton")]
    if not empty:
        raise NothingWritten("no_send_slot")
    result = {"strip": number, "name": name, "before": _plain(before["sends"]),
              "applied": bool(apply)}
    if not apply:
        return result
    channels = _names(app, project)
    _choose(app, empty[0], path)
    after, reached = _wait(lambda: _state(app, project, number, name),
                           lambda s: bus in [x["bus"] for x in s["sends"]])
    result.update(after=_plain(after["sends"]), reached=reached,
                  new_channels=[n for n in _names(app, project) if n not in channels],
                  receivers=_receivers(app, project, bus))
    return result


def remove_send(number, name, slot, bus, apply=False, project=None):
    app, target = _start(number, name, project)
    before = live._strip(target, True)
    send = _send(before, slot, bus)
    result = {"strip": number, "name": name, "before": _plain(before["sends"]),
              "applied": bool(apply)}
    if not apply:
        return result
    _choose(app, live._child(send["_element"], {"Liste"}), ("Kein Send",))
    wanted = [s["bus"] for s in before["sends"] if s["slot"] != int(slot)]
    after, reached = _wait(lambda: _state(app, project, number, name),
                           lambda s: [x["bus"] for x in s["sends"]] == wanted)
    result.update(after=_plain(after["sends"]), reached=reached)
    return result


def set_send_level(number, name, slot, bus, level_db, apply=False, project=None):
    """`level_db` is a number up to 6 or "-inf"; between two steps the nearer is kept."""
    app, target = _start(number, name, project)
    send = _send(live._strip(target, True), slot, bus)
    knob, wanted = send["_knob"], float(level_db)
    if knob is None:
        raise NothingWritten("send_level_not_readable")
    if wanted > 6:
        raise NothingWritten("level_out_of_range")
    result = {"strip": number, "name": name, "bus": bus,
              "before": _plain([send])[0]["level_db"], "applied": bool(apply)}
    if not apply:
        return result

    def shown():
        value = live.decibels(attr(knob, "AXValueDescription"))
        if value is None:
            raise live.LogicError("send_level_not_readable")
        return value

    def step(upward):
        # Logic ignores small changes; a write far away moves exactly one step.
        _write(knob, attr(knob, "AXMaxValue" if upward else "AXMinValue"))
        return shown()

    current, nearest = shown(), False
    for _ in range(600):
        if current == wanted:
            break
        upward = wanted > current
        following = step(upward)
        if following == current:
            break  # end of travel
        if (following - wanted) * (current - wanted) < 0:  # the value lies between steps
            if abs(current - wanted) < abs(following - wanted):
                following = step(not upward)
            current, nearest = following, True
            break
        current = following
    result.update(after="-inf" if current == float("-inf") else current,
                  reached=current == wanted or nearest)
    return result


def set_send_bypass(number, name, slot, bus, bypassed, apply=False, project=None):
    app, target = _start(number, name, project)
    send = _send(live._strip(target, True), slot, bus)
    result = {"strip": number, "name": name, "bus": bus, "before": send["bypassed"],
              "applied": bool(apply)}
    if not apply:
        return result
    if send["bypassed"] != bool(bypassed):
        _press(live._child(send["_element"], {"Umgehen"}))
    after, reached = _wait(
        lambda: _send(_state(app, project, number, name), slot, bus)["bypassed"],
        lambda value: value == bool(bypassed))
    result.update(after=after, reached=reached)
    return result


def set_send_mode(number, name, slot, bus, mode, apply=False, project=None):
    app, target = _start(number, name, project)
    send = _send(live._strip(target, True), slot, bus)
    if mode not in MODES:
        raise NothingWritten("send_mode_unknown")
    result = {"strip": number, "name": name, "bus": bus, "wanted": mode,
              "applied": bool(apply)}
    if not apply:
        return result
    _choose(app, live._child(send["_element"], {"Liste"}), (MODES[mode],))
    time.sleep(1)
    send = _send(_state(app, project, number, name), slot, bus)
    marked = _marked(app, live._child(send["_element"], {"Liste"}))
    result.update(reached=MODES[mode] in marked,
                  after=[k for k, v in MODES.items() if v in marked])
    return result


def _slot_button(target, kind):
    found = [c for c in kids(target) if attr(c, "AXRole") == "AXButton"
             and kind in (attr(c, "AXHelp") or "")]
    if len(found) != 1:
        raise NothingWritten("strip_has_no_such_slot")
    return found[0]


def _route(number, name, field, kind, wanted, apply, project):
    app, target = _start(number, name, project)
    button = _slot_button(target, kind)
    if wanted == "none":
        path, shown = ("Ohne",), None
    elif field == "output" and wanted == "Stereo":
        path, shown = ("Ausgang", "Stereo"), "Stereo"
    else:
        path, shown = _bus_path(wanted), wanted
    result = {"strip": number, "name": name, "before": live.bus_name(label(button)),
              "wanted": wanted, "applied": bool(apply)}
    if not apply:
        return result
    channels = _names(app, project)
    _choose(app, button, path)
    after, reached = _wait(
        lambda: _state(app, project, number, name).get(field),
        lambda value: value == shown if shown else value != result["before"])
    result.update(after=after, reached=reached,
                  new_channels=[n for n in _names(app, project) if n not in channels])
    if field == "output" and str(shown).startswith("Bus "):
        result["receivers"] = _receivers(app, project, shown)
    return result


def set_output(number, name, output, apply=False, project=None):
    """output: "Stereo", "none" or "Bus 1" to "Bus 256"."""
    return _route(number, name, "output", "Output-Slot", output, apply, project)


def set_input(number, name, source, apply=False, project=None):
    """The input of an aux strip: "Bus 1" to "Bus 256", or "none"."""
    return _route(number, name, "input", "Input-Slot", source, apply, project)
