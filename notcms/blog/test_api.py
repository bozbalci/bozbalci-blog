import pytest

pytestmark = pytest.mark.django_db


def test_health(client):
    response = client.get("/api/v2/health")
    assert response.status_code == 200
    assert response.json() == {"motd": "bozbalci API is healthy"}


def test_blog_posts(client):
    response = client.get("/api/v2/blog/posts")
    assert response.status_code == 200
    assert response.json() == {"items": [], "count": 0}


def test_blog_schema(client):
    response = client.get("/api/v2/openapi.json")
    assert response.status_code == 200
    schemas = response.json()["components"]["schemas"]
    assert set(schemas["BlogPostSchema"]["properties"]) == {
        "url",
        "title",
        "date",
        "intro",
    }
