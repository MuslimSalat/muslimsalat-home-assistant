"""Media source: the bundled adhan recordings, for any media player.

``media-source://muslimsalat/adhan`` is the standard adhan and
``media-source://muslimsalat/adhan_fajr`` is Fajr's own, with
"as-salatu khayrun min an-nawm". Both are served by Home Assistant itself,
so nothing is streamed from the internet at prayer time.
"""

from __future__ import annotations

from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

from .const import AUDIO_FILES, AUDIO_URL_PATH, DOMAIN

TITLES = {"adhan": "Adhan", "adhan_fajr": "Adhan (Fajr)"}


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    """Set up the media source."""
    return MuslimSalatMediaSource()


class MuslimSalatMediaSource(MediaSource):
    """The adhan recordings."""

    name = "MuslimSalat"

    def __init__(self) -> None:
        """Set up the source."""
        super().__init__(DOMAIN)

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """A local address the media player can fetch."""
        name = (item.identifier or "").removesuffix(".mp3").replace("-", "_")
        if name not in AUDIO_FILES:
            raise Unresolvable(f"Unknown recording: {item.identifier}")
        return PlayMedia(f"{AUDIO_URL_PATH}/{AUDIO_FILES[name]}", "audio/mpeg")

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """List the recordings."""
        if item.identifier:
            raise BrowseError("Nothing below a recording")
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=None,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.MUSIC,
            title="MuslimSalat",
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.MUSIC,
            children=[
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=name,
                    media_class=MediaClass.MUSIC,
                    media_content_type="audio/mpeg",
                    title=TITLES[name],
                    can_play=True,
                    can_expand=False,
                )
                for name in AUDIO_FILES
            ],
        )
