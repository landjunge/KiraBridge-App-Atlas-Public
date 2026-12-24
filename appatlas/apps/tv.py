"""TV: only playlists made here. Same playlist model and rules as Music."""

from .music import Playlists, translate


class TV(Playlists):
    app_id = "com.apple.TV"
    bundle = "/System/Applications/TV.app"


PROVIDERS = (TV,)
TRANSLATORS = {TV.app_id: translate}
