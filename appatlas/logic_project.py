"""Save, save as, close and open Logic projects, checked against the file system.

A question Logic asks (save changes, replace, missing plug-in) is reported, never
answered: the caller sees it in `dialogs`.
"""

import subprocess
import time
import urllib.parse
from pathlib import Path

from . import logic_live as live
from .logic_live import attr, walk
from .logic_tracks import _menu, _true
from .logic_write import NothingWritten, _prepare, _press, _string


def _path(window):
    url = attr(window, "AXDocument")
    return Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)) if url else None


def _open_window(app, project):
    return live.project_window(app, project)[1]


def _stamp(path):
    data = path / "Alternatives/000/ProjectData"
    return data.stat().st_mtime_ns if data.is_file() else None


def current(project):
    _prepare()
    path = _path(_open_window(live.logic(), project))
    return {"project": project, "path": str(path) if path else None}


def save(project, apply=False):
    _prepare()
    app = live.logic()
    path = _path(_open_window(app, project))
    if path is None:
        raise NothingWritten("project_never_saved")
    result = {"path": str(path), "applied": bool(apply)}
    if not apply:
        return result
    before = _stamp(path)
    _true(app, "AXFrontmost")
    time.sleep(0.8)
    _true(_open_window(app, project), "AXMain")
    _menu(app, ("Ablage", "Sichern"))
    for _ in range(40):
        time.sleep(0.5)
        if _stamp(path) != before:
            break
    result.update(reached=_stamp(path) != before, dialogs=live.blocking(app))
    return result


def save_as(project, name, apply=False):
    """Save under a new name beside the open project; an existing file is refused."""
    _prepare()
    app = live.logic()
    path = _path(_open_window(app, project))
    if path is None or "/" in name or not name:
        raise NothingWritten("project_never_saved" if path is None else "name_invalid")
    stem = name[:-len(".logicx")] if name.endswith(".logicx") else name
    target = path.parent / f"{stem}.logicx"
    if target.exists():
        raise NothingWritten("target_exists")
    result = {"path": str(path), "target": str(target), "applied": bool(apply)}
    if not apply:
        return result
    _true(app, "AXFrontmost")
    time.sleep(0.8)
    _menu(app, ("Ablage", "Sichern unter …"))
    for _ in range(30):  # the panel can take seconds to appear
        sheets = [w for w in attr(app, "AXWindows") or [] if attr(w, "AXTitle") == "Sichern"]
        if sheets and any(attr(e, "AXIdentifier") == "saveAsNameTextField"
                          for e in walk(sheets[0], limit=5)):
            break
        time.sleep(0.5)
    if len(sheets) != 1:
        raise NothingWritten("save_dialog_did_not_open")
    parts = {attr(e, "AXIdentifier"): e for e in walk(sheets[0], limit=5)}
    field = parts["saveAsNameTextField"]
    live._ax.AXUIElementSetAttributeValue(field, _string("AXValue"), _string(target.name))
    time.sleep(0.5)
    if attr(field, "AXValue") != target.name:
        _press(parts["CancelButton"])
        raise NothingWritten("name_not_accepted")
    _press(parts["OKButton"])
    for _ in range(60):
        time.sleep(0.5)
        if _stamp(target) is not None:
            break
    time.sleep(3)
    result.update(reached=_stamp(target) is not None, dialogs=live.blocking(app))
    return result


def _titles(app):
    return [attr(w, "AXTitle") or "" for w in attr(app, "AXWindows") or []]


def close(project, apply=False):
    _prepare()
    app = live.logic()
    _open_window(app, project)
    stem = project[:-len(".logicx")] if project.endswith(".logicx") else project
    title = f"{stem}.logicx - "
    result = {"project": project, "applied": bool(apply)}
    if not apply:
        return result
    _true(app, "AXFrontmost")
    time.sleep(0.8)
    _menu(app, ("Ablage", "Projekt schließen"))
    for _ in range(30):
        time.sleep(0.5)
        if not any(t.startswith(title) for t in _titles(app)):
            break
    still = any(t.startswith(title) for t in _titles(app))
    result.update(reached=not still, dialogs=live.blocking(app))
    return result


def open_project(path, apply=False):
    _prepare()
    target = Path(path)
    if target.suffix != ".logicx" or not target.is_dir():
        raise NothingWritten("not_a_project")
    result = {"path": str(target), "applied": bool(apply)}
    if not apply:
        return result
    subprocess.run(["open", "-a", "Logic Pro", str(target)], check=True)
    title = f"{target.name} - Spuren"
    shown, app = False, live.logic()
    for _ in range(180):
        time.sleep(1)
        shown = title in _titles(app)
        # Logic shows passing windows while it loads; a question stays.
        if shown:
            break
    result.update(reached=shown, dialogs=live.blocking(app))
    return result
