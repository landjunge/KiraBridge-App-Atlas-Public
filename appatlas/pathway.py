"""The optimal path, binding for every card.

1 find the app and start it, 2 find the function from the intent, 3 resolve the target object
(default, name, id; report ambiguity), 4 run the fastest proven route, 5 return a structured,
independently checked result with its duration, or the concrete blocker.

``audit`` says from a card and its receipts alone which step is missing. ``run`` walks the path.
Nothing here changes a card, so existing receipts stay valid.
"""

import time
from datetime import datetime
from pathlib import Path

from . import jxa, search, status

STEPS = {1: "App finden und starten", 2: "Funktion finden", 3: "Ziel auflösen",
         4: "geprüfte Route ausführen", 5: "Ergebnis bestätigen"}
PROVEN = ("tested_once", "reported", "native_verified", "approved")
# Containers that are not folders; the same table the shared translation uses.
CONTAINERS = {"event": "calendar", "reminder": "list", "list": "account"}


class Stop(Exception):
    """The path ends at this step. Nothing further is done."""

    def __init__(self, step, blocker, choices=()):
        super().__init__(blocker)
        self.step, self.blocker, self.choices = step, blocker, list(choices)


def norm(text):
    return " ".join(text.replace("\u00ad", "").casefold().split())


def only(step, found, missing, choices):
    """Exactly one, or say what is wrong."""
    if not found:
        raise Stop(step, missing)
    if len(found) > 1:
        raise Stop(step, "mehrdeutig", choices(found))
    return found[0]


def find_app(cards, query):
    """One card by bundle id or app name, German or English. Several cards of one app count."""
    wanted = norm(query)

    def names(card):
        name = card["app"]["name"]
        short = name.split(" (")[0]  # "Logic Pro (offenes Projekt)" is also "Logic Pro"
        return {norm(n) for n in (card["app"]["id"], name, short,
                                  search.GERMAN_APPS.get(short, short))}

    found = [item for item in cards if wanted in names(item["card"])]
    ids = sorted({item["card"]["app"]["id"] for item in found})
    only(1, ids, "keine Karte für diese App", lambda values: values)
    return found


def find_action(items, intent):
    """By action id, else the single action whose words cover the intent best."""
    rows = [(item, action) for item in items for action in item["card"]["actions"]]
    exact = [(i, a) for i, a in rows if a["id"] == intent]
    if exact:
        return exact[0]
    words = set(norm(intent).split())
    scored = []
    for item, action in rows:
        title, _, keywords = search.texts(item["card"], action, action["routes"][0])
        for language in ("de", "en"):
            said = set(norm(title[language]).split())
            known = said | set(norm(" ".join(keywords[language])).split())
            if words and words <= known:
                scored.append(((len(words & said), -len(said - words)), item, action))
    if not scored:
        raise Stop(2, "keine Funktion zu dieser Absicht")
    best = max(score for score, _, _ in scored)
    top = {a["id"]: (i, a) for score, i, a in scored if score == best}
    return only(2, list(top.values()), "", lambda found: sorted(a["id"] for _, a in found))


def may_omit(action, name, route):
    """Only where a wrong guess cannot change an existing object: where something new is put,
    or what a read looks at. A write or delete always needs its object named. ``route`` is the one that runs."""
    if route["kind"] != "apple_event" or action["params"][name]["type"] != "app_object":
        return False
    if name == "container" and route.get("command") == "make":
        return True
    return name == "object" and action.get("effect") == "read"


def kind_of(route, name):
    """Class of the object a parameter names."""
    cls = route.get("class")
    return CONTAINERS.get(cls, "folder") if name == "container" else cls


def resolve(app, route, name, given, call, known):
    """The value the route needs, from nothing (default), a name or an id.

    ``call(operation, params)`` is one read on the app, ``known`` its scripting dictionary.
    """
    by = search.target(app, route, name)["by"]
    if given is not None and str(given).startswith("kbref:"):
        return given
    if by == "posix_path":
        if given is None or not Path(given).is_absolute():
            raise Stop(3, f"{name}: absoluter Pfad nötig")
        return given
    if by in ("reference", "adapter_id"):
        if given is None:
            raise Stop(3, f"{name}: nur über eine Kennung der App erreichbar")
        return given
    cls = kind_of(route, name)
    if given is None:
        return default(cls, call, known, name)
    if by == "name":
        return given  # the adapter refuses a missing or doubled name before it acts
    for key in ("id", "name"):
        reply = call("get", {"object": [{"class": cls, key: given}], "property": "id"})
        if reply["ok"]:
            return reply["value"]
    raise Stop(3, f"{name}: kein Objekt {cls!r} mit diesem Namen oder dieser Kennung")


