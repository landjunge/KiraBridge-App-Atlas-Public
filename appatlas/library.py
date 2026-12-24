"""Local offline store: <root>/<platform>/<card id>/<version>.kbcard plus one state file."""

import json
import os
from pathlib import Path

from . import package, schema, status


class Library:
    def __init__(self, root):
        self.root = Path(root)

    def _dir(self, platform, card_id):
        if platform not in schema.PLATFORMS:
            raise schema.CardError("platform: unsupported")
        schema.ident(card_id, "id")
        return self.root / platform / card_id

    def _state(self, folder):
        try:
            return json.loads((folder / "state.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"active": None, "history": [], "revoked": [], "trusted": []}

    def _save(self, folder, state):
        tmp = folder / "state.tmp"
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, folder / "state.json")

    def next_version(self, platform, card_id):
        folder = self._dir(platform, card_id)
        used = [int(p.stem) for p in folder.glob("*.kbcard") if p.stem.isdigit()]
        return max(used, default=0) + 1

    def add(self, data, trusted=False):
        item = package.load(data)
        card = item["card"]
        folder = self._dir(card["platform"], card["id"])
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{card['version']}.kbcard"
        state = self._state(folder)
        if target.exists() and target.read_bytes() != data:
            # A signed catalog card replaces an unsigned import that took the same number.
            unsigned = schema.digest(target.read_bytes()) not in state["trusted"]
            if not (trusted and unsigned):
                raise schema.CardError("this version already exists with different content")
        target.write_bytes(data)
        if trusted and item["sha256"] not in state["trusted"]:
            state["trusted"].append(item["sha256"])
        active = state["active"]
        # A catalog refresh must not undo a user's rollback; an explicit import may.
        rolled_back = trusted and card["version"] in state.get("rolled_back", [])
        if active != card["version"] and not rolled_back:
            if active is not None:
                state["history"].append(active)
            state["active"] = card["version"]
        self._save(folder, state)
        return card

    def rollback(self, platform, card_id):
        folder = self._dir(platform, card_id)
        state = self._state(folder)
        while state["history"]:
            version = state["history"].pop()
            if version not in state["revoked"]:
                state.setdefault("rolled_back", []).append(state["active"])
                state["active"] = version
                self._save(folder, state)
                return version
        raise schema.CardError("no earlier usable version")

    def revoke(self, platform, card_id, version):
        """Remembered even before installation, so a later import stays blocked."""
        folder = self._dir(platform, card_id)
        folder.mkdir(parents=True, exist_ok=True)
        state = self._state(folder)
        if version not in state["revoked"]:
            state["revoked"].append(version)
            self._save(folder, state)

    def cards(self, platform):
        """Active version per card; a damaged entry is reported, never silently skipped."""
        base = self.root / platform
        for folder in sorted(base.iterdir()) if base.is_dir() else []:
            try:
                state = self._state(folder)
                if state["active"] is None:
                    continue
                item = package.read(folder / f"{state['active']}.kbcard")
                item["revoked"] = state["active"] in state["revoked"]
                item["trusted"] = item["sha256"] in state["trusted"]
                yield item
            except (OSError, ValueError, KeyError, TypeError) as exc:
                yield {"error": f"{folder.name}: {exc}"}

    def select(self, host):
        """Usable cards for this app build, language and architecture, with ranked routes."""
        result = []
        for item in self.cards(host["platform"]):
            if "error" in item:
                result.append(item)
                continue
            card = item["card"]
            if status.compatibility(card, host) == "incompatible":
                continue
            trust = {"revoked": item["revoked"], "trusted": item["trusted"]}
            result.append({"id": card["id"], "version": card["version"], "actions": {
                a["id"]: status.rank(card, a, item["receipts"], host, **trust)
                for a in card["actions"]}})
        return result
