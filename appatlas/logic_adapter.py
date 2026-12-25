"""The adapter routes `macos.logic.live`: the open Logic project, read and written.

Same answer shape as runners.run. A write is made once and read back; a value
that was not reached is an answer with accepted=False and what is there now.
An error after writing began raises Uncertain: observe, do not repeat.
"""

import time
from pathlib import Path

from . import (logic_automation, logic_effects, logic_live, logic_project, logic_render,
               logic_routing, logic_timeline, logic_tracks, logic_write)
from .jxa import Blocked
from .schema import digest

ADAPTER = "macos.logic.live"


class Uncertain(RuntimeError):
    pass


def fingerprint():
    files = [Path(__file__)] + [Path(m.__file__) for m in
                                (logic_live, logic_write, logic_tracks, logic_automation,
                                 logic_project, logic_routing, logic_effects, logic_timeline,
                             logic_render)]
    return digest(b"".join(f.read_bytes().replace(b"\r\n", b"\n") for f in files))


def _strip(v, control, value, apply, plugin=None):
    return logic_write.strip(v["strip"], v["name"], control, value, apply, v["project"], plugin)


def _send(v):
    return v["strip"], v["name"], int(v["slot"]), v["bus"]


def _region(v):
    return v["project"], v["track"], v["name"], v["region"], v["start"]


def _track(v):
    return v["project"], v["track"], v["name"]


