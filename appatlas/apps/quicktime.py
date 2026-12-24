"""QuickTime Player: properties of silent WAV files made here, addressed by unique file name.

Nothing is played, recorded or exported. A document found playing stops the run.
"""

import wave

from .. import jxa
from ..providers import is_
from .image_events import NO_NEGATIVE, Documents, by_name

RATE = 8000


def translate(route, values):
    return by_name("document", route, values)


class QuickTime(Documents):
    app_id = "com.apple.QuickTimePlayerX"
    bundle = "/System/Applications/QuickTime Player.app"
    process = "QuickTime Player"
    extension = "wav"
    cls = "document"
    classes = ("document",)
    close_arguments = {"arguments": {"saving": "no"}}
    excluded = {
        **{name: "playback" for name in ("play", "start", "resume", "present")},
        **{name: "only meaningful during playback" for name in ("pause", "stop")},
        **{name: "recording" for name in ("new movie recording", "new audio recording",
                                          "new screen recording")},
        **{name: NO_NEGATIVE for name in ("open", "close")},
        **{name: "no scenario with a checkable file"
           for name in ("export", "trim", "step backward", "step forward")},
        "show remote hud": "changes the user's screen", "open URL": "would reach the network",
        "quit": "stops the app", "print": "would print",
    }

    def write(self, path, number):
        """Silence; the length differs from file to file."""
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(b"\0\0" * RATE * (1 + number % 5))

    def open(self, path):
        super().open(path)
        target = [{"class": "document", "name": path.name}]
        if jxa.call(self.bundle, "get", {"object": target, "property": "playing"})["value"]:
            raise RuntimeError("the document is playing")

    def expected(self, cls, prop, ref):
        path = self.folder / ref

        def duration(value):
            with wave.open(str(path)) as sound:
                seconds = sound.getnframes() / sound.getframerate()
            return type(value) in (int, float) and abs(value - seconds) < 0.05

        values = {"name": lambda: is_(path.name),
                  "duration": lambda: duration,
                  "data size": lambda: is_(path.stat().st_size)}
        if prop not in values:
            return None
        return values[prop](), "filesystem"


PROVIDERS = (QuickTime,)
TRANSLATORS = {QuickTime.app_id: translate}
