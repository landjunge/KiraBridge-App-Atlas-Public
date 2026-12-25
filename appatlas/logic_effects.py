"""Effect slots and plug-in settings: insert at a position, replace, move, presets.

Logic offers no menu entry to move a plug-in. A move copies the plug-in's setting,
inserts the same plug-in at the target, pastes, compares every parameter the Controls
view shows, hands the original's automation points to the copy's event channel and only
then removes the original; Logic would delete them with it. Anything Logic does not put
into a setting stays behind.
"""

import re
import threading
import time

from . import logic_automation
from . import logic_live as live
from .logic_live import attr, kids, label, walk
from .logic_write import (NothingWritten, _append_slot, _entry, _find_strip, _open, _plugin_window, _popup,
                          _prepare, _press, _string, close_windows, effect, parameter, rows, strip)


def _close_menus(app):
    for popup in list(_popup(app)):
        live._ax.AXUIElementPerformAction(popup, _string("AXCancel"))
    time.sleep(0.5)


def _state(app, project, number, name):
    return live._strip(_find_strip(app, project, number, name), True)


def _chain(app, project, number, name):
    return [s["plugin"] for s in _state(app, project, number, name)["inserts"]]


def _slot(state, slot, plugin):
    found = [s for s in state["inserts"] if s["slot"] == int(slot)]
    if not found:
        raise NothingWritten("slot_unknown")
    if found[0]["plugin"] != plugin:
        raise NothingWritten("slot_holds_other_plugin")
    return found[0]


def _insert_button(target, state, position):
    """The mark above an occupied slot inserts before it; behind the last: an empty slot."""
    if position == len(state["inserts"]) + 1:
        return _append_slot(target)
    plugin = state["inserts"][position - 1]["_element"]
    height = live.top(plugin)
    above = [c for c in kids(target) if label(c) == "Takt einfügen" and height is not None
             and live.top(c) is not None and 0 <= height - live.top(c) <= 3]
    if len(above) != 1:
        raise NothingWritten("insert_mark_not_found")
    return above[0]


def _choose(app, button, path):
    item = _entry(app, _open(app, button), path)
    # Loading a plug-in opens its window and only then returns.
    threading.Thread(target=_press, args=(item,), daemon=True).start()


def _await_chain(app, project, number, name, wanted):
    chain = None
    for _ in range(30):
        time.sleep(0.4)
        try:  # Logic may show no window at all while a plug-in loads
            chain = _chain(app, project, number, name)
        except live.LogicError:
            continue
        if chain == wanted:
            break
    return chain


def insert_at(number, name, path, position, apply=False, project=None):
    """path: menu path "Delay/Tape Delay"; position: slot the new plug-in gets."""
    _prepare()
    app = live.logic()
    target = _find_strip(app, project, number, name)
    state = live._strip(target, True)
    before = [s["plugin"] for s in state["inserts"]]
    position = int(position)
    if not 1 <= position <= len(before) + 1:
        raise NothingWritten("position_out_of_range")
    button = _insert_button(target, state, position)
    new = str(path).split("/")
    result = {"strip": number, "name": name, "before": before, "applied": bool(apply)}
    if not apply:
        return result
    _choose(app, button, new)
    wanted = before[:position - 1] + [new[-1]] + before[position - 1:]
    after = _await_chain(app, project, number, name, wanted)
    result.update(after=after, reached=after == wanted)
    return result


def replace(number, name, slot, plugin, path, apply=False, project=None):
    _prepare()
    app = live.logic()
    state = _state(app, project, number, name)
    before = [s["plugin"] for s in state["inserts"]]
    element = _slot(state, slot, plugin)["_element"]
    new = str(path).split("/")
    result = {"strip": number, "name": name, "before": before, "applied": bool(apply)}
    if not apply:
        return result
    _choose(app, live._child(element, {"Liste"}), new)
    wanted = before[:int(slot) - 1] + [new[-1]] + before[int(slot):]
    after = _await_chain(app, project, number, name, wanted)
    result.update(after=after, reached=after == wanted)
    return result


def _controls(app, window):
    views = [c for c in kids(window) if attr(c, "AXRole") == "AXMenuButton"]
    if views and attr(views[0], "AXTitle") != "Regler":
        menu = _open(app, views[0])
        _press(_entry(app, menu, ("Regler",)))
        time.sleep(1.5)


def _open_slot(app, state, slot, plugin, name):
    close_windows()
    element = _slot(state, slot, plugin)["_element"]
    opens = [c for c in kids(element) if attr(c, "AXRole") == "AXButton" and label(c) != "Liste"]
    if len(opens) != 1:
        raise live.LogicError("slot_has_no_open_button")
    threading.Thread(target=_press, args=(opens[0],), daemon=True).start()
    for _ in range(30):
        time.sleep(0.4)
        try:
            window = _plugin_window(app, name, plugin)
        except live.LogicError:
            continue
        _controls(app, window)
        return _plugin_window(app, name, plugin)
    raise live.LogicError("plugin_window_not_open")


