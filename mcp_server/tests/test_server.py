"""MCP 서버 테스트 — 네트워크 없이 가짜 API 응답으로 도구를 호출한다."""

import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from mcp import Client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

NOW = datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


SCHEDULES = [
    {
        "schedule_id": "past",
        "start_at": iso(NOW - timedelta(days=3)),
        "end_at": iso(NOW - timedelta(days=2)),
    },
    {
        "schedule_id": "ongoing",
        "start_at": iso(NOW - timedelta(days=1)),
        "end_at": iso(NOW + timedelta(days=1)),
    },
    {
        "schedule_id": "soon",
        "start_at": iso(NOW + timedelta(days=2)),
        "end_at": iso(NOW + timedelta(days=2, hours=2)),
    },
    {
        "schedule_id": "far",
        "start_at": iso(NOW + timedelta(days=40)),
        "end_at": iso(NOW + timedelta(days=40)),
    },
]
for s in SCHEDULES:
    s.update(
        title=s["schedule_id"],
        content="",
        member=["nmixx"],
        category="방송",
        link="",
        organizer="",
        location="",
    )

OFFICIALS = [
    {
        "official_id": f"00000000-0000-0000-0000-{i:012d}",
        "account": "we_nmixx",
        "posted_at": iso(NOW - timedelta(hours=i)),
        "link": f"https://x.com/WE_NMIXX/status/{i}",
        "title": f"글 {i}",
        "content": ("멜론 뮤직웨이브 " if i == 7 else "일상 ") + "가" * 400,
        "photo_links": [],
        "video_links": [],
        "created_at": iso(NOW),
    }
    for i in range(1, 121)
]


class FakeApi:
    def __init__(self):
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, q = request.url.path, request.url.params
        if path == "/api/schedules":
            return httpx.Response(200, json=SCHEDULES)
        if path == "/api/officials":
            page, size = int(q.get("page", 1)), int(q.get("page_size", 20))
            items = OFFICIALS[(page - 1) * size : page * size]
            return httpx.Response(
                200, json={"items": items, "total": len(OFFICIALS), "page": page, "page_size": size}
            )
        if path.startswith("/api/officials/"):
            oid = path.rsplit("/", 1)[1]
            match = [o for o in OFFICIALS if o["official_id"] == oid]
            return httpx.Response(200, json=match[0]) if match else httpx.Response(404)
        return httpx.Response(404)


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    monkeypatch.setattr(server, "_transport", httpx.MockTransport(fake))
    return fake


def call(name: str, args: dict | None = None):
    async def run():
        async with Client(server.mcp) as client:
            return await client.call_tool(name, args or {})

    result = asyncio.run(run())
    text = "".join(c.text for c in result.content if getattr(c, "text", None))
    return result, text


def test_every_tool_is_read_only():
    async def run():
        async with Client(server.mcp) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(run())
    assert {t.name for t in tools} >= {
        "upcoming_schedules",
        "search_official_posts",
        "crawler_status",
    }
    for t in tools:
        assert t.annotations.read_only_hint is True, t.name
        assert t.annotations.destructive_hint is False, t.name


def test_upcoming_schedules_keeps_ongoing_and_soon(api):
    result, text = call("upcoming_schedules", {"days": 7})
    assert not result.is_error, text
    ids = [s["schedule_id"] for s in json.loads(text)["items"]]
    assert ids == ["ongoing", "soon"]
    assert all(r.method == "GET" for r in api.requests)


def test_list_official_posts_caps_page_size_and_trims_content(api):
    _, text = call("list_official_posts", {"page_size": 500})
    data = json.loads(text)
    assert api.requests[-1].url.params["page_size"] == "50"
    assert len(data["items"]) == 50
    assert data["items"][0]["content"].endswith("…")


def test_search_official_posts_scans_pages_until_total(api):
    _, text = call("search_official_posts", {"query": "뮤직웨이브", "max_pages": 10})
    data = json.loads(text)
    assert [m["title"] for m in data["matches"]] == ["글 7"]
    assert data["scanned"] == 120 and len(api.requests) == 3  # 50+50+20에서 멈춤


def test_get_official_post_rejects_non_uuid_before_request(api):
    result, text = call("get_official_post", {"official_id": "../../api/access-logs"})
    assert result.is_error and "UUID" in text
    assert api.requests == []


def test_api_error_message_reaches_agent(api):
    result, text = call(
        "get_official_post", {"official_id": "11111111-1111-1111-1111-111111111111"}
    )
    assert result.is_error and "404" in text


def test_get_official_post_returns_full_content(api):
    _, text = call("get_official_post", {"official_id": OFFICIALS[0]["official_id"]})
    assert len(json.loads(text)["content"]) > server.CONTENT_PREVIEW


def test_get_rejects_non_api_paths():
    with pytest.raises(server.ToolError):
        asyncio.run(server._get("/admin"))


def test_crawler_status_reads_archive_read_only(tmp_path, monkeypatch):
    db = tmp_path / "archive.db"
    conn = sqlite3.connect(db)
    conn.execute("create table tweets (id text, username text, created_at text, fetched_at text)")
    conn.execute(
        "insert into tweets values "
        "('5', 'WE_NMIXX', '2026-12-20T01:00:00+00:00', '2026-12-20 01:05:00')"
    )
    conn.commit()
    conn.close()
    (tmp_path / "health.json").write_text(json.dumps({"status": "ok"}), "utf-8")
    monkeypatch.setattr(server, "CRAWLER_DATA", tmp_path)

    _, text = call("crawler_status")
    data = json.loads(text)
    assert data["accounts"][0]["latest_tweet_at"] == "2026-12-20T10:00+09:00"
    assert data["last_run"] == {"status": "ok"}
