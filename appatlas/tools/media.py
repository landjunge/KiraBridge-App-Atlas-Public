"""Image, audio and speech tools. The switches they accept are bounded by appatlas/flags.py."""

TOOLS = {"macos": {name: f"/usr/bin/{name}"
                   for name in ("afconvert", "afinfo", "iconutil", "say", "sips", "tiffutil")}}
