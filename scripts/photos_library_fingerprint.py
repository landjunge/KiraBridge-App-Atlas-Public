"""One digest over a Photos library's originals, to show that tests left it alone.

Uses only each file's relative path, size and modification time. Prints no names and reads no
picture. Photos' own databases are left out: macOS services rewrite them on their own.
"""

import hashlib
import subprocess
import sys
from pathlib import Path

def open_library():
    """The library Photos really has open. It need not be the one under ~/Pictures."""
    pids = subprocess.run(["/usr/bin/pgrep", "-x", "Photos"], capture_output=True, text=True)
    if pids.returncode:
        raise SystemExit("start Photos first, or name the library as argument")
    files = subprocess.run(["/usr/sbin/lsof", "-p", pids.stdout.split()[0], "-Fn"],
                           capture_output=True, text=True).stdout
    found = {line[1:line.index(".photoslibrary") + 14] for line in files.splitlines()
             if line.startswith("n/") and ".photoslibrary/" in line
             and "Syndication.photoslibrary" not in line}
    if len(found) != 1:
        raise SystemExit(f"cannot tell which library is open: {sorted(found)}")
    return Path(found.pop())


def fingerprint(library):
    root = Path(library) / "originals"
    rows = []
    for path in root.rglob("*"):
        if path.is_file():
            info = path.stat()
            rows.append(f"{path.relative_to(root)}\0{info.st_size}\0{info.st_mtime_ns}")
    if not rows:  # no access or wrong path must not look like "unchanged"
        raise SystemExit(f"no originals readable under {root}")
    return len(rows), hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest()


if __name__ == "__main__":
    print(*fingerprint(sys.argv[1] if len(sys.argv) > 1 else open_library()))
