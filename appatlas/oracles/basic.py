"""Text and byte comparisons."""

import hashlib


def text(path):
    return path.read_bytes().decode("utf-8", "replace")


ORACLES = {
    "contains": lambda path, expect, root: expect["text"] in text(path),
    "equals": lambda path, expect, root: text(path) == expect["text"],
    "sha256": lambda path, expect, root:
        hashlib.sha256(path.read_bytes()).hexdigest() == expect["sha256"],
    "magic": lambda path, expect, root:
        path.read_bytes().startswith(bytes.fromhex(expect["hex"])),
}