def default(cls, call, known, name):
    """The app's own default for this class, else the only object there is."""
    own = f"default {cls}"
    if own in jxa.properties(known, "application"):
        reply = call("get", {"object": [], "property": own})
        if reply["ok"]:
            return reply["value"]
    if own in jxa.properties(known, "account"):
        account = default("account", call, known, name)
        reply = call("get", {"object": [{"class": "account", "id": account}], "property": own})
        if reply["ok"]:
            return reply["value"]
    reply = call("list", {"object": [], "element": cls, "limit": 20})
    found = (reply["value"] or []) if reply["ok"] else []
    return only(3, found, f"{name}: kein Standard und kein Objekt {cls!r}", lambda values: values)


def proven(card, action, receipts, host):
    """{route id: row} for the routes proven on this host."""
    return {r["route"]: r for r in status.rank(card, action, receipts, host)
            if r["status"] in PROVEN}


def choose(card, action, receipts, host):
    """The fastest route proven on this host."""
    rows = list(proven(card, action, receipts, host).values())
    if not rows:
        raise Stop(4, "keine hier geprüfte Route")
    best = min(rows, key=lambda r: r.get("p95_ms", float("inf")))
    return next(r for r in action["routes"] if r["id"] == best["route"]), best["status"]


def companion(card, route):
    """(read action, its route) that shows the effect of a change made by ``route``, or None.

    The read addresses the same class of object the same way the change did."""
    command, cls = route.get("command"), route.get("class")
    reads = [(a, r) for a in card["actions"] if a.get("effect") == "read"
             for r in a["routes"] if r["kind"] == route["kind"] and r.get("class") == cls]

    def pick(*commands, prop=None):
        return next(((a, r) for wanted in commands for a, r in reads
                     if r.get("command") == wanted
                     and (prop is None or r.get("property") == prop)), None)

    if command == "set":
        return pick("get", prop=route.get("property"))
    if command == "make":
        return pick("exists", "get")
    return pick("exists") if command == "delete" else None


def writes_file(action):
    return next((n for n, p in action["params"].items() if p["type"] == "output_file"), None)


def stamp(path):
    """What is at a path right now, or None."""
    try:
        found = Path(path).stat()
    except OSError:
        return None
    return found.st_ino, found.st_size, found.st_mtime_ns


def stamps(action, values):
    """Taken before the change: the state of every file it is to write."""
    return {name: stamp(values[name]) for name, spec in action["params"].items()
            if spec["type"] == "output_file" and name in values}


def written(action, values, before):
    """Every output file is there, not empty, and not what was there before the change."""
    for name, spec in action["params"].items():
        if spec["type"] != "output_file":
            continue
        if before is None or name not in before:
            return False  # without the earlier state an old file looks like a result
        path, now = Path(values[name]), stamp(values[name])
        if now is None or now == before[name] or (not path.is_dir() and now[1] == 0):
            return False
    return True


def checkable(card, action):
    if action.get("effect") == "read":
        return True
    return bool(writes_file(action)
                or any(companion(card, route) for route in action["routes"]))


def resolvable(card, action):
    """Parameters that only an id from elsewhere can fill."""
    route = action["routes"][0]
    open_ = []
    for name, spec in action["params"].items():
        if spec["type"] != "app_object":
            continue
        found = search.target(card["app"]["id"], route, name)
        if found["by"] in ("name", "posix_path"):
            continue
        if found["by"] == "adapter_id":
            if any(a["id"] == found.get("from_action") for a in card["actions"]):
                continue
        elif found["by"] == "id" and any(
                a["routes"][0].get("command") == "get" and a["routes"][0].get("property") == "name"
                and a["routes"][0].get("class") == kind_of(route, name) for a in card["actions"]):
            continue  # names of this class are readable, so a name leads to the id
        open_.append(name)
    return open_


def audit(card, receipts):
    """{step: [action ids]} for every step the card alone cannot provide."""
    found = {}
    # Whether a receipt fits the code installed now is decided when the route runs (choose).
    proven = {r.get("action") for r in receipts
              if all(r.get("cases", {}).get(c) == "pass" for c in status.REQUIRED)}
    for action in card["actions"]:
        for step, missing in ((3, bool(resolvable(card, action))), (4, action["id"] not in proven),
                              (5, not checkable(card, action))):
            if missing:
                found.setdefault(step, []).append(action["id"])
    return found


