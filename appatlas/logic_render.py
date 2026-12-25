"""Export, bounce and the dialogs on the way, each proven by the file or track it leaves.

A file is written beside the project under the given name; an existing one is refused.
A dialog this module did not expect is left open and reported in `dialogs`.
"""

import struct
import threading
import time

from . import logic_live as live
from . import logic_tracks
from .logic_live import attr, kids, label, walk
from .logic_project import _open_window, _path
from .logic_tracks import _menu, _true
from .logic_write import NothingWritten, _prepare, _press, _string, _write

MIDI = ("Ablage", "Exportieren", "Alle MIDI-Spuren als MIDI-Datei …")
TRACK = ("Ablage", "Exportieren", "1 Spur als Audiodatei …")
MIX = ("Ablage", "Bouncen", "Projekt oder Abschnitt …")
IN_PLACE = ("Ablage", "Bouncen", "Spur an gleicher Stelle …")


def _is_plugin_window(window):
    return {"Link", "vergleichen"} <= {label(c) for c in kids(window)}


def _windows(app):
    """Everything in front of the project: dialog windows, panels and sheets."""
    found = []
    for window in attr(app, "AXWindows") or []:
        if attr(window, "AXSubrole") != "AXStandardWindow":
            found.append(window)
        found += [c for c in kids(window) if attr(c, "AXRole") == "AXSheet"]
    return [w for w in found if not _is_plugin_window(w) and _buttons(w)]


def _buttons(window):
    return {attr(e, "AXTitle"): e for e in walk(window, limit=12)
            if attr(e, "AXRole") == "AXButton" and attr(e, "AXTitle")}


def _identified(window):
    return {attr(e, "AXIdentifier"): e for e in walk(window, limit=12) if attr(e, "AXIdentifier")}


def _describe(window):
    texts = [attr(e, "AXValue") for e in walk(window, limit=8)
             if attr(e, "AXRole") == "AXStaticText"]
    return {"title": attr(window, "AXTitle") or "",
            "texts": [t for t in texts if isinstance(t, str) and t.strip()][:30],
            "buttons": sorted(_buttons(window))[:20]}


def dialogs():
    """Every dialog, panel and sheet Logic shows, with its texts and buttons."""
    _prepare()
    app = live.logic()
    return {"dialogs": [_describe(w) for w in _windows(app)]}


def answer_dialog(title, button, apply=False):
    """Press one named button of the one dialog with this title."""
    _prepare()
    app = live.logic()
    found = [w for w in _windows(app) if (attr(w, "AXTitle") or "") == title]
    if len(found) != 1 or button not in _buttons(found[0]):
        raise NothingWritten("dialog_or_button_not_found")
    result = {"dialog": _describe(found[0]), "button": button, "applied": bool(apply)}
    if apply:
        _press(_buttons(found[0])[button])
        time.sleep(1.5)
        after = [_describe(w) for w in _windows(app)]
        result.update(after=after, reached=result["dialog"] not in after)
    return result


def _wait_window(app, test, seconds=20):
    for _ in range(int(seconds / 0.4)):
        for window in _windows(app):
            if test(window):
                return window
        time.sleep(0.4)
    return None


def _is_save_panel(window):
    return "saveAsNameTextField" in _identified(window)


def _front(app, project):
    if _windows(app):
        raise NothingWritten("another_dialog_is_open")
    _true(app, "AXFrontmost")
    time.sleep(0.8)
    _true(_open_window(app, project), "AXMain")


def _target(app, project, name, suffix):
    path = _path(_open_window(app, project))
    if path is None or "/" in name or not name:
        raise NothingWritten("project_never_saved" if path is None else "name_invalid")
    stem = name[:-len(suffix)] if name.lower().endswith(suffix) else name
    target = path.parent / f"{stem}{suffix}"
    if target.exists():
        raise NothingWritten("target_exists")
    return target


def _choose_folder(panel, name):
    """Pick the folder from the panel's location popup (it lists recent folders)."""
    popup = _identified(panel).get("where popup")
    if popup is None or attr(popup, "AXValue") == name:
        return popup is not None
    threading.Thread(target=_press, args=(popup,), daemon=True).start()
    time.sleep(2)
    menus = [c for c in kids(popup) if attr(c, "AXRole") == "AXMenu"]
    if not menus:
        return False
    entries = [i for i in kids(menus[0]) if attr(i, "AXTitle") == name]
    if entries:
        _press(entries[0])
    else:
        live._ax.AXUIElementPerformAction(menus[0], _string("AXCancel"))
    time.sleep(1.5)
    return attr(_identified(panel).get("where popup"), "AXValue") == name


