"""사진으로 찾기 API — Lambda·Atlas·Redis 없이 가짜 객체로 확인한다."""

import asyncio
import io
import json

import pytest
from fastapi.testclient import TestClient

import app.core.rate_limit as rate_limit_module
import app.service.photo as service
from app.core.config import settings
from app.main import app
from app.model.photo import PHOTO_EMBED_MODEL, PHOTO_VECTOR_DIM

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"0" * 100


class FakeRedis:
    def __init__(self):
        self.data: dict = {}

    async def incr(self, key):
        self.data[key] = self.data.get(key, 0) + 1
        return self.data[key]

    async def expire(self, key, seconds):
        return True


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(rate_limit_module, "redis_client", FakeRedis())
    return TestClient(app)


@pytest.fixture
def fake_search(monkeypatch):
    calls = {}

    async def embed(data):
        calls["bytes"] = data
        return [0.0] * PHOTO_VECTOR_DIM

    async def search(vector, limit):
        calls["limit"] = limit
        return [
            {
                "official_id": "a",
                "photo_url": "https://cdn/x.jpg",
                "account": "we_nmixx",
                "posted_at": "2026-12-01T00:00:00Z",
                "title": "t",
                "link": "https://x.com/WE_NMIXX/status/1",
                "similarity": 0.91,
            }
        ]

    monkeypatch.setattr(service, "embed_photo", embed)
    monkeypatch.setattr(service, "search_similar", search)
    return calls


@pytest.mark.parametrize(
    "body,ctype", [(JPEG, "image/jpeg"), (PNG, "image/png"), (WEBP, "image/webp")]
)
def test_search_returns_results(client, fake_search, body, ctype):
    r = client.post("/api/photos/searches?limit=5", content=body, headers={"Content-Type": ctype})
    assert r.status_code == 200
    assert r.json()["items"][0]["similarity"] == 0.91
    assert fake_search["bytes"] == body and fake_search["limit"] == 5


def test_rejects_other_content_type(client, fake_search):
    r = client.post(
        "/api/photos/searches", content=b"GIF89a....", headers={"Content-Type": "image/gif"}
    )
    assert r.status_code == 415


def test_rejects_body_that_is_not_the_declared_image(client, fake_search):
    r = client.post(
        "/api/photos/searches", content=b"<html>", headers={"Content-Type": "image/jpeg"}
    )
    assert r.status_code == 415


