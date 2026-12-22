"""mixxtopia 읽기 전용 MCP 서버.

AI 에이전트(Claude Code 등)가 mixxtopia의 공개 데이터(일정, 공식 X 글, 투표, 곡, 총공 현황)와
로컬 크롤러 상태를 조회할 수 있게 한다.

설계 원칙 — 에이전트에게 쓰기 권한이나 DB 자격증명을 주지 않는다:
- 데이터는 mixxtopia.site의 공개 조회 API(GET)로만 읽는다. 비로그인 사용자가 볼 수 있는 것만
  보이고, 이 서버에는 DB 주소·토큰이 없다. 요청은 _get() 한 곳에서만 나가며 GET만 쓴다.
- 사용자가 쓴 글(자유게시판·댓글)과 관리자 전용 API는 도구로 만들지 않는다.
- 크롤러 상태는 이 PC의 x_crawler/data/archive.db를 읽기 전용(mode=ro)으로 연다.
- 모든 도구에 read_only_hint를 달고, 한 번에 가져오는 양을 제한한다.

실행: mcp_server/.venv/bin/python mcp_server/server.py (stdio). 등록 방법은 README.md 참고.
"""

import json
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

API_BASE = os.environ.get("MIXXTOPIA_API_BASE", "https://mixxtopia.site").rstrip("/")
REPO_ROOT = Path(__file__).resolve().parent.parent
CRAWLER_DATA = Path(os.environ.get("MIXXTOPIA_CRAWLER_DATA", REPO_ROOT / "x_crawler" / "data"))
KST = timezone(timedelta(hours=9))
PAGE_SIZE_MAX = 50
SEARCH_PAGES_MAX = 10
CONTENT_PREVIEW = 300

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)
LOCAL_READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

Account = Literal["nmixx_official", "we_nmixx"]

# 테스트에서 가짜 응답을 넣을 수 있게 transport를 바꿀 수 있게 둔다.
_transport: httpx.AsyncBaseTransport | None = None

mcp = MCPServer(
    "mixxtopia",
    instructions=(
        "NMIXX 팬 사이트 mixxtopia의 공개 데이터를 읽기 전용으로 조회한다. "
        "시각은 KST(+09:00)로 돌려준다. 쓰기·수정·삭제 도구는 없다."
    ),
)


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    """공개 API GET 요청의 유일한 출구. /api/ 아래 경로만 허용한다."""
    if not path.startswith("/api/"):
        raise ToolError("공개 API(/api/...) 경로만 조회할 수 있습니다.")
    query = {k: v for k, v in (params or {}).items() if v is not None}
    try:
        async with httpx.AsyncClient(
            base_url=API_BASE,
            timeout=10,
            follow_redirects=False,
            headers={"User-Agent": "mixxtopia-mcp/0.1"},
            transport=_transport,
        ) as client:
            resp = await client.get(path, params=query)
    except httpx.HTTPError as exc:
        raise ToolError(f"mixxtopia API에 연결하지 못했습니다: {type(exc).__name__}") from exc
    if resp.status_code == 404:
        raise ToolError(f"찾을 수 없습니다(404): {path}")
    if resp.status_code >= 400:
        raise ToolError(f"mixxtopia API 오류 {resp.status_code}: {path}")
    return resp.json()


def _kst(value: str | None) -> str | None:
    if not value:
        return value
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(KST).isoformat(timespec="minutes")


