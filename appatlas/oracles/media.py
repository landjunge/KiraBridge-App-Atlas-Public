"""Image, icon, colour profile, audio and office document results, parsed with the stdlib."""

import hashlib
import io
import math
import plistlib
import re
import struct
import zipfile
import zlib
from xml.etree import ElementTree

# ---------------------------------------------------------------- images


def png(data):
    pos, idat, info = 8, b"", {"format": "png", "tags": {}, "chunks": []}
    while pos < len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8:pos + 8 + size]
        pos += 12 + size
        info["chunks"].append(kind.decode("latin-1"))
        if kind == b"IHDR":
            info["width"], info["height"], depth, color, _, _, interlace = struct.unpack(
                ">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = [tuple(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif kind == b"IDAT":
            idat += body
        elif kind == b"pHYs" and body[8] == 1:
            info["dpi"] = [round(v * 0.0254) for v in struct.unpack_from(">II", body)]
        elif kind == b"iCCP":
            info["profile"] = zlib.decompress(body[body.index(0) + 2:])
    if depth not in (8, 16) or interlace:
        return info
    samples = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    step = samples * depth // 8
    stride = info["width"] * step
    raw, previous, rows = zlib.decompress(idat), bytearray(stride), []
    for y in range(info["height"]):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:][:stride])
        for i in range(stride):
            a = line[i - step] if i >= step else 0
            b, c = previous[i], previous[i - step] if i >= step else 0
            p = a + b - c
            paeth = min((a, b, c), key=lambda v: abs(p - v))
            line[i] = (line[i] + (0, a, b, (a + b) // 2, paeth)[kind]) & 255
        previous = line
        values = [tuple(line[x:x + step:depth // 8]) for x in range(0, stride, step)]
        rows.append([palette[v[0]] if color == 3 else v[:3] if samples >= 3 else v[:1] * 3
                     for v in values])
    info["rows"] = rows
    return info


def lzw(data):
    out, table, bits, buffer, have, last = bytearray(), [], 9, 0, 0, None
    for byte in data:
        buffer = (buffer << 8 | byte) & 0xFFFFFF
        have += 8
        while have >= bits:
            have -= bits
            code = buffer >> have & (1 << bits) - 1
            if code == 256:
                table = [bytes([i]) for i in range(256)] + [b"", b""]
                bits, last = 9, None
                continue
            if code == 257:
                return bytes(out)
            entry = table[code] if code < len(table) else last + last[:1]
            out += entry
            if last is not None:
                table.append(last + entry[:1])
            last = entry
            if len(table) >= (1 << bits) - 1 and bits < 12:
                bits += 1
    return bytes(out)


def packbits(data):
    out, i = bytearray(), 0
    while i < len(data):
        n = data[i]
        if n < 128:
            out += data[i + 1:i + n + 2]
            i += n + 2
        else:
            if n > 128:
                out += data[i + 1:i + 2] * (257 - n)
            i += 2
    return bytes(out)


def tiff(data):
    order = {b"II": "<", b"MM": ">"}[data[:2]]
    offset = struct.unpack_from(order + "I", data, 4)[0]
    pages = []
    while offset and len(pages) < 20:
        tags = {}
        count = struct.unpack_from(order + "H", data, offset)[0]
        for i in range(count):
            tag, kind, n, value = struct.unpack_from(order + "HHI4s", data, offset + 2 + 12 * i)
            size = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1}.get(kind)
            if not size:
                continue
            raw = (value[:size * n] if size * n <= 4
                   else data[struct.unpack(order + "I", value)[0]:][:size * n])
            if kind == 2:
                tags[tag] = raw.rstrip(b"\0").decode("utf-8", "replace")
            elif kind in (3, 4):
                tags[tag] = list(struct.unpack(order + ("H" if kind == 3 else "I") * n, raw))
            elif kind == 5:
                pairs = struct.unpack(order + "II" * n, raw)
                tags[tag] = [a / b if b else 0 for a, b in zip(pairs[::2], pairs[1::2])]
            else:
                tags[tag] = raw
        offset = struct.unpack_from(order + "I", data, offset + 2 + 12 * count)[0]
        page = {"format": "tiff", "tags": tags, "width": tags[256][0], "height": tags[257][0],
                "compression": tags.get(259, [1])[0]}
        if 282 in tags:
            unit = tags.get(296, [2])[0]
            page["dpi"] = [round(tags[t][0] * (2.54 if unit == 3 else 1)) for t in (282, 283)]
        if 34675 in tags:
            page["profile"] = bytes(tags[34675])
        decode = {1: bytes, 5: lzw, 32773: packbits}.get(page["compression"])
        samples = tags.get(277, [1])[0]
        if decode and tags.get(258, [1])[0] == 8 and tags.get(284, [1])[0] == 1:
            pixels = bytearray()
            stride = page["width"] * samples
            for start, size in zip(tags[273], tags[279]):
                strip = bytearray(decode(data[start:start + size]))
                if tags.get(317, [1])[0] == 2:
                    for i in range(len(strip)):
                        if i % stride >= samples:
                            strip[i] = (strip[i] + strip[i - samples]) & 255
                pixels += strip
            page["rows"] = [[tuple(pixels[i:i + 3]) if samples >= 3 else (pixels[i],) * 3
                             for i in range(y * stride, (y + 1) * stride, samples)]
                            for y in range(page["height"])]
        pages.append(page)
    return {**pages[0], "pages": pages}


def jpeg(data):
    info, pos, icc = {"format": "jpeg", "tags": {}}, 2, {}
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker, size = data[pos + 1], struct.unpack_from(">H", data, pos + 2)[0]
        body = data[pos + 4:pos + 2 + size]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            info["height"], info["width"] = struct.unpack_from(">HH", body, 1)
        elif marker == 0xE2 and body.startswith(b"ICC_PROFILE\0"):
            icc[body[12]] = body[14:]
        elif marker == 0xDA:
            break
        pos += 2 + size
    if icc:
        info["profile"] = b"".join(icc[k] for k in sorted(icc))
    return info


def bmp(data):
    offset, _, width, height, _, depth = struct.unpack_from("<IIiiHH", data, 10)
    info = {"format": "bmp", "width": width, "height": abs(height), "tags": {}}
    if depth in (24, 32):
        step, stride = depth // 8, (width * depth // 8 + 3) // 4 * 4
        rows = [[tuple(data[offset + y * stride + x * step:][:3][::-1]) for x in range(width)]
                for y in range(abs(height))]
        info["rows"] = rows[::-1] if height > 0 else rows
    return info


def image(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return png(data)
    if data[:4] in (b"II*\0", b"MM\0*"):
        return tiff(data)
    if data.startswith(b"\xff\xd8\xff"):
        return jpeg(data)
    if data.startswith(b"BM"):
        return bmp(data)
    size = None
    if data[:6] in (b"GIF87a", b"GIF89a"):
        kind, size = "gif", struct.unpack_from("<HH", data, 6)
    elif data.startswith(b"8BPS"):
        kind, size = "psd", struct.unpack_from(">II", data, 14)[::-1]
    elif data[4:8] == b"jP  ":
        kind, size = "jp2", struct.unpack_from(">II", data, data.index(b"ihdr") + 4)[::-1]
    elif data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1"):
        kind, size = "heic", struct.unpack_from(">II", data, data.index(b"ispe") + 8)
    elif data.startswith(b"%PDF-"):
        box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", data)
        kind, size = "pdf", tuple(round(float(v)) for v in box.groups())
    if not size:
        raise ValueError("unknown image")
    return {"format": kind, "width": size[0], "height": size[1], "tags": {}}


def matches(info, expect):
    for key in ("format", "width", "height", "compression", "dpi"):
        if key in expect and info.get(key) != expect[key]:
            return False
    tol = expect.get("tol", 0)

    def near(point, color):
        x, y = map(int, point.split(","))
        return all(abs(a - b) <= tol for a, b in zip(info["rows"][y][x], color))

    if not all(near(p, c) for p, c in expect.get("pixels", {}).items()):
        return False
    if any(near(p, c) for p, c in expect.get("pixels_not", {}).items()):
        return False
    tags = info["tags"]
    if any(tags.get(int(t)) != v for t, v in expect.get("tags", {}).items()):
        return False
    if any(int(t) in tags for t in expect.get("no_tags", [])):
        return False
    if "profile_sha256" in expect and hashlib.sha256(
            info.get("profile", b"")).hexdigest() != expect["profile_sha256"]:
        return False
    if "profile_text" in expect and expect["profile_text"] not in icc_text(info["profile"]):
        return False
    chunks = set(info.get("chunks", []))
    if not set(expect.get("chunks", [])) <= chunks or set(expect.get("no_chunks", [])) & chunks:
        return False
    return not (expect.get("no_profile") and "profile" in info)


def image_check(path, expect, root):
    data = path.read_bytes()
    info = image(data)
    if "max_size" in expect and len(data) > expect["max_size"]:
        return False
    if "pages" in expect:
        pages = info.get("pages", [])
        if len(pages) != len(expect["pages"]):
            return False
        return all(matches(p, e) for p, e in zip(pages, expect["pages"]))
    return matches(info, expect)


# ---------------------------------------------------------------- icons and colour profiles


def icns_check(path, expect, root):
    data = path.read_bytes()
    if data[:4] != b"icns" or struct.unpack_from(">I", data, 4)[0] != len(data):
        return False
    found, pos = {}, 8
    while pos < len(data):
        kind, size = struct.unpack_from(">4sI", data, pos)
        body = data[pos + 8:pos + size]
        pos += size
        if body.startswith(b"\x89PNG"):
            found[kind.decode("latin-1")] = png(body)["width"]
        elif kind not in (b"TOC ", b"info", b"icnV"):
            found[kind.decode("latin-1")] = 0  # legacy or ARGB coding: presence only
    return found == expect["types"]


def icc_tags(data):
    if data[36:40] != b"acsp" or struct.unpack_from(">I", data, 0)[0] != len(data):
        raise ValueError("not an ICC profile")
    entries = (struct.unpack_from(">4sII", data, 132 + 12 * i)
               for i in range(struct.unpack_from(">I", data, 128)[0]))
    return {sig.decode("latin-1"): data[off:off + size] for sig, off, size in entries}


def icc_string(raw):
    if raw[:4] == b"desc":
        return raw[12:12 + struct.unpack_from(">I", raw, 8)[0]].rstrip(b"\0").decode("latin-1")
    if raw[:4] == b"mluc":
        size, offset = struct.unpack_from(">II", raw, 20)
        return raw[offset:offset + size].decode("utf-16-be")
    return raw[8:].rstrip(b"\0").decode("latin-1")


def icc_text(data):
    return icc_string(icc_tags(data)["desc"])


def icc_check(path, expect, root):
    tags = icc_tags(path.read_bytes())
    return (all(expect_text in icc_string(tags[sig])
                for sig, expect_text in expect.get("text", {}).items())
            and all(tags.get(sig, b"").hex() == value
                    for sig, value in expect.get("equals", {}).items())
            and set(expect.get("present", [])) <= set(tags)
            and not set(expect.get("absent", [])) & set(tags))


# ---------------------------------------------------------------- audio


def chunks(data, start, header, order, pad=2):
    pos = start
    while pos + header <= len(data):
        kind = data[pos:pos + 4]
        size = struct.unpack_from(order, data, pos + 4)[0]
        if size < 0:
            size = len(data) - pos - header
        yield kind, data[pos + header:pos + header + size], pos + header
        pos += header + size + size % pad


def g711(byte, law):
    if law == "ulaw":
        byte = ~byte & 255
        value = (((byte & 15) << 3) + 132 << (byte >> 4 & 7)) - 132
        return -value if byte & 128 else value
    byte ^= 0x55
    exponent, value = byte >> 4 & 7, ((byte & 15) << 4) + 8
    if exponent:
        value = value + 256 << exponent - 1
    return value if byte & 128 else -value


def decode(raw, codec, bits, channels, little, unsigned=False):
    """Samples per channel, scaled to -1..1."""
    order = "<" if little else ">"
    if codec in ("ulaw", "alaw"):
        values = [g711(b, codec) / 32768 for b in raw]
    elif codec == "float":
        count = len(raw) // (bits // 8)
        values = struct.unpack(order + ("f" if bits == 32 else "d") * count,
                               raw[:count * bits // 8])
    else:
        width = bits // 8
        values = [(int.from_bytes(raw[i:i + width], "little" if little else "big",
                                  signed=not unsigned) - (128 if unsigned else 0))
                  / (1 << bits - 1) for i in range(0, len(raw) - width + 1, width)]
    return [values[c::channels] for c in range(channels)]


def wav(data):
    info = {"container": "wav"}
    for kind, body, offset in chunks(data, 12, 8, "<I"):
        info.setdefault("chunks", {})[kind.decode("latin-1")] = body
        if kind == b"fmt ":
            tag, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", body)
            if tag == 0xFFFE:
                tag = struct.unpack_from("<H", body, 24)[0]
            codec = {1: "int", 3: "float", 6: "alaw", 7: "ulaw", 17: "ima4"}[tag]
            info.update(codec=codec, rate=rate, channels=channels, bits=bits)
        elif kind == b"data":
            info.update(data=body, offset=offset)
    if info["codec"] != "ima4":
        info["pcm"] = decode(info["data"], info["codec"], info["bits"], info["channels"], True,
                             info["codec"] == "int" and info["bits"] == 8)
    return info


def aiff(data):
    info = {"container": data[8:12].decode().lower()}
    for kind, body, offset in chunks(data, 12, 8, ">I"):
        info.setdefault("chunks", {})[kind.decode("latin-1")] = body
        if kind == b"COMM":
            channels, frames, bits, exponent, mantissa = struct.unpack_from(">hIhHQ", body)
            name = body[18:22].decode("latin-1") if info["container"] == "aifc" else "NONE"
            codec = {"NONE": "int", "twos": "int", "sowt": "int", "in24": "int", "in32": "int",
                     "fl32": "float", "FL32": "float", "fl64": "float",
                     "raw ": "int"}.get(name, name.strip().lower())
            rate = round(mantissa * 2.0 ** (exponent - 16383 - 63))
            info.update(codec=codec, rate=rate, channels=channels, bits=bits, frames=frames,
                        little=name == "sowt", raw=name == "raw ")
        elif kind == b"SSND":
            start = 8 + struct.unpack_from(">I", body)[0]
            info.update(data=body[start:], offset=offset + start)
    if info["codec"] in ("int", "float", "ulaw", "alaw"):
        info["pcm"] = decode(info["data"], info["codec"], info["bits"], info["channels"],
                             info["little"], info["raw"])
    return info


def caf(data):
    info = {"container": "caf"}
    for kind, body, offset in chunks(data, 8, 12, ">q", 1):
        info.setdefault("chunks", {})[kind.decode("latin-1")] = body
        if kind == b"desc":
            rate, name, flags, _, per_packet, channels, bits = struct.unpack(">d4sIIIII", body)
            name = name.decode("latin-1")
            codec = ("float" if flags & 1 else "int") if name == "lpcm" else name.strip()
            info.update(codec=codec, rate=round(rate), channels=channels, bits=bits,
                        per_packet=per_packet, little=bool(flags & 2))
        elif kind == b"data":
            info.update(data=body[4:], offset=offset + 4)
        elif kind == b"pakt":
            info["frames"] = struct.unpack_from(">q", body, 8)[0]
    if info["codec"] in ("int", "float", "ulaw", "alaw"):
        info["pcm"] = decode(info["data"], info["codec"], info["bits"] or 8, info["channels"],
                             info["little"])
    return info


def boxes(data, path=()):
    pos = 0
    while pos + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        head = 8
        if size == 1:
            size, head = struct.unpack_from(">Q", data, pos + 8)[0], 16
        size = size or len(data) - pos
        if size < head:
            return
        body = data[pos + head:pos + size]
        name = (*path, kind.decode("latin-1"))
        yield name, body, pos + head
        if kind in (b"moov", b"trak", b"mdia", b"minf", b"stbl", b"udta", b"ilst"):
            yield from boxes(body, name)
        pos += size


def mp4(data):
    info = {"container": "m4a" if data[8:11] == b"M4A" else "mp4", "chunks": {}}
    for name, body, offset in boxes(data):
        info["chunks"][name[-1]] = body
        if name[-1] == "mdhd":
            scale, length = struct.unpack_from(">II", body, 12) if body[0] == 0 else \
                struct.unpack_from(">IQ", body, 20)
            info["seconds"] = length / scale
        elif name[-1] == "stsd":
            entry = body[8:]
            codec = entry[4:8].decode("latin-1").strip()
            channels, bits = struct.unpack_from(">HH", entry, 24)
            info.update(codec={"mp4a": "aac"}.get(codec, codec), channels=channels, bits=bits,
                        rate=struct.unpack_from(">I", entry, 32)[0] >> 16)
            # The sample entry is a template (often "2 channels"); the codec setup is binding.
            if codec == "alac":
                setup = entry[entry.index(b"alac", 8) + 4:]
                info.update(bits=setup[9], channels=setup[13],
                            rate=struct.unpack_from(">I", setup, 24)[0])
            elif codec == "mp4a":
                asc = re.search(rb"\x05(?:\x80\x80\x80)?[\x02-\x7f](..)", entry, re.S)[1]
                info["channels"] = asc[1] >> 3 & 15
        elif name[-1] == "mdat":
            info["offset"] = offset
    return info


def flac(data):
    packed = int.from_bytes(data[18:26], "big")
    rate = packed >> 44
    return {"container": "flac", "codec": "flac", "rate": rate,
            "channels": (packed >> 41 & 7) + 1, "bits": (packed >> 36 & 31) + 1,
            "seconds": (packed & (1 << 36) - 1) / rate}


def adts(data):
    rates = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000)
    pos, frames = 0, 0
    while pos + 7 <= len(data) and data[pos] == 0xFF and data[pos + 1] & 0xF6 == 0xF0:
        rate = rates[data[pos + 2] >> 2 & 15]
        channels = (data[pos + 2] & 1) << 2 | data[pos + 3] >> 6
        length = (data[pos + 3] & 3) << 11 | data[pos + 4] << 3 | data[pos + 5] >> 5
        if length < 7:
            raise ValueError("bad ADTS frame")
        pos, frames = pos + length, frames + 1
    if pos != len(data) or not frames:
        raise ValueError("trailing bytes in ADTS stream")
    return {"container": "adts", "codec": "aac", "rate": rate, "channels": channels,
            "seconds": frames * 1024 / rate}


def next_audio(data):
    offset, _, encoding, rate, channels = struct.unpack_from(">IIIII", data, 4)
    codec, bits = {1: ("ulaw", 8), 2: ("int", 8), 3: ("int", 16), 4: ("int", 24),
                   5: ("int", 32), 6: ("float", 32), 27: ("alaw", 8)}[encoding]
    return {"container": "next", "codec": codec, "rate": rate, "channels": channels,
            "bits": bits, "pcm": decode(data[offset:], codec, bits, channels, False)}


def ogg(data):
    head = data.index(b"OpusHead")
    channels, skip = data[head + 9], struct.unpack_from("<H", data, head + 10)[0]
    granule = struct.unpack_from("<q", data, data.rindex(b"OggS") + 6)[0]
    return {"container": "ogg", "codec": "opus", "channels": channels,
            "rate": struct.unpack_from("<I", data, head + 12)[0],
            "seconds": (granule - skip) / 48000}


def audio(data):
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return wav(data)
    if data[:4] == b"FORM":
        return aiff(data)
    if data[:4] == b"caff":
        return caf(data)
    if data[4:8] == b"ftyp":
        return mp4(data)
    reader = {b"fLaC": flac, b".snd": next_audio, b"OggS": ogg}.get(data[:4])
    return reader(data) if reader else adts(data)


def tone(samples, rate):
    signs = [v > 0 for v in samples if v != 0]
    return sum(a != b for a, b in zip(signs, signs[1:])) * rate / (2 * len(samples))


def audio_check(path, expect, root):
    data = path.read_bytes()
    info = audio(data)
    pcm = info.get("pcm")
    if pcm:
        info.setdefault("frames", len(pcm[0]))
        info["frames"] = len(pcm[0])
    if "seconds" not in info:
        if info.get("frames") is not None:
            info["seconds"] = info["frames"] / info["rate"]
        elif "chunks" in info and info.get("per_packet"):
            return False
    for key in ("container", "codec", "rate", "channels", "bits", "frames"):
        if key in expect and info.get(key) != expect[key]:
            return False
    if "seconds" in expect and not expect["seconds"][0] <= info["seconds"] <= expect["seconds"][1]:
        return False
    for channel, frequency in expect.get("tones", {}).items():
        if abs(tone(pcm[int(channel)], info["rate"]) - frequency) > frequency * 0.06 + 3:
            return False
    # Single samples of the first channel, as 16-bit values.
    if any(abs(pcm[0][int(i)] * 32768 - v) > 1 for i, v in expect.get("samples", {}).items()):
        return False
    if "peak" in expect:
        low, high = expect["peak"]
        if not all(low <= max(map(abs, c)) <= high for c in pcm):
            return False
    found = info.get("chunks", {})
    if not set(expect.get("chunks", [])) <= set(found):
        return False
    if set(expect.get("no_chunks", [])) & set(found):
        return False
    for name, text in expect.get("chunk_contains", {}).items():
        if text.encode() not in found.get(name, b""):
            return False
    if "contains" in expect and expect["contains"].encode() not in data:
        return False
    if "hash_of_data" in expect and found.get("hash", b"").hex() != expect["hash_of_data"]:
        return False
    if "max_size" in expect and len(data) > expect["max_size"]:
        return False
    # Compressed size alone: MP4 files carry large padding boxes.
    if "payload" in expect and not (expect["payload"][0] <= len(found["mdat"])
                                    <= expect["payload"][1]):
        return False
    if "offset_below" in expect and info["offset"] >= expect["offset_below"]:
        return False
    return math.isfinite(info.get("seconds", 0))


# ---------------------------------------------------------------- office documents


def xml_text(raw):
    return "".join(ElementTree.fromstring(raw).itertext())


def document_check(path, expect, root):
    data, kind, meta = path.read_bytes(), expect["kind"], ""
    if kind in ("docx", "odt"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            body, about = (("word/document.xml", "docProps/core.xml") if kind == "docx"
                           else ("content.xml", "meta.xml"))
            text = xml_text(archive.read(body))
            meta = xml_text(archive.read(about)) if about in archive.namelist() else ""
    elif kind == "doc":
        if not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
            return False
        text = data.decode("cp1252", "replace") + data.decode("utf-16-le", "replace")
    elif kind == "webarchive":
        main = plistlib.loads(data)["WebMainResource"]
        text = main["WebResourceData"].decode("utf-8")
    elif kind == "wordml":
        tree = ElementTree.fromstring(data)
        if not tree.tag.endswith("}wordDocument"):
            return False
        text = "".join(tree.itertext())
    else:
        raise ValueError(f"unknown document kind {kind}")
    position = 0
    for part in expect.get("texts", []):
        position = text.find(part, position)
        if position < 0:
            return False
        position += len(part)
    return all(part in meta for part in expect.get("meta", []))


def without_check(path, expect, root):
    """The wanted content is there and the unwanted one is gone."""
    text = path.read_bytes().decode("utf-8", "replace")
    head = "{\\rtf1" if expect["is"] == "rtf_without" else "<html"
    return (head in text and all(t in text for t in expect["texts"])
            and not any(t in text for t in expect["without"]))


def guarded(check):
    """A result that cannot be parsed is a failed expectation, not a crash of the trial."""
    def run(path, expect, root):
        try:
            return check(path, expect, root)
        except (ValueError, KeyError, IndexError, TypeError, ZeroDivisionError, struct.error,
                zlib.error, zipfile.BadZipFile, ElementTree.ParseError, plistlib.InvalidFileException):
            return False
    return run


ORACLES = {name: guarded(check) for name, check in (
    ("image", image_check), ("icns", icns_check), ("icc", icc_check), ("audio", audio_check),
    ("document", document_check), ("rtf_without", without_check), ("html_without", without_check))}
