import logging
from datetime import UTC, datetime

import httpx
from django.core.cache import cache
from pydantic import ValidationError

from notcms.music.models import LastfmSettings
from notcms.music.schemas import LastfmTrack

logger = logging.getLogger(__name__)

# Older entries had no expiration and could show "listening now" indefinitely.
GET_LAST_PLAYED_CACHE_KEY = "music_lastfm_get_last_played_v2"
REFRESH_KEY = f"{GET_LAST_PLAYED_CACHE_KEY}_refresh"
BACKOFF_KEY = f"{GET_LAST_PLAYED_CACHE_KEY}_backoff"


class LastfmAPI:
    api_url = "https://ws.audioscrobbler.com/2.0/"

    def get_last_played_cached(self) -> LastfmTrack | None:
        data = cache.get(GET_LAST_PLAYED_CACHE_KEY)
        if data is not None:
            try:
                return LastfmTrack.model_validate(data)
            except ValidationError:
                cache.delete(GET_LAST_PLAYED_CACHE_KEY)

        # Recover even if beat has stopped. Limit requests during an outage.
        if cache.add(REFRESH_KEY, True, timeout=60):
            return self.refresh()
        return None

    def refresh(self) -> LastfmTrack | None:
        track = self.get_last_played()
        if track is not None:
            # Allow a couple of missed polls. A completed scrobble can be
            # displayed longer without incorrectly implying live playback.
            cache.set(
                GET_LAST_PLAYED_CACHE_KEY,
                track.model_dump(),
                timeout=180 if track.now_playing else 3600,
            )
        return track

    def get_last_played(self) -> LastfmTrack | None:
        if cache.get(BACKOFF_KEY):
            return None
        settings = LastfmSettings.load()
        if not settings.username or not settings.api_key:
            return None
        params = {
            "method": "user.getrecenttracks",
            "user": settings.username,
            "limit": 1,
            "api_key": settings.api_key,
            "format": "json",
        }

        try:
            response = httpx.get(
                self.api_url,
                params=params,
                headers={"User-Agent": "bozbalci.me/2.0 (+https://bozbalci.me/)"},
                timeout=2,
            )
        except httpx.RequestError as exc:
            # The request URL contains the API key.
            logger.warning("Last.fm request failed (%s)", type(exc).__name__)
            return None

        if response.status_code != 200:
            if response.status_code in (401, 403, 429):
                # Error 33 requires Pro on the API owner's account. Retrying on
                # every page view or beat tick won't fix an entitlement issue.
                cache.set(BACKOFF_KEY, True, timeout=1800)
            try:
                error = response.json().get("error")
            except (ValueError, AttributeError):
                error = None
            logger.warning(
                "Last.fm returned HTTP %s (API error %s)",
                response.status_code,
                error if isinstance(error, int) else "unknown",
            )
            return None

        try:
            tracks = response.json()["recenttracks"]["track"]
            if not tracks:
                return None
            track = tracks[0]
            now_playing = track.get("@attr", {}).get("nowplaying") in ("true", True)
            scrobbled_at = None
            if not now_playing:
                scrobbled_at = datetime.fromtimestamp(int(track["date"]["uts"]), UTC)

            image_url = next(
                (
                    item["#text"]
                    for item in track.get("image") or []
                    if item.get("size") == "small" and item.get("#text")
                ),
                None,
            )
            return LastfmTrack(
                artist=track["artist"]["#text"],
                title=track["name"],
                lastfm_url=track["url"],
                image_url=image_url,
                scrobbled_at=scrobbled_at,
                now_playing=now_playing,
            )
        except (
            AttributeError,
            KeyError,
            TypeError,
            ValueError,
            OSError,
            OverflowError,
        ):
            logger.warning("Invalid Last.fm recent tracks response")
            return None


lastfm_api = LastfmAPI()
