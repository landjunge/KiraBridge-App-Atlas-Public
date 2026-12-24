"""Read what a Logic Pro project says about itself, from its files. Logic is not involved.

A `.logicx` project is a folder; `Alternatives/<n>/MetaData.plist` describes its last saved
state; `ProjectData` beside it holds the track list in an undocumented chunk format, read here
as far as it was established (docs/LOGIC-ERKUNDUNG.md). Nothing is written, and a value that
is absent or of another type is an error, never a guess. A project with several alternatives is refused: which one is meant is not known here.
"""

import os
import plistlib
import struct
import time
from pathlib import Path

from .jxa import Blocked
from .schema import digest

ADAPTER = "macos.logic"
LIMIT = 5_000_000  # bytes; the factory projects stay far below
NOT_USED = "UnusedAudioFiles"
DATA_LIMIT = 100_000_000
MAGIC = bytes.fromhex("2347c0ab")
HEAD = 36  # per chunk: reversed tag, 24 bytes of ids, payload length (u64) at offset 28


def fingerprint():
    return digest(Path(__file__).read_bytes().replace(b"\r\n", b"\n"))


def metadata(project):
    project = Path(project)
    if project.suffix != ".logicx" or not project.is_dir():
        raise Blocked("not a Logic project folder")
    found = sorted((project / "Alternatives").glob("*/MetaData.plist"))
    if len(found) != 1:
        raise Blocked("the project has no or several alternatives")
    if not found[0].is_file() or found[0].stat().st_size > LIMIT:
        raise Blocked("project metadata is not a plain file of plausible size")
    try:
        data = plistlib.loads(found[0].read_bytes())
    except Exception as exc:
        raise Blocked("project metadata is unreadable") from exc
    if not isinstance(data, dict):
        raise Blocked("project metadata is unreadable")
    return data


def value(data, key, kind):
    found = data.get(key)
    if type(found) not in (kind if isinstance(kind, tuple) else (kind,)):
        raise Blocked(f"project metadata has no usable {key}")
    return found


def number(data, key):
    found = value(data, key, int)
    if found <= 0:
        raise Blocked(f"project metadata has no usable {key}")
    return found


def tempo(data, project):
    found = value(data, "BeatsPerMinute", (int, float))
    if not 0 < found < 1000:
        raise Blocked("project metadata has no usable BeatsPerMinute")
    return float(found)


def key(data, project):
    return {"key": value(data, "SongKey", str), "mode": value(data, "SongGenderKey", str)}


def time_signature(data, project):
    return {"numerator": number(data, "SongSignatureNumerator"),
            "denominator": number(data, "SongSignatureDenominator")}


def track_count(data, project):
    return number(data, "NumberOfTracks")


def sample_rate(data, project):
    return number(data, "SampleRate")


def chunks(raw):
    """(tag, header, payload) of every chunk; the file must be covered exactly."""
    if raw[:4] != MAGIC:
        raise Blocked("not the known project data format")
    offset = 24
    while offset < len(raw):
        if offset + HEAD > len(raw):
            raise Blocked("project data ends inside a chunk")
        size = struct.unpack_from("<Q", raw, offset + 28)[0]
        if size > len(raw) - offset - HEAD:
            raise Blocked("project data ends inside a chunk")
        yield (raw[offset:offset + 4][::-1], raw[offset:offset + HEAD],
               raw[offset + HEAD:offset + HEAD + size])
        offset += HEAD + size


def number_at(blob, offset):
    return struct.unpack_from("<I", blob, offset)[0]


def name_at(blob, offset):
    size = struct.unpack_from("<H", blob, offset)[0]
    found = blob[offset + 2:offset + 2 + size]
    if len(found) != size:
        raise Blocked("project data holds a cut off name")
    return found.decode("utf-8")


def track_list(data, project):
    """Number and name of every track, in the order of the arrange area.

    Established on Logic's factory projects: one sequence besides the automation folder has
    exactly NumberOfTracks entries plus a last one for the output; each entry names its channel
    strip object. Anything else is refused."""
    count = number(data, "NumberOfTracks")
    path = next((Path(project) / "Alternatives").glob("*/MetaData.plist")).with_name("ProjectData")
    if not path.is_file() or path.stat().st_size > DATA_LIMIT:
        raise Blocked("project data is not a plain file of plausible size")
    strips, sequences, entries = {}, {}, {}
    try:
        for tag, head, body in chunks(path.read_bytes()):
            if tag == b"Envi":
                strips[number_at(head, 10)] = name_at(body, 158)
            elif tag == b"MSeq":
                sequences[number_at(head, 6), number_at(head, 10)] = name_at(body, 16)
            elif tag == b"Trak" and body:
                key_ = number_at(head, 6), number_at(head, 10)
                entries.setdefault(key_, []).append((number_at(head, 18), number_at(body, 8)))
        found = [sorted(rows) for k, rows in entries.items()
                 if len(rows) == count + 1 and "Automation" not in sequences.get(k, "")]
        if len(found) != 1:
            raise Blocked("the track list is not unambiguous")
        return [{"number": place, "name": strips[strip]}
                for place, (_, strip) in enumerate(found[0][:-1], 1)]
    except (struct.error, KeyError, UnicodeDecodeError) as exc:
        raise Blocked("project data is not as expected") from exc


def missing_files(data, project):
    """Listed files that are not there. Only absolute paths are judged: what a relative one
    is relative to is not established, so it is reported as unresolved."""
    missing, unresolved, checked = [], [], 0
    for name in sorted(k for k in data if k.endswith("Files") and k != NOT_USED):
        for path in value(data, name, list):
            if not isinstance(path, str) or not path or "\0" in path:
                raise Blocked(f"project metadata has no usable {name}")
            if not os.path.isabs(path):
                unresolved.append(path)
                continue
            checked += 1
            if not os.path.exists(path):
                missing.append(path)
    return {"missing": missing, "unresolved": unresolved, "checked": checked}


OPERATIONS = {f.__name__: f for f in (tempo, key, time_signature, track_count, sample_rate,
                                      missing_files, track_list)}


def run(route, values):
    """The runner for adapter routes of this module; same answer shape as runners.run."""
    begun = time.perf_counter()
    operation = OPERATIONS.get(route.get("operation"))
    if route.get("adapter") != ADAPTER or not operation or set(route["params"]) != {"project"}:
        raise Blocked("not a Logic project route")
    try:
        project = values["project"]
        found, error = operation(metadata(project), project), None
    except (Blocked, KeyError, OSError) as exc:
        found, error = None, str(exc)[:300]
    return {"accepted": error is None, "value": found, "error": error,
            "metrics": {"ms": (time.perf_counter() - begun) * 1000}}