def test_rejects_too_large(client, fake_search):
    body = JPEG + b"0" * 1_000_001
    r = client.post("/api/photos/searches", content=body, headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 413


def test_limit_is_bounded(client, fake_search):
    r = client.post(
        "/api/photos/searches?limit=500", content=JPEG, headers={"Content-Type": "image/jpeg"}
    )
    assert r.status_code == 422


def test_rate_limited(client, fake_search):
    for _ in range(30):
        client.post("/api/photos/searches", content=JPEG, headers={"Content-Type": "image/jpeg"})
    r = client.post("/api/photos/searches", content=JPEG, headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 429


@pytest.mark.parametrize(
    "error,status",
    [
        (service.InvalidPhotoError("invalid_image"), 422),
        (service.PhotoSearchUnavailableError(), 503),
    ],
)
def test_maps_service_errors(client, monkeypatch, error, status):
    async def embed(data):
        raise error

    monkeypatch.setattr(service, "embed_photo", embed)
    r = client.post("/api/photos/searches", content=JPEG, headers={"Content-Type": "image/jpeg"})
    assert r.status_code == status


# --- service: Lambda 응답 해석 ---


class FakeLambda:
    def __init__(self, body: dict, function_error: str | None = None):
        self.body = body
        self.function_error = function_error
        self.payload = None

    def invoke(self, FunctionName, Payload):
        self.payload = json.loads(Payload)
        resp = {"Payload": io.BytesIO(json.dumps(self.body).encode())}
        if self.function_error:
            resp["FunctionError"] = self.function_error
        return resp


@pytest.fixture
def lambda_set(monkeypatch):
    monkeypatch.setattr(settings, "photo_embed_function", "mixxtopia-photo-embed")

    def use(fake):
        monkeypatch.setattr(service, "_lambda_client", fake)
        return fake

    return use


def test_embed_returns_vector(lambda_set):
    fake = lambda_set(
        FakeLambda({"model": PHOTO_EMBED_MODEL, "dim": 512, "embedding": [0.1] * PHOTO_VECTOR_DIM})
    )
    assert len(asyncio.run(service.embed_photo(b"img"))) == PHOTO_VECTOR_DIM
    assert fake.payload == {"image_b64": "aW1n"}


@pytest.mark.parametrize(
    "body,function_error,expected",
    [
        ({"error": "invalid_image"}, None, service.InvalidPhotoError),
        ({"errorType": "Runtime.ExitError"}, "Unhandled", service.PhotoSearchUnavailableError),
        (
            {"model": "other-model", "embedding": [0.1] * PHOTO_VECTOR_DIM},
            None,
            service.PhotoSearchUnavailableError,
        ),
        (
            {"model": PHOTO_EMBED_MODEL, "embedding": [0.1] * 3},
            None,
            service.PhotoSearchUnavailableError,
        ),
    ],
)
def test_embed_errors(lambda_set, body, function_error, expected):
    lambda_set(FakeLambda(body, function_error))
    with pytest.raises(expected):
        asyncio.run(service.embed_photo(b"img"))


def test_embed_unavailable_without_function(monkeypatch):
    monkeypatch.setattr(settings, "photo_embed_function", "")
    with pytest.raises(service.PhotoSearchUnavailableError):
        asyncio.run(service.embed_photo(b"img"))


# --- service: 벡터 검색 결과 정리 ---


class AsyncCursor:
    def __init__(self, docs):
        self.docs = docs

    def __aiter__(self):
        self._it = iter(self.docs)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration from None


class FakeCol:
    def __init__(self, docs):
        self.docs = docs
        self.query = None

    def aggregate(self, pipeline):
        self.query = pipeline
        return AsyncCursor(self.docs)

    def find(self, query, projection=None):
        self.query = query
        ids = set(query["_id"]["$in"])
        return AsyncCursor(
            [d for d in self.docs if d["_id"] in ids and d.get("deleted_at") is None]
        )


def test_search_drops_deleted_and_stale_photos(monkeypatch):
    hits = [
        {"official_id": "live", "photo_url": "https://cdn/1.jpg", "score": 0.95},
        {"official_id": "deleted", "photo_url": "https://cdn/2.jpg", "score": 0.9},
        {"official_id": "live", "photo_url": "https://cdn/old.jpg", "score": 0.85},
        {"official_id": "live", "photo_url": "https://cdn/3.jpg", "score": 0.8},
    ]
    post = {
        "posted_at": "2026-12-01T00:00:00Z",
        "account": "we_nmixx",
        "title": "t",
        "link": "l",
    }
    posts = [
        {"_id": "live", **post, "photo_links": ["https://cdn/1.jpg", "https://cdn/3.jpg"]},
        {"_id": "deleted", **post, "photo_links": ["https://cdn/2.jpg"], "deleted_at": "x"},
    ]
    vectors, officials = FakeCol(hits), FakeCol(posts)
    monkeypatch.setattr(service, "photo_vectors_col", vectors)
    monkeypatch.setattr(service, "officials_col", officials)

    results = asyncio.run(service.search_similar([0.0] * PHOTO_VECTOR_DIM, limit=5))

    assert [r["photo_url"] for r in results] == ["https://cdn/1.jpg", "https://cdn/3.jpg"]
    assert results[0]["similarity"] == 0.9  # (1 + cos) / 2 = 0.95 → cos 0.9
    stage = vectors.query[0]["$vectorSearch"]
    assert stage["limit"] == 10 and stage["numCandidates"] == 100


def test_search_limit_cuts_results(monkeypatch):
    hits = [{"official_id": "p", "photo_url": f"u{i}", "score": 0.9} for i in range(4)]
    posts = [{"_id": "p", "posted_at": "x", "account": "we_nmixx", "title": "t", "link": "l",
              "photo_links": [f"u{i}" for i in range(4)]}]  # fmt: skip
    monkeypatch.setattr(service, "photo_vectors_col", FakeCol(hits))
    monkeypatch.setattr(service, "officials_col", FakeCol(posts))
    assert len(asyncio.run(service.search_similar([0.0] * PHOTO_VECTOR_DIM, limit=2))) == 2
