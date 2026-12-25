"""Exercise the publishing, image and worker paths during dependency upgrades."""

from datetime import date
from io import BytesIO
from unittest.mock import patch

import pytest
from celery.contrib.testing.app import TestApp, setup_default_app
from celery.contrib.testing.worker import start_worker
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from wagtail.images import get_image_model
from wagtail.models import Page, Site

from notcms.blog.models import BlogIndexPage, BlogPostPage, HomePage
from notcms.music.tasks import update_last_played_track


@pytest.fixture(autouse=True)
def isolated_storage(settings, tmp_path):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": str(tmp_path),
        }
    }
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.STATIC_ROOT = tmp_path / "static"
    settings.STATIC_ROOT.mkdir()
    settings.STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }


@pytest.mark.django_db
def test_publish_blog_revision(client):
    root = Page.get_first_root_node()
    home = root.add_child(instance=HomePage(title="Home", slug="site"))
    site = Site.objects.get(is_default_site=True)
    site.root_page = home
    site.save()
    blog = home.add_child(instance=BlogIndexPage(title="Writing", slug="blog"))
    post = blog.add_child(
        instance=BlogPostPage(
            title="Example post",
            slug="example",
            date=date(2026, 2, 1),
            intro="Test introduction",
            body=[("paragraph", "<p>Original paragraph</p>")],
            live=False,
        )
    )
    revision = post.save_revision()
    url = "/blog/2026/02/example/"
    assert client.get(url).status_code == 404
    assert url not in client.get("/").content.decode()

    revision.publish()
    response = client.get(url)
    assert response.status_code == 200
    assert "<p>Original paragraph</p>" in response.content.decode()
    assert f'href="{url}"' in client.get("/").content.decode()

    post.refresh_from_db()
    post.body = [("paragraph", "<p>Unpublished change</p>")]
    post.save_revision()
    html = client.get(url).content.decode()
    assert "Original paragraph" in html
    assert "Unpublished change" not in html


@pytest.mark.django_db
def test_upload_and_resize_image(admin_client):
    source = BytesIO()
    Image.new("RGB", (100, 60), "teal").save(source, "PNG")
    upload = SimpleUploadedFile("sample.png", source.getvalue(), "image/png")
    response = admin_client.post(
        reverse("wagtailimages:add"), {"title": "Sample", "file": upload}
    )
    assert response.status_code == 302
    image = get_image_model().objects.get(title="Sample")
    rendition = image.get_rendition("fill-30x30")
    with Image.open(rendition.file) as thumbnail:
        thumbnail.load()
        assert thumbnail.size == (30, 30)
    with image.file.open() as original:
        assert original.read() == source.getvalue()


def test_lastfm_worker_job(monkeypatch):
    # Exercise real serialization and dispatch without Redis or the external API.
    for name in (
        "TEST_BROKER",
        "CELERY_BROKER_URL",
        "CELERY_BROKER_READ_URL",
        "CELERY_BROKER_WRITE_URL",
        "CELERY_RESULT_BACKEND",
    ):
        monkeypatch.delenv(name, raising=False)
    app = TestApp(broker="memory://", backend="cache+memory://")
    with (
        setup_default_app(app),
        patch(
            "notcms.music.tasks.lastfm_api.get_last_played", return_value=None
        ) as fetch,
        start_worker(app, perform_ping_check=False),
    ):
        task = app.tasks[update_last_played_track.name]
        task.delay().get(timeout=10)
        fetch.assert_called_once_with()
