import time
from datetime import UTC, datetime
from unittest.mock import patch

import httpx
import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.template.loader import render_to_string
from wagtail.models import Locale

from notcms.music.lastfm import GET_LAST_PLAYED_CACHE_KEY, lastfm_api
from notcms.music.models import LastfmSettings
from notcms.music.templatetags.music_tags import get_last_played

TRACK = {
    "artist": {"#text": "Example Artist"},
    "name": "Example Track",
    "url": "https://www.last.fm/music/Example+Artist/_/Example+Track",
}


def recent_tracks(*tracks):
    return httpx.Response(200, json={"recenttracks": {"track": tracks}})


@pytest.fixture
def lastfm(settings):
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    }
    cache.clear()
    config = LastfmSettings(username="example", api_key="example-key")
    with (
        patch.object(LastfmSettings, "load", return_value=config),
        patch("notcms.music.lastfm.httpx.get") as request,
    ):
        yield request
    cache.clear()


def widget(track):
    return render_to_string("music/partials/lastfm_widget.html", {"last_played": track})


def test_cold_cache_and_missing_artwork(lastfm):
    lastfm.return_value = recent_tracks({**TRACK, "date": {"uts": "1700000000"}})
    track = get_last_played()
    assert track.scrobbled_at == datetime.fromtimestamp(1700000000, UTC)
    html = widget(track)
    assert "scrobbled" in html
    assert "Example Artist - Example Track" in html
    assert "<img" not in html
    assert get_last_played() == track
    lastfm.assert_called_once()


def test_malformed_entry_replaced(lastfm):
    cache.set(GET_LAST_PLAYED_CACHE_KEY, {"title": "invalid"})
    lastfm.return_value = recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})
    assert lastfm_api.get_last_played_cached().now_playing
    assert cache.get(GET_LAST_PLAYED_CACHE_KEY)["title"] == TRACK["name"]


def test_command_refresh_and_live_expiry(lastfm):
    lastfm.return_value = recent_tracks(
        {
            **TRACK,
            "@attr": {"nowplaying": "true"},
            "image": [{"size": "small", "#text": "https://example.org/cover.jpg"}],
        }
    )
    call_command("refresh_lastfm")
    html = widget(get_last_played())
    assert "listening now" in html
    assert 'src="https://example.org/cover.jpg"' in html
    lastfm.assert_called_once()

    lastfm.side_effect = httpx.ReadTimeout("timeout")
    with pytest.raises(CommandError, match="no usable track"):
        call_command("refresh_lastfm")
    assert get_last_played().now_playing
    with patch("time.time", return_value=time.time() + 181):
        assert get_last_played() is None
        assert get_last_played() is None
    assert lastfm.call_count == 3


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503),
        httpx.Response(200, text="unavailable"),
        httpx.Response(200, json={"error": 29}),
        recent_tracks(),
        recent_tracks({**TRACK, "date": {"uts": "invalid"}}),
    ],
)
def test_failed_refresh_preserves_scrobble(lastfm, response):
    lastfm.return_value = recent_tracks({**TRACK, "date": {"uts": "1700000000"}})
    call_command("refresh_lastfm")
    lastfm.return_value = response
    with pytest.raises(CommandError, match="no usable track"):
        call_command("refresh_lastfm")
    assert get_last_played().title == TRACK["name"]
    assert lastfm.call_count == 2


@pytest.mark.django_db
def test_api_returns_null_on_failure_and_respects_skip_cache(client, lastfm):
    path = "/api/v2/music/last-played"
    lastfm.return_value = recent_tracks()
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() is None
    lastfm.return_value = recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})
    assert client.get(path + "?skip_cache=true").json()["title"] == TRACK["name"]
    assert cache.get(GET_LAST_PLAYED_CACHE_KEY) is None