def _save_as(app, panel, target):
    """Name the file in the project's folder; the file itself is checked afterwards."""
    if not _choose_folder(panel, target.parent.name):
        _press(_identified(panel)["CancelButton"])
        raise NothingWritten("save_folder_is_elsewhere")
    parts = _identified(panel)
    field = parts["saveAsNameTextField"]
    live._ax.AXUIElementSetAttributeValue(field, _string("AXValue"), _string(target.name))
    time.sleep(0.5)
    if attr(field, "AXValue") != target.name:
        _press(parts["CancelButton"])
        raise NothingWritten("name_not_accepted")
    _press(_identified(panel)["OKButton"])


def _wait_file(app, target, seconds=1800):
    """Until the file stops growing, holds all the data its header announces and no
    progress window is left. A long export takes minutes and pauses on the way."""
    size, still = -1, 0
    for _ in range(int(seconds / 0.5)):
        time.sleep(0.5)
        now = target.stat().st_size if target.is_file() else -1
        still = still + 1 if now == size and now > 0 else 0
        size = now
        if still >= 4 and not _windows(app):
            if target.suffix.lower() != ".wav" or _audio_facts(target).get("complete"):
                return True
    return False


def _midi_facts(path):
    data = path.read_bytes()
    if data[:4] != b"MThd":
        return {"valid": False}
    _, _, tracks, division = struct.unpack(">IHHH", data[4:14])
    return {"valid": True, "midi_tracks": tracks, "ticks_per_beat": division}


def _audio_facts(path):
    data = path.read_bytes()[:12]
    kind = "wave" if data[:4] == b"RIFF" else "aiff" if data[:4] == b"FORM" else "unknown"
    facts = {"valid": kind != "unknown", "format": kind}
    if kind == "wave":
        with path.open("rb") as handle:
            handle.seek(12)
            rate = None
            while True:
                head = handle.read(8)
                if len(head) < 8:
                    break
                name, length = head[:4], struct.unpack("<I", head[4:])[0]
                if name == b"fmt ":
                    chunk = handle.read(length)
                    rate = struct.unpack("<I", chunk[8:12])[0]
                    continue
                if name == b"data" and rate:
                    # Logic writes the header first, with the final length.
                    facts["seconds"] = round(length / rate, 2)
                    facts["complete"] = path.stat().st_size >= handle.tell() + length
                    break
                handle.seek(length + (length & 1), 1)
    return facts


def _result(app, target, done, facts):
    return {"target": str(target), "applied": True,
            "reached": done and facts["valid"] and facts.get("complete", True),
            "bytes": target.stat().st_size if target.is_file() else 0, "file": facts,
            "dialogs": [_describe(w) for w in _windows(app)]}


def export_midi(project, name, apply=False):
    _prepare()
    app = live.logic()
    target = _target(app, project, name, ".mid")
    if not apply:
        return {"target": str(target), "applied": False}
    _front(app, project)
    _menu(app, MIDI)
    panel = _wait_window(app, _is_save_panel)
    if panel is None:
        raise NothingWritten("save_dialog_did_not_open")
    _save_as(app, panel, target)
    done = _wait_file(app, target, 60)
    return _result(app, target, done, _midi_facts(target) if target.is_file() else {"valid": False})


def export_track(project, number, track, apply=False):
    """One track as Logic's own audio export into the project's folder. Logic names the
    file after the track and may add a running number, so the new file is looked for."""
    _prepare()
    app = live.logic()
    path = _path(_open_window(app, project))
    if path is None or "/" in track:
        raise NothingWritten("project_never_saved" if path is None else "name_invalid")
    folder = path.parent

    def files():
        return {f for f in folder.iterdir() if f.suffix.lower() == ".wav"
                and f.name.startswith(track)}

    if not apply:
        return {"folder": str(folder), "applied": False}
    before = files()
    _front(app, project)
    logic_tracks._focus(app, project, number, track)
    _menu(app, TRACK)
    panel = _wait_window(app, lambda w: "Exportieren" in _buttons(w))
    if panel is None:
        raise NothingWritten("export_dialog_did_not_open")
    if not _choose_folder(panel, folder.name):
        _press(_buttons(panel)["Abbrechen"])
        raise NothingWritten("save_folder_is_elsewhere")
    _press(_buttons(panel)["Exportieren"])
    for _ in range(120):
        time.sleep(0.5)
        if files() - before:
            break
    new = sorted(files() - before)
    if len(new) != 1:
        return {"folder": str(folder), "applied": True, "reached": False,
                "dialogs": [_describe(w) for w in _windows(app)]}
    done = _wait_file(app, new[0])
    return _result(app, new[0], done, _audio_facts(new[0]))