def same(expected, got):
    if isinstance(expected, str) and isinstance(got, str):
        try:
            return datetime.fromisoformat(expected) == datetime.fromisoformat(got)
        except (ValueError, TypeError):
            return expected.rstrip("\n") == got.rstrip("\n")
    return expected == got


def verify(card, action, route, values, reply, execute, before=None):
    """(how it was checked, matches).

    ``route`` is the one that ran, ``before`` the result of :func:`stamps` taken ahead of it,
    ``execute(action, route, values)`` runs one companion read."""
    if writes_file(action):
        return "output_file", written(action, values, before)
    if action.get("effect") == "read":
        again = execute(action, route, values)
        return "reread", again["accepted"] and again.get("value") == reply.get("value")
    found = companion(card, route)
    if found is None:
        return "none", False
    reader, way = found
    subject = reply.get("value") if route["command"] == "make" else values.get("object")
    method = {"set": "readback", "delete": "absent"}.get(route["command"], "exists")
    if route["command"] == "make" and subject is None:
        return method, False  # the app named nothing that could be looked at
    params = {k: values[k] for k in reader["params"] if k in values}  # e.g. an event's calendar
    if "object" in reader["params"]:
        params["object"] = subject
    seen = execute(reader, way, params)
    if not seen["accepted"]:
        return method, False
    value = seen.get("value")
    if method == "readback":
        return method, same(values["value"], value)
    if method == "absent":
        return method, value is False
    # An existence question is answered by True alone, any other read by an actual value.
    return method, value is True if way.get("command") == "exists" else value is not None


def run(cards, host, app, intent, given, runner, call_for, dictionary_for):
    """Walks all five steps. Never repeats an effect. Returns a plain dictionary.

    ``runner(card, route, values)`` executes one route; ``call_for(app_id)`` and
    ``dictionary_for(app_id)`` give the reads used to resolve targets.
    """
    begun = time.perf_counter()
    done = {"ok": False, "app": None, "action": None, "route": None, "value": None,
            "verified": "none", "blocker": None, "step": None, "choices": []}
    acted = confirmed = False
    try:
        items = find_app(cards, app)
        done["app"] = items[0]["card"]["app"]["id"]
        item, action = find_action(items, intent)
        card = item["card"]
        done["action"] = action["id"]
        route, state = choose(card, action, item["receipts"], host)
        done["route"] = {"id": route["id"], "kind": route["kind"], "status": state}
        unknown = set(given) - set(action["params"])
        if unknown:
            raise Stop(3, f"unbekannte Angabe: {', '.join(sorted(unknown))}")
        values = dict(given)
        for name, spec in action["params"].items():
            if spec["type"] == "app_object":
                if name not in given and not may_omit(action, name, route):
                    raise Stop(3, f"{name}: Ziel muss genannt werden")
                values[name] = resolve(done["app"], route, name, given.get(name),
                                       call_for(done["app"]), dictionary_for(done["app"]))
            elif name not in values:
                raise Stop(3, f"{name}: Angabe fehlt")

        def execute(which, way, params):
            if way["id"] not in proven(card, which, item["receipts"], host):
                return {"accepted": False, "value": None}  # an unproven read confirms nothing
            return runner(card, way, params)

        before = stamps(action, values)
        acted = True
        reply = runner(card, route, values)
        if not reply["accepted"]:
            raise Stop(4, reply.get("error") or "von der App abgelehnt")
        confirmed = True
        done["value"] = reply.get("value")
        done["verified"], matches = verify(card, action, route, values, reply,
                                          execute, before)
        if not matches:
            raise Stop(5, "keine unabhängige Prüfung möglich" if done["verified"] == "none"
                       else "Ergebnis nicht bestätigt; nicht wiederholen")
        done["ok"] = True
    except Stop as stop:
        done.update(step=stop.step, blocker=stop.blocker, choices=stop.choices)
    except jxa.Uncertain:
        done.update(step=5 if confirmed else 4, blocker="Ausgang unbekannt; nicht wiederholen")
    except (jxa.Blocked, OSError, ValueError, KeyError) as exc:
        blocker = str(exc)[:200]
        if confirmed:
            blocker = f"ausgeführt, Prüfung gescheitert; nicht wiederholen: {blocker}"
        done.update(step=5 if confirmed else 4 if acted else 3, blocker=blocker)
    done["ms"] = round((time.perf_counter() - begun) * 1000)
    return done
