"""Expectations for the inspection tools, judged from the file system alone."""

import math
import os


def du_of(path, expect, root):
    """One `du -s` line: allocated space of "source" in "unit" bytes, rounded up."""
    source = root / expect["source"]
    total = sum(os.lstat(p).st_blocks for p in (source, *source.rglob("*"))) * 512
    return path.read_bytes() == f"{math.ceil(total / expect['unit'])}\t{source}\n".encode()


ORACLES = {"du_of": du_of}