def _end_bar(dialog, bar):
    """The end position of the bounce range: its first segment counts bars."""
    groups = [e for e in walk(dialog, limit=8)
              if attr(e, "AXRole") == "AXGroup" and label(e).startswith("\t")]
    if len(groups) != 2:
        raise NothingWritten("bounce_range_not_found")
    slider = next(e for e in kids(groups[1]) if attr(e, "AXRole") == "AXSlider")
    for _ in range(2000):
        current = int(attr(slider, "AXValueDescription"))
        if current == bar:
            return
        # Raw values grow linearly with the bar number; bar 1 is the minimum.
        step = ((attr(slider, "AXValue") - attr(slider, "AXMinValue")) / (current - 1)
                if current > 1 else attr(slider, "AXMinValue") / 10)
        _write(slider, attr(slider, "AXValue") + (step if bar > current else -step))
        if int(attr(slider, "AXValueDescription")) == current:
            break
    raise NothingWritten("bounce_range_not_set")


def bounce_project(project, name, end_bar, apply=False):
    """Offline bounce of the mix from the start to the given bar, as one WAV file."""
    _prepare()
    app = live.logic()
    target = _target(app, project, name, ".wav")
    if not apply:
        return {"target": str(target), "applied": False}
    _front(app, project)
    _menu(app, MIX)
    dialog = _wait_window(app, lambda w: (attr(w, "AXTitle") or "").endswith("bouncen"))
    if dialog is None:
        raise NothingWritten("bounce_dialog_did_not_open")
    try:
        _end_bar(dialog, int(end_bar))
        types = [attr(e, "AXValue") for e in walk(dialog, limit=8)
                 if attr(e, "AXRole") == "AXPopUpButton"]
        if "WAVE" not in types:
            raise NothingWritten("bounce_format_is_not_wave")
    except NothingWritten:
        _press(_buttons(dialog)["Abbrechen"])
        raise
    _press(_buttons(dialog)["OK"])
    panel = _wait_window(app, _is_save_panel)
    if panel is None:
        raise live.LogicError("save_dialog_did_not_open")
    _save_as(app, panel, target)
    done = _wait_file(app, target)
    return _result(app, target, done, _audio_facts(target) if target.is_file()
                   else {"valid": False})


def bounce_track(project, number, track, name, apply=False):
    """Bounce in place into a new track; the original track and its regions stay."""
    _prepare()
    app = live.logic()
    before = [n for _, n, _ in logic_tracks._headers(app, project)]
    if not name or name in before:
        raise NothingWritten("name_invalid")
    header = next((h for n, t, h in logic_tracks._headers(app, project)
                   if (n, t) == (number, track)), None)
    if header is None:
        raise NothingWritten("track_does_not_match")
    if label(header).endswith(", stumm"):  # Logic then creates neither track nor file
        raise NothingWritten("muted_track_gives_no_bounce")
    if not apply:
        return {"before": before, "applied": False}
    _front(app, project)
    logic_tracks._focus(app, project, number, track)
    _menu(app, IN_PLACE)
    dialog = _wait_window(app, lambda w: "OK" in _buttons(w) and any(
        attr(e, "AXTitle") == "Neue Spur" for e in walk(w, limit=8)))
    if dialog is None:
        raise NothingWritten("bounce_dialog_did_not_open")
    field = next(e for e in walk(dialog, limit=8) if attr(e, "AXRole") == "AXTextField")
    live._ax.AXUIElementSetAttributeValue(field, _string("AXValue"), _string(name))
    new = next(e for e in walk(dialog, limit=8) if attr(e, "AXTitle") == "Neue Spur")
    if not attr(new, "AXValue"):
        _press(new)
    _press(_buttons(dialog)["OK"])
    after = before
    for _ in range(600):
        time.sleep(1)
        if not _windows(app):
            after = [n for _, n, _ in logic_tracks._headers(app, project)]
            if len(after) > len(before):
                break
    return {"before": before, "after": after, "applied": True,
            "reached": len(after) == len(before) + 1 and track in after,
            "dialogs": [_describe(w) for w in _windows(app)]}