def open_effect(number, name, slot, plugin, apply=False, project=None):
    """Open one effect's window in Controls view, for parameters and presets."""
    _prepare()
    app = live.logic()
    state = _state(app, project, number, name)
    _slot(state, slot, plugin)
    result = {"strip": number, "name": name, "plugin": plugin, "applied": bool(apply)}
    if not apply:
        return result
    window = _open_slot(app, state, slot, plugin, name)
    result.update(reached=True,
                  controls_view=any(attr(e, "AXRole") == "AXRow" for e in walk(window)))
    return result


def _setting_button(window, plugin):
    """The pop-up in front of the plug-in's name in the window head."""
    popups = []
    for child in kids(window):
        role = attr(child, "AXRole")
        if role == "AXPopUpButton":
            popups.append(child)
        elif role == "AXStaticText" and attr(child, "AXValue") == plugin and popups:
            return popups[-1]
    raise NothingWritten("setting_menu_not_found")


COMMANDS = {"Setting", "Widerrufen", "Wiederholen", "Weiter", "Zurück", "Kopieren", "Einsetzen",
            "Laden …", "Sichern", "Sichern unter …", "Kopie sichern unter …",
            "Als Standard sichern", "Standard aufrufen", "Löschen",
            "Plug-in-Undo-Schritte in Projekt-Undo-Verlauf einbeziehen"}


def presets(title, plugin):
    """Preset names as "folder/name", from the menu of the open window."""
    _prepare()
    app = live.logic()
    button = _setting_button(_plugin_window(app, title, plugin), plugin)
    menu = _open(app, button)
    found = []

    def collect(menu, prefix, depth):
        for item in kids(menu):
            text = attr(item, "AXTitle")
            if not text or (not prefix and text in COMMANDS):
                continue
            below = [c for c in kids(item) if attr(c, "AXRole") == "AXMenu"]
            if not below:
                found.append(prefix + text)
            elif depth < 3:
                if not kids(below[0]):
                    _press(item)
                    time.sleep(0.4)
                collect(below[0], f"{prefix}{text}/", depth + 1)

    collect(menu, "", 0)
    _close_menus(app)
    return {"window": title, "plugin": plugin, "current": attr(button, "AXValue"),
            "presets": found}


def load_preset(title, plugin, preset, apply=False):
    _prepare()
    app = live.logic()
    window = _plugin_window(app, title, plugin)
    button = _setting_button(window, plugin)
    path = str(preset).split("/")
    if path[0] in COMMANDS:
        raise NothingWritten("not_a_preset")
    result = {"window": title, "plugin": plugin, "before": attr(button, "AXValue"),
              "applied": bool(apply)}
    item = _entry(app, _open(app, button), path)
    if not apply:
        _close_menus(app)
        return result
    _press(item)
    for _ in range(20):
        time.sleep(0.4)
        shown = attr(_setting_button(_plugin_window(app, title, plugin), plugin), "AXValue")
        if shown == path[-1]:
            break
    result.update(after=shown, reached=shown == path[-1])
    return result


def _values(window):
    return {entry["id"]: entry.get("raw") for entry, _ in rows(window)}


def _command(app, window, plugin, text):
    menu = _open(app, _setting_button(window, plugin))
    _press(_entry(app, menu, (text,)))
    time.sleep(1.5)


def _sidechain(window):
    children = kids(window)
    for index, child in enumerate(children):
        if attr(child, "AXValue") == "Sidechain:" and index:
            return attr(children[index - 1], "AXValue")
    return None


def _channel(app, project, number, name, slot, plugin, lanes):
    """The event channel of the plug-in in this slot, as Logic itself names it: one
    parameter is nudged and put back, then the track header shows "<n> <plug-in>: …"."""
    window = _open_slot(app, _state(app, project, number, name), slot, plugin, name)
    # The last number: writing an automated parameter moves the point under the playhead,
    # and automation usually sits on a plug-in's first, main controls.
    entry = next((e for e, _ in reversed(list(rows(window))) if e["type"] == "number"
                  and e["enabled"] and e["raw_min"] < e["raw_max"]), None)
    if entry is None:
        close_windows()
        raise live.LogicError("no_parameter_to_identify_the_slot")
    raw = entry["raw"]
    parameter(name, plugin, entry["id"], raw + (1 if raw < entry["raw_max"] else -1), True)
    time.sleep(0.8)
    shown = lanes.shown()
    parameter(name, plugin, entry["id"], raw, True)
    close_windows()
    found = re.match(r"(\d+) (.+?):", shown or "")
    if not found or found.group(2) != plugin:
        raise live.LogicError("automation_lane_not_identified")
    return int(found.group(1)) + 1


