from celery import shared_task

from notcms.music.lastfm import lastfm_api


@shared_task
def update_last_played_track():
    lastfm_api.refresh()