# operation: (writes, parameters, call)
OPERATIONS = {
    "tracks": (False, ("project",), lambda v, _: logic_live.tracks(v["project"])),
    "mixer": (False, ("project",), lambda v, _: logic_live.mixer(v["project"])),
    "transport": (False, ("project",), lambda v, _: logic_live.transport(v["project"])),
    "parameters": (False, ("window", "plugin"),
                   lambda v, _: logic_write.parameters(v["window"], v["plugin"])),
    "set_parameter": (True, ("window", "plugin", "parameter", "raw"),
                      lambda v, apply: logic_write.parameter(
                          v["window"], v["plugin"], v["parameter"], float(v["raw"]), apply)),
    "set_strip": (True, ("project", "strip", "name", "control", "value"),
                  lambda v, apply: _strip(v, v["control"], v["value"], apply)),
    "set_bypass": (True, ("project", "strip", "name", "slot", "plugin", "bypassed"),
                   lambda v, apply: _strip(v, f"bypass:{int(v['slot'])}",
                                           int(bool(v["bypassed"])), apply, v["plugin"])),
    "insert_effect": (True, ("project", "strip", "name", "path"),
                      lambda v, apply: logic_write.effect(
                          v["strip"], v["name"], "insert", v["path"], apply, v["project"])),
    "remove_effect": (True, ("project", "strip", "name", "slot", "plugin"),
                      lambda v, apply: logic_write.effect(
                          v["strip"], v["name"], "remove", v["slot"], apply, v["project"],
                          v["plugin"])),
    "regions": (False, ("project",), lambda v, _: logic_timeline.regions(v["project"])),
    "split_region": (True, ("project", "track", "name", "region", "start", "bar"),
                     lambda v, apply: logic_timeline.split_region(*_region(v), v["bar"], apply)),
    "move_region": (True, ("project", "track", "name", "region", "start", "bar"),
                    lambda v, apply: logic_timeline.move_region(*_region(v), v["bar"], apply)),
    "delete_region": (True, ("project", "track", "name", "region", "start"),
                      lambda v, apply: logic_timeline.delete_region(*_region(v), apply)),
    "markers": (False, ("project",), lambda v, _: logic_timeline.markers(v["project"])),
    "create_marker": (True, ("project", "bar"),
                      lambda v, apply: logic_timeline.create_marker(v["project"], v["bar"], apply)),
    "delete_marker": (True, ("project", "bar"),
                      lambda v, apply: logic_timeline.delete_marker(v["project"], v["bar"], apply)),
    "set_playhead": (True, ("project", "bar", "beat"),
                     lambda v, apply: logic_timeline.set_playhead(
                         v["project"], v["bar"], v["beat"], apply)),
    "set_cycle": (True, ("project", "on"),
                  lambda v, apply: logic_timeline.set_cycle(v["project"], v["on"], apply)),
    "set_playback": (True, ("project", "playing"),
                     lambda v, apply: logic_timeline.set_playback(
                         v["project"], v["playing"], apply)),
    "dialogs": (False, (), lambda v, _: logic_render.dialogs()),
    "answer_dialog": (True, ("title", "button"),
                      lambda v, apply: logic_render.answer_dialog(v["title"], v["button"], apply)),
    "export_midi": (True, ("project", "file_name"),
                    lambda v, apply: logic_render.export_midi(v["project"], v["file_name"], apply)),
    "export_track": (True, ("project", "track", "name"),
                     lambda v, apply: logic_render.export_track(*_track(v), apply)),
    "bounce_project": (True, ("project", "file_name", "end_bar"),
                       lambda v, apply: logic_render.bounce_project(
                           v["project"], v["file_name"], v["end_bar"], apply)),
    "bounce_track": (True, ("project", "track", "name", "new_name"),
                     lambda v, apply: logic_render.bounce_track(*_track(v), v["new_name"], apply)),
    "insert_effect_at": (True, ("project", "strip", "name", "path", "position"),
                         lambda v, apply: logic_effects.insert_at(
                             v["strip"], v["name"], v["path"], v["position"], apply,
                             v["project"])),
    "replace_effect": (True, ("project", "strip", "name", "slot", "plugin", "path"),
                       lambda v, apply: logic_effects.replace(
                           v["strip"], v["name"], v["slot"], v["plugin"], v["path"], apply,
                           v["project"])),
    "move_effect": (True, ("project", "strip", "name", "slot", "plugin", "to"),
                    lambda v, apply: logic_effects.move(
                        v["strip"], v["name"], v["slot"], v["plugin"], v["to"], apply,
                        v["project"])),
    "open_effect_window": (True, ("project", "strip", "name", "slot", "plugin"),
                           lambda v, apply: logic_effects.open_effect(
                               v["strip"], v["name"], v["slot"], v["plugin"], apply,
                               v["project"])),
    "presets": (False, ("window", "plugin"),
                lambda v, _: logic_effects.presets(v["window"], v["plugin"])),
    "load_preset": (True, ("window", "plugin", "preset"),
                    lambda v, apply: logic_effects.load_preset(
                        v["window"], v["plugin"], v["preset"], apply)),
    "add_send": (True, ("project", "strip", "name", "bus"),
                 lambda v, apply: logic_routing.add_send(
                     v["strip"], v["name"], v["bus"], apply, v["project"])),
    "remove_send": (True, ("project", "strip", "name", "slot", "bus"),
                    lambda v, apply: logic_routing.remove_send(*_send(v), apply, v["project"])),
    "set_send_level": (True, ("project", "strip", "name", "slot", "bus", "level_db"),
                       lambda v, apply: logic_routing.set_send_level(
                           *_send(v), v["level_db"], apply, v["project"])),
    "set_send_bypass": (True, ("project", "strip", "name", "slot", "bus", "bypassed"),
                        lambda v, apply: logic_routing.set_send_bypass(
                            *_send(v), v["bypassed"], apply, v["project"])),
    "set_send_mode": (True, ("project", "strip", "name", "slot", "bus", "mode"),
                      lambda v, apply: logic_routing.set_send_mode(
                          *_send(v), v["mode"], apply, v["project"])),
    "set_output": (True, ("project", "strip", "name", "output"),
                   lambda v, apply: logic_routing.set_output(
                       v["strip"], v["name"], v["output"], apply, v["project"])),
    "set_input": (True, ("project", "strip", "name", "source"),
                  lambda v, apply: logic_routing.set_input(
                      v["strip"], v["name"], v["source"], apply, v["project"])),
    "open_window": (True, ("project", "strip", "name"),
                    lambda v, apply: logic_write.open_window(
                        v["strip"], v["name"], apply, v["project"])),
    "save_project": (True, ("project",),
                     lambda v, apply: logic_project.save(v["project"], apply)),
    "save_project_as": (True, ("project", "new_name"),
                        lambda v, apply: logic_project.save_as(
                            v["project"], v["new_name"], apply)),
    "close_project": (True, ("project",),
                      lambda v, apply: logic_project.close(v["project"], apply)),
    "open_project": (True, ("path",),
                     lambda v, apply: logic_project.open_project(v["path"], apply)),
    "add_track": (True, ("project",),
                  lambda v, apply: logic_tracks.add_track(v["project"], apply)),
    "rename_track": (True, ("project", "track", "name", "new_name"),
                     lambda v, apply: logic_tracks.rename_track(*_track(v), v["new_name"], apply)),
    "delete_track": (True, ("project", "track", "name"),
                     lambda v, apply: logic_tracks.delete_track(*_track(v), apply)),
    "automation_points": (False, ("project", "track", "name"),
                          lambda v, _: logic_automation.points(*_track(v))),
    "create_automation": (True, ("project", "track", "name"),
                          lambda v, apply: logic_automation.create_points(*_track(v), apply)),
    "set_automation_value": (True, ("project", "track", "name", "parameter", "position", "value"),
                             lambda v, apply: logic_automation.set_value(
                                 *_track(v), int(v["parameter"]), v["position"], int(v["value"]),
                                 apply)),
    "move_automation_point": (True, ("project", "track", "name", "parameter", "position", "to"),
                              lambda v, apply: logic_automation.move_point(
                                  *_track(v), int(v["parameter"]), v["position"], v["to"], apply)),
    "clear_automation": (True, ("project", "track", "name"),
                         lambda v, apply: logic_automation.clear_track(*_track(v), apply)),
}


def run(route, values):
    begun = time.perf_counter()
    spec = OPERATIONS.get(route.get("operation"))
    if route.get("adapter") != ADAPTER or not spec or set(route["params"]) != set(spec[1]):
        raise Blocked("not a live Logic route")
    writes, names, call = spec
    found = error = None
    try:
        wanted = {name: values[name] for name in names}
        if writes:
            # The preview finds the one target and refuses before anything changes.
            call(wanted, False)
            try:
                found = call(wanted, True)
            except logic_write.NothingWritten:
                raise
            except (logic_live.LogicError, OSError, StopIteration) as exc:
                raise Uncertain(str(exc)[:80]) from None
            if not found.get("reached"):
                error = "value_not_reached"
        else:
            found = call(wanted, False)
    except (logic_live.LogicError, KeyError, ValueError, TypeError, OSError) as exc:
        error = str(exc)[:80]
    return {"accepted": error is None, "value": found, "error": error,
            "metrics": {"ms": (time.perf_counter() - begun) * 1000}}
