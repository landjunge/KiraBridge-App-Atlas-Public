"""The Terminal check's setup and cleanup against a simulated machine: no window, no process."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from appatlas import jxa
from appatlas.apps.terminal import Terminal


class Refs:
    encode_ref = staticmethod(lambda chain: "kbref:" + json.dumps(chain))
    decode_ref = staticmethod(lambda ref: json.loads(ref[6:]))


class World:
    def __init__(self):
        self.processes, self.windows, self.killed, self.closed = {}, {}, [], []
        self.fail_launch, self.close_works, self.opened = 0, True, 0
        # Someone else's sleep and window; must survive everything.
        self.processes[999] = ("ttys001", "before", "/bin/sleep 240")
        self.windows[1] = {"title": "mine-not-yours", "tty": "/dev/ttys001", "tabs": 1,
                           "pid": 999}

    def launch(self, script):
        self.opened += 1
        if self.opened == self.fail_launch:
            raise RuntimeError("simulated: the window did not open")
        text = script.read_text()
        pid, ident = 100 + self.opened, 10 + self.opened
        tty = f"/dev/ttys{ident:03d}"
        Path(re.search(r"echo \$\$ > (\S+)", text)[1].strip("'")).write_text(str(pid))
        Path(re.search(r"tty > (\S+)", text)[1].strip("'")).write_text(tty)
        command = re.search(r"exec (.*)", text)[1]
        self.processes[pid] = (tty[5:], f"start-{pid}", command)
        self.windows[ident] = {"title": script.name, "tty": tty, "tabs": 1, "pid": pid}

    def call(self, bundle, operation, params, timeout=None):
        def ok(value):
            return {"ok": True, "value": value, "error": None}

        if operation == "list":
            if params["element"] == "window":
                return ok([{"id": i} for i in self.windows])
            return ok([{}] * self.windows[params["object"][0]["id"]]["tabs"])
        if operation == "command.close":
            ident = params["direct"]["$object"][0]["id"]
            self.closed.append(ident)
            if self.close_works:
                del self.windows[ident]
            return ok(None)
        window = self.windows[params["object"][0]["id"]]
        return ok({"custom title": window["title"], "tty": window["tty"], "visible": True,
                   "busy": window["pid"] in self.processes}[params["property"]])


class Simulated(Terminal):
    def __init__(self, base, world):
        super().__init__(base)
        self.world = world

    def launch(self, script):
        self.world.launch(script)

    def process_of(self, pid):
        return self.world.processes.get(pid)

    def kill(self, pid):
        self.world.killed.append(pid)
        del self.world.processes[pid]

    def pause(self):
        pass


class TerminalCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.world = World()
        for name, value in (("call", self.world.call),
                            ("library", lambda: (None, None, Refs))):
            patch = mock.patch.object(jxa, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.provider = Simulated(Path(self.tmp.name) / "base", self.world)

    def untouched(self):
        self.assertIn(999, self.world.processes)
        self.assertIn(1, self.world.windows)
        self.assertNotIn(999, self.world.killed)
        self.assertNotIn(1, self.world.closed)

    def test_both_windows_are_taken_down(self):
        self.provider.setup()
        self.provider.cleanup()
        self.assertEqual(([101, 102], [11, 12]), (self.world.killed, self.world.closed))
        self.assertFalse(self.provider.base.exists())
        self.untouched()

    def test_a_failing_second_window_still_takes_down_the_first(self):
        self.world.fail_launch = 2
        with self.assertRaisesRegex(RuntimeError, "did not open"):
            self.provider.setup()
        self.assertEqual(([101], [11]), (self.world.killed, self.world.closed))
        self.assertFalse(self.provider.base.exists())
        self.untouched()

    def test_a_reused_process_id_is_not_ended(self):
        for other in (("ttys011", "later", "/bin/sleep 240"),
                      ("ttys011", "later", None)):  # same command, another start time
            self.provider.setup()
            mine = self.provider.test
            command = other[2] or mine["command"]
            self.world.processes[mine["pid"]] = (other[0], other[1], command)
            self.assertIsNone(self.provider.own_process(mine))
            with self.assertRaisesRegex(RuntimeError, "still busy"):
                self.provider.cleanup()
            self.assertNotIn(mine["pid"], self.world.killed)
            self.untouched()
            self.world.__init__()

    def test_a_reused_tty_does_not_select_a_foreign_window(self):
        self.provider.setup()
        self.world.windows[1]["tty"] = self.provider.test["tty"]
        self.assertEqual([self.provider.test["id"]],
                         self.provider.listed(self.provider.test["title"]))
        self.provider.cleanup()
        self.untouched()

    def test_closing_is_read_back(self):
        self.provider.setup()
        self.world.close_works = False
        with self.assertRaisesRegex(RuntimeError, "still listed after closing"):
            self.provider.cleanup()
        self.untouched()

    def test_a_window_with_another_tab_stays_open(self):
        self.provider.setup()
        self.world.windows[11]["tabs"] = 2
        with self.assertRaisesRegex(RuntimeError, "other tabs"):
            self.provider.cleanup()
        self.assertEqual([12], self.world.closed)
        self.untouched()
