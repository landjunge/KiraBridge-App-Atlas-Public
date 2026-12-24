"""Apple file and data tools.

Not registered, because their options run other programs: zip (-TT) and tar
(--use-compress-program). Not registered either: xattr (removes com.apple.quarantine).
The programs below run no code from their arguments, but the core does not yet confine
literal path arguments of a card to the trial folder.
"""

TOOLS = {
    "macos": {
        "base64": "/usr/bin/base64",
        "bzip2": "/usr/bin/bzip2",
        "cp": "/bin/cp",
        "ditto": "/usr/bin/ditto",
        "file": "/usr/bin/file",
        "gzip": "/usr/bin/gzip",
        "iconv": "/usr/bin/iconv",
        "md5": "/sbin/md5",
        "mv": "/bin/mv",
        "plutil": "/usr/bin/plutil",
        "shasum": "/usr/bin/shasum",
        "split": "/usr/bin/split",
        "stat": "/usr/bin/stat",
        "unzip": "/usr/bin/unzip",
    }
}