@pytest.mark.django_db
def test_footer_follows_wagtail_settings(lastfm, rf):
    request = rf.get("/")
    request.session = {}
    request.locale = Locale.get_active()
    config = LastfmSettings.load()
    assert "Last.fm" not in render_to_string("partials/footer.html", request=request)
    lastfm.assert_not_called()

    config.show_widget_in_footer = True
    config.save()
    lastfm.return_value = recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})
    html = render_to_string("partials/footer.html", request=request)
    assert 'href="https://www.last.fm/user/example"' in html
    assert "Example Artist - Example Track" in html

    config.username = "new"
    config.save()
    assert cache.get(GET_LAST_PLAYED_CACHE_KEY) is None
    get_last_played()
    assert lastfm.call_args.kwargs["params"]["user"] == "new"


@pytest.mark.django_db
def test_pro_required_shows_profile_then_recovers(lastfm, rf, caplog):
    request = rf.get("/")
    request.session = {}
    request.locale = Locale.get_active()
    config = LastfmSettings.load()
    config.show_widget_in_footer = True
    config.save()
    lastfm.return_value = httpx.Response(
        403, json={"error": 33, "message": "Pro Required"}
    )
    with pytest.raises(CommandError, match="no usable track"):
        call_command("refresh_lastfm")
    assert "backoff active" in call_command("refresh_lastfm")
    html = render_to_string("partials/footer.html", request=request)
    assert 'href="https://www.last.fm/user/example"' in html
    assert "Recent listening on Last.fm" in html
    assert "scrobbled" not in html
    assert "API error 33" in caplog.text
    assert config.api_key not in caplog.text
    assert lastfm_api.get_last_played() is None
    lastfm.assert_called_once()

    with patch("time.time", return_value=time.time() + 1801):
        lastfm.return_value = recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})
        call_command("refresh_lastfm")
        assert get_last_played().now_playing
    assert lastfm.call_count == 2


def test_command_polls_warm_cache_despite_cold_miss_throttle(lastfm, capsys):
    lastfm.return_value = recent_tracks({**TRACK, "date": {"uts": "1700000000"}})
    assert not get_last_played().now_playing
    lastfm.return_value = recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})
    assert call_command("refresh_lastfm") == "Last.fm cache refreshed."
    assert get_last_played().now_playing
    assert lastfm.call_count == 2
    assert TRACK["name"] not in capsys.readouterr().out


@pytest.mark.parametrize("scheduled_first", [True, False])
def test_cold_miss_and_scheduler_do_not_overlap(lastfm, scheduled_first):
    def simultaneous_request(*args, **kwargs):
        if scheduled_first:
            assert get_last_played() is None
        assert "already running" in call_command("refresh_lastfm")
        return recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})

    lastfm.side_effect = simultaneous_request
    if scheduled_first:
        call_command("refresh_lastfm")
    else:
        get_last_played()
    assert get_last_played().now_playing
    lastfm.assert_called_once()


def test_cache_outage_is_not_a_successful_skip(lastfm):
    with (
        patch.object(cache, "add", return_value=None),
        pytest.raises(CommandError, match="cache unavailable"),
    ):
        call_command("refresh_lastfm")
    lastfm.assert_not_called()


def test_command_detects_silent_cache_write_failure(lastfm):
    lastfm.return_value = recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})
    with (
        patch.object(cache, "set", return_value=None),
        pytest.raises(CommandError, match="cache write"),
    ):
        call_command("refresh_lastfm")


def test_unexpected_error_is_sanitized_and_releases_lock(lastfm, caplog):
    lastfm.side_effect = RuntimeError("example-key")
    with pytest.raises(CommandError, match="RuntimeError") as error:
        call_command("refresh_lastfm")
    assert "example-key" not in str(error.value) + caplog.text
    lastfm.side_effect = None
    lastfm.return_value = recent_tracks({**TRACK, "@attr": {"nowplaying": "true"}})
    assert call_command("refresh_lastfm") == "Last.fm cache refreshed."
