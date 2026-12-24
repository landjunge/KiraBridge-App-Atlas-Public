"""Text and file inspection tools. Their results come from standard output only.

Not registered: strings (an Xcode shim that starts the developer tool) and sqlite3 (its
commands run programs). Not offered as switches: sort -o, -T and --compress-program, tail -f
and -F, grep -f and -r, xmllint --c14n (reads the files that external entities name), --noent,
--loaddtd, --output and --shell. uniq writes to a second file operand, so a card must give
it one input only.

A package of its own: the code evidence of the older command line tools (execpath) covers
tools/*.py and flags.py, and adding tools there would have voided it.
"""

from ...flags import FLAGS, REQUIRED, STRICT

TOOLS = {
    "macos": {
        "cksum": "/usr/bin/cksum",
        "cmp": "/usr/bin/cmp",
        "comm": "/usr/bin/comm",
        "cut": "/usr/bin/cut",
        "du": "/usr/bin/du",
        "grep": "/usr/bin/grep",
        "head": "/usr/bin/head",
        "join": "/usr/bin/join",
        "paste": "/usr/bin/paste",
        "sort": "/usr/bin/sort",
        "tail": "/usr/bin/tail",
        "uniq": "/usr/bin/uniq",
        "wc": "/usr/bin/wc",
        "xmllint": "/usr/bin/xmllint",
    }
}

# Their reviewed switches, added to the shared tables.
FLAGS.update({
    "cksum": set(),
    "cmp": {"-n"},
    "comm": {"-1", "-2", "-3"},
    "cut": {"-b", "-c", "-d", "-f"},
    "du": {"-k", "-s"},
    "grep": {"-E", "-F", "-c", "-e", "-i", "-n", "-o", "-v", "-w"},
    "head": {"-c", "-n"},
    "join": {"-a", "-t", "-v"},
    "paste": {"-d", "-s"},
    "sort": {"-f", "-k", "-n", "-r", "-t", "-u"},
    "tail": {"-c", "-n", "-r"},
    "uniq": {"-c", "-d", "-i", "-u"},
    "wc": {"-L", "-c", "-l", "-w"},
    "xmllint": {"--format", "--noblanks", "--nonet", "--noout", "--xpath"},
})
REQUIRED.update({"grep": (None, "-e"), "xmllint": (None, "--nonet")})
STRICT.update({"cksum", "cmp", "comm", "cut", "du", "grep", "head", "join", "paste", "sort", "tail",
           "uniq", "wc", "xmllint"})
