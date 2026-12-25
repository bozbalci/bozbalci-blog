from django.core.management.base import BaseCommand, CommandError

from notcms.music.lastfm import RefreshFailed, RefreshSkipped, lastfm_api


class Command(BaseCommand):
    help = "Refresh the Last.fm widget cache once, even if a track is cached."

    def handle(self, *args, **options):
        try:
            lastfm_api.refresh()
        except RefreshSkipped as exc:
            return f"Last.fm refresh skipped ({exc})."
        except RefreshFailed as exc:
            raise CommandError(f"Last.fm refresh failed ({exc}).") from None
        except Exception as exc:
            # Raw errors can contain API keys, request URLs or connection details.
            raise CommandError(
                f"Last.fm refresh failed ({type(exc).__name__})."
            ) from None
        return "Last.fm cache refreshed."