def _carry_automation(app, project, number, name, plugin, old, position, automated):
    """Hand the original's points to the copy; Logic deletes them with the original.
    Returns the points as they must read afterwards and how many changed hands."""
    with logic_automation.AutoSelect(app, project, number, name) as lanes:
        source = _channel(app, project, number, name, old, plugin, lanes)
        target = _channel(app, project, number, name, position, plugin, lanes)
    current = logic_automation.plugin_points(project, number, name)
    # Inserting above renumbers channels but keeps their order.
    renumbered = dict(zip(sorted({p["channel"] for p in automated}),
                          sorted({p["channel"] for p in current})))
    if source == target or len(current) != len(automated):
        raise live.LogicError("automation_lane_not_identified")
    wanted, carried = [], 0
    for point in automated:
        channel = renumbered[point["channel"]]
        carried += channel == source
        wanted.append((target if channel == source else channel, point["parameter"],
                       point["position"], point["value"]))
    if carried:
        logic_automation.rechannel(project, number, name, source, target)
    # Identifying the slots touched a control, which rounds a point under the playhead.
    logic_automation.restore_values(project, number, name, wanted)
    return sorted(wanted), carried


def _tuples(points):
    return sorted((p["channel"], p["parameter"], p["position"], p["value"]) for p in points)


def move(number, name, slot, plugin, to, apply=False, project=None):
    _prepare()
    app = live.logic()
    state = _state(app, project, number, name)
    before = [s["plugin"] for s in state["inserts"]]
    slot, to = int(slot), int(to)
    source = _slot(state, slot, plugin)
    if not 1 <= to <= len(before) or to == slot:
        raise NothingWritten("target_out_of_range")
    result = {"strip": number, "name": name, "before": before, "applied": bool(apply)}
    if not apply:
        return result
    window = _open_slot(app, state, slot, plugin, name)
    if _sidechain(window) not in (None, "Intern"):
        close_windows()
        raise NothingWritten("sidechain_would_be_lost")
    values = _values(window)
    if not values:
        close_windows()
        raise NothingWritten("settings_not_verifiable")
    close_windows()
    automated = logic_automation.plugin_points(project, number, name)
    window = _open_slot(app, _state(app, project, number, name), slot, plugin, name)
    _command(app, window, plugin, "Kopieren")
    close_windows()
    wanted = list(before)
    wanted.insert(to - 1, wanted.pop(slot - 1))
    position = to if to < slot else to + 1
    target = _find_strip(app, project, number, name)
    fresh = live._strip(target, True)
    # No category path is needed: the plug-in just in use heads the menu under "Benutzt".
    _choose(app, _insert_button(target, fresh, position), (plugin,))
    inserted = before[:position - 1] + [plugin] + before[position - 1:]
    if _await_chain(app, project, number, name, inserted) != inserted:
        raise live.LogicError("copy_not_inserted")
    copy = _open_slot(app, _state(app, project, number, name), position, plugin, name)
    _command(app, copy, plugin, "Einsetzen")
    for attempt in range(10):  # the window is briefly gone while the setting loads
        try:
            carried = _values(_plugin_window(app, name, plugin))
            break
        except live.LogicError:
            if attempt == 9:
                raise
            time.sleep(0.5)
    close_windows()
    if carried != values:
        different = sorted(k for k in values if carried.get(k) != values[k])
        result.update(after=_chain(app, project, number, name), reached=False,
                      different=different[:20], original_kept=True)
        return result
    old = slot if to > slot else slot + 1
    if source["bypassed"]:
        strip(number, name, f"bypass:{position}", 1, True, project, plugin)
    expected, handed = None, 0
    if automated:
        try:
            expected, handed = _carry_automation(app, project, number, name, plugin, old,
                                                 position, automated)
        except live.LogicError as error:
            result.update(after=_chain(app, project, number, name), reached=False,
                          original_kept=True, automation=str(error))
            return result
        if _tuples(logic_automation.plugin_points(project, number, name)) != expected:
            result.update(after=_chain(app, project, number, name), reached=False,
                          original_kept=True, automation="points_not_handed_over")
            return result
    effect(number, name, "remove", old, True, project, plugin)
    after = _await_chain(app, project, number, name, wanted)
    result.update(after=after, reached=after == wanted, parameters_compared=len(values))
    if automated:
        left = logic_automation.plugin_points(project, number, name)
        kept = _tuples(left) == expected
        result.update(automation={"plugin_points": len(automated), "handed_over": handed,
                                  "kept": kept})
        result["reached"] = result["reached"] and kept
    return result
