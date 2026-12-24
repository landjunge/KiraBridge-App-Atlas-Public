"""Expectations for the file and data tools, judged with the standard library only.

Expected contents are literals from the plan. `source` names the trial file whose path or
file system facts a tool has to report; its bytes are never taken as the expectation.
"""

import base64
import bz2
import gzip
import hashlib
import io
import json
import os
import plistlib
import unicodedata
import zipfile
from xml.parsers.expat import ExpatError


def raw(expect):
    """Expected bytes: "base64", or "text" in "encoding" (UTF-8 by default)."""
    if "base64" in expect:
        return base64.b64decode(expect["base64"], validate=True)
    return expect["text"].encode(expect.get("encoding", "utf-8"))


def bytes_(path, expect, root):
    return path.read_bytes() == raw(expect)


def gzip_of(path, expect, root):
    data = path.read_bytes()
    # RFC 1952 header: byte 3 holds the flags, bytes 4-7 the time stamp.
    if expect.get("anonymous") and (data[3] != 0 or data[4:8] != b"\0\0\0\0"):
        return False
    return gzip.decompress(data) == raw(expect)


def bzip2_of(path, expect, root):
    data = path.read_bytes()
    level = expect.get("level")
    return ((level is None or data[:4] == b"BZh%d" % level)
            and bz2.decompress(data) == raw(expect))


def zip_of(path, expect, root):
    """The files of the archive are exactly "members" ({name: text})."""
    with zipfile.ZipFile(path) as archive:
        # ditto stores UTF-8 names without the flag that says so.
        found = {(i.filename if i.flag_bits & 0x800
                  else i.filename.encode("cp437").decode("utf-8")): archive.read(i)
                 for i in archive.infolist() if not i.is_dir()}
    return nfc_names(found) == nfc_names(
        {n: t.encode("utf-8") for n, t in expect["members"].items()})


def nfc_names(members):
    """HFS+ hands names to archivers decomposed; both forms are the same name."""
    return {unicodedata.normalize("NFC", name): data for name, data in members.items()}


def cpio_members(data):
    """Regular files of a portable ASCII (odc) cpio archive, the format ditto writes."""
    found, stream = {}, io.BytesIO(data)
    while True:
        head = stream.read(76)
        if len(head) != 76 or head[:6] != b"070707":
            raise ValueError("not an odc cpio archive")
        mode, name_size, size = int(head[18:24], 8), int(head[59:65], 8), int(head[65:76], 8)
        name = stream.read(name_size)[:-1].decode("utf-8")
        content = stream.read(size)
        if name == "TRAILER!!!":
            return found
        if mode & 0o170000 == 0o100000:
            found[name.removeprefix("./")] = content


def cpio_of(path, expect, root):
    data = path.read_bytes()
    packing = expect.get("packing")
    if packing:
        data = {"gzip": gzip, "bzip2": bz2}[packing].decompress(data)
    return nfc_names(cpio_members(data)) == nfc_names(
        {n: t.encode("utf-8") for n, t in expect["members"].items()})


def base64_of(path, expect, root):
    data = path.read_bytes()
    width = expect.get("width")
    if width:
        lines = data.rstrip(b"\n").split(b"\n")
        if any(len(line) != width for line in lines[:-1]) or len(lines[-1]) > width:
            return False
    return base64.b64decode(data.replace(b"\n", b""), validate=True) == raw(expect)


def digest_line(path, expect, root):
    """One checksum line about "source", in the layout named by "style"."""
    digest = hashlib.new(expect["algorithm"], raw(expect)).hexdigest()
    name = str(root / expect["source"])
    label = expect["algorithm"].upper()
    line = {"gnu": f"{digest}  {name}", "binary": f"{digest} *{name}",
            "universal": f"{digest} U{name}", "quiet": digest, "reverse": f"{digest} {name}",
            "tag": f"{label} ({name}) = {digest}", "bsd": f"{label} ({name}) = {digest}"}
    return path.read_bytes() == f"{line[expect['style']]}\n".encode()


def plist_of(path, expect, root):
    """A property list in "format" (xml, binary or json) holding exactly "value"."""
    data = path.read_bytes()
    if expect["format"] == "json":
        found = json.loads(data)
    else:
        fmt = {"xml": plistlib.FMT_XML, "binary": plistlib.FMT_BINARY}[expect["format"]]
        found = plistlib.loads(data, fmt=fmt)
    # Canonical text keeps true apart from 1 and 1 apart from 1.0.
    return (json.dumps(found, sort_keys=True, default=repr)
            == json.dumps(expect["value"], sort_keys=True))


def lines_with_source(path, expect, root):
    """Exact output text in which {source} stands for the absolute path of "source"."""
    return path.read_text("utf-8") == expect["template"].replace(
        "{source}", str(root / expect["source"]))


def stat_of(path, expect, root):
    """One line of os.stat fields of "source", separated by spaces."""
    info = os.stat(root / expect["source"])
    values = [format(info.st_mode & 0o777, "o") if field == "st_perm"
              else str(int(getattr(info, field))) for field in expect["fields"]]
    return path.read_text("ascii") == " ".join(values) + "\n"


def stat_shell(path, expect, root):
    """`name=value` pairs that agree with os.stat of "source"."""
    info = os.stat(root / expect["source"])
    found = dict(pair.split("=", 1) for pair in path.read_text("ascii").split())
    return (all(int(found[k]) == int(getattr(info, k))
                for k in ("st_dev", "st_ino", "st_nlink", "st_uid", "st_gid", "st_size",
                          "st_mtime", "st_ctime", "st_birthtime"))
            and int(found["st_mode"], 8) == info.st_mode)


def same_mtime(path, expect, root):
    """Expected bytes and the modification time of "source", to the microsecond."""
    return (path.read_bytes() == raw(expect) and
            path.stat().st_mtime_ns // 1000 == (root / expect["source"]).stat().st_mtime_ns // 1000)


def same_file(path, expect, root):
    return path.read_bytes() == raw(expect) and os.path.samefile(path, root / expect["source"])


def guarded(check):
    """Unparsable output is a failed expectation, not an error of the trial engine."""
    def judge(path, expect, root):
        try:
            return check(path, expect, root)
        except (OSError, EOFError, ValueError, KeyError, IndexError, zipfile.BadZipFile,
                plistlib.InvalidFileException, ExpatError):
            return False
    return judge


ORACLES = {name: guarded(check) for name, check in {
    "bytes": bytes_, "gzip_of": gzip_of, "bzip2_of": bzip2_of, "zip_of": zip_of,
    "cpio_of": cpio_of, "base64_of": base64_of, "digest_line": digest_line,
    "plist_of": plist_of, "lines_with_source": lines_with_source, "stat_of": stat_of,
    "stat_shell": stat_shell, "same_mtime": same_mtime, "same_file": same_file,
}.items()}