def _parse(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _schedule(item: dict) -> dict:
    return {
        "schedule_id": item["schedule_id"],
        "title": item["title"],
        "category": item["category"],
        "member": item["member"],
        "start_at": _kst(item["start_at"]),
        "end_at": _kst(item["end_at"]),
        "location": item.get("location", ""),
        "organizer": item.get("organizer", ""),
        "link": item.get("link", ""),
        "url": f"{API_BASE}/schedule",
    }


def _official(item: dict, full: bool = False) -> dict:
    content = item["content"]
    if not full and len(content) > CONTENT_PREVIEW:
        content = content[:CONTENT_PREVIEW] + "…"
    return {
        "official_id": item["official_id"],
        "account": item["account"],
        "posted_at": _kst(item["posted_at"]),
        "title": item["title"],
        "content": content,
        "photo_count": len(item.get("photo_links", [])),
        "video_count": len(item.get("video_links", [])),
        "tweet_link": item["link"],
        "url": f"{API_BASE}/official/{item['official_id']}",
    }


def _listing(items: list[dict]) -> dict:
    return {"count": len(items), "items": items}


def _month_iter(start: datetime, end: datetime):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


@mcp.tool(annotations=READ_ONLY)
async def list_schedules(
    year: int | None = None,
    month: int | None = None,
    member: str | None = None,
    category: str | None = None,
) -> dict:
    """한 달치 스케줄(일정)을 조회한다. year/month를 비우면 이번 달(KST).
    member는 멤버 이름 또는 nmixx(단체), category는 일정 종류 이름으로 거른다."""
    now = datetime.now(KST)
    year = year or now.year
    month = month or now.month
    items = await _get(
        "/api/schedules", {"year": year, "month": month, "member": member, "category": category}
    )
    return _listing([_schedule(i) for i in sorted(items, key=lambda i: i["start_at"])])


@mcp.tool(annotations=READ_ONLY)
async def upcoming_schedules(days: int = 14, member: str | None = None) -> dict:
    """지금부터 days일 안에 시작하거나 아직 진행 중인 일정을 시작 시각 순으로 돌려준다.
    days는 최대 60."""
    days = max(1, min(days, 60))
    now = datetime.now(KST)
    until = now + timedelta(days=days)
    found: dict[str, dict] = {}
    for year, month in _month_iter(now, until):
        for item in await _get("/api/schedules", {"year": year, "month": month, "member": member}):
            if _parse(item["end_at"]) >= now and _parse(item["start_at"]) <= until:
                found[item["schedule_id"]] = item
    return _listing([_schedule(i) for i in sorted(found.values(), key=lambda i: i["start_at"])])


@mcp.tool(annotations=READ_ONLY)
async def list_official_posts(
    account: Account | None = None, page: int = 1, page_size: int = 10
) -> dict:
    """공식 X 계정 글을 최신순으로 조회한다. nmixx_official=공식 계정, we_nmixx=멤버 공용 계정.
    본문은 앞부분만 돌려주니 전체는 get_official_post로 본다."""
    page_size = max(1, min(page_size, PAGE_SIZE_MAX))
    data = await _get(
        "/api/officials", {"account": account, "page": max(1, page), "page_size": page_size}
    )
    return {
        "total": data["total"],
        "page": data["page"],
        "items": [_official(i) for i in data["items"]],
    }


@mcp.tool(annotations=READ_ONLY)
async def search_official_posts(
    query: str, account: Account | None = None, max_pages: int = 5
) -> dict:
    """공식 X 글의 제목·본문에서 query를 찾는다(대소문자 무시). 최신 글부터
    max_pages×50개까지만 훑는다(최대 10페이지)."""
    needle = query.strip().casefold()
    if not needle:
        raise ToolError("검색어를 입력하세요.")
    max_pages = max(1, min(max_pages, SEARCH_PAGES_MAX))
    matches, scanned = [], 0
    for page in range(1, max_pages + 1):
        data = await _get(
            "/api/officials", {"account": account, "page": page, "page_size": PAGE_SIZE_MAX}
        )
        scanned += len(data["items"])
        for item in data["items"]:
            if needle in item["title"].casefold() or needle in item["content"].casefold():
                matches.append(_official(item))
        if page * PAGE_SIZE_MAX >= data["total"]:
            break
    return {"query": query, "scanned": scanned, "matches": matches}


@mcp.tool(annotations=READ_ONLY)
async def get_official_post(official_id: str) -> dict:
    """공식 X 글 하나를 본문 전체와 함께 조회한다."""
    try:
        oid = uuid.UUID(official_id)  # UUID가 아니면 요청 전에 거부(경로 조작 방지)
    except ValueError as exc:
        raise ToolError("official_id는 UUID 형식이어야 합니다.") from exc
    item = await _get(f"/api/officials/{oid}")
    result = _official(item, full=True)
    result["photo_links"] = item.get("photo_links", [])
    result["video_links"] = item.get("video_links", [])
    return result


@mcp.tool(annotations=READ_ONLY)
async def list_votes(
    member: str | None = None, category: str | None = None, ongoing_only: bool = True
) -> dict:
    """팬 투표 일정을 조회한다. 기본은 지금 진행 중인 투표만."""
    now = datetime.now(KST)
    items = await _get("/api/votes", {"member": member, "category": category})
    if ongoing_only:
        items = [i for i in items if _parse(i["start_at"]) <= now <= _parse(i["end_at"])]
    return _listing(
        [
            {
                "vote_id": i["vote_id"],
                "title": i["title"],
                "category": i["category"],
                "member": i["member"],
                "organizer": i["organizer"],
                "start_at": _kst(i["start_at"]),
                "end_at": _kst(i["end_at"]),
                "link": i["link"],
            }
            for i in sorted(items, key=lambda i: i["end_at"])
        ]
    )


@mcp.tool(annotations=READ_ONLY)
async def search_songs(query: str) -> dict:
    """곡 목록에서 곡명·앨범명으로 찾는다(대소문자 무시). 음원 사이트별 곡 번호도 돌려준다."""
    needle = query.strip().casefold()
    if not needle:
        raise ToolError("검색어를 입력하세요.")
    songs = await _get("/api/playlists")
    return _listing(
        [
            {
                "music_id": s["music_id"],
                "song": s["song"],
                "album": s["album"],
                "artist": s["artist"],
                "duration": s.get("duration"),
                "ids": {site: s.get(site) for site in ("melon", "genie", "bugs", "flo", "vibe")},
            }
            for s in songs
            if needle in s["song"].casefold() or needle in s["album"].casefold()
        ][:PAGE_SIZE_MAX]
    )


@mcp.tool(annotations=READ_ONLY)
async def bustercall_stats() -> dict:
    """지금 진행 중인 총공(해시태그 챌린지)의 클릭 수·참여자 수를 조회한다."""
    data = await _get("/api/bustercall/stats")
    if "ts" in data:
        data["ts_kst"] = datetime.fromtimestamp(data["ts"], KST).isoformat(timespec="minutes")
    return data


@mcp.tool(annotations=LOCAL_READ_ONLY)
def crawler_status() -> dict:
    """이 PC의 X 크롤러 상태: 계정별 로컬 수집 현황과 마지막 실행 결과(health.json)."""
    result: dict[str, Any] = {"data_dir": str(CRAWLER_DATA)}
    db = CRAWLER_DATA / "archive.db"
    if db.exists():
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "select username, count(*), max(cast(id as integer)), max(created_at), "
                "max(fetched_at) from tweets group by username"
            ).fetchall()
        finally:
            conn.close()
        result["accounts"] = [
            {
                "username": r[0],
                "tweets": r[1],
                "latest_tweet_id": str(r[2]),
                "latest_tweet_at": _kst(r[3]),
                "last_fetched_at": _kst(r[4]),
            }
            for r in rows
        ]
    else:
        result["accounts"] = []
    health = CRAWLER_DATA / "health.json"
    result["last_run"] = json.loads(health.read_text("utf-8")) if health.exists() else None
    return result


if __name__ == "__main__":
    mcp.run()
