"""이미 `(본문 없음)`으로 저장된 타래 글을 새 타래 규칙(formatter.thread_title/thread_content)으로
고친다. docs/x_crawler/261218_크롤러_정책_변경.md의 "타래 글 저장 방식" 참고.

운영 DB(officials)엔 타래 첫 글(conversation_id) 정보가 없어서 다음 순서로 찾는다:
1. 이 PC의 로컬 기록(data/archive.db)
2. 없으면 크롤러 브라우저(로그인 세션)로 X의 트윗 페이지를 열어 확인(--no-lookup이면 생략)

실행(레포 루트에서). 기본은 미리보기, --apply를 붙여야 실제로 고친다:
    python -m x_crawler.fix_thread_posts               # 최신 10개 미리보기
    python -m x_crawler.fix_thread_posts --apply
    python -m x_crawler.fix_thread_posts --limit 30
"""

import argparse
import asyncio
import random
from datetime import datetime, timezone
from pathlib import Path

import yaml
from playwright.async_api import async_playwright

from . import env, mongo_sync
from .browser import PageBlocked, RateLimited, SessionExpired, lookup_tweet, open_context
from .formatter import thread_content, thread_title
from .storage import Storage

BASE_DIR = Path(__file__).resolve().parent
EMPTY = "(본문 없음)"


async def _lookup_missing(cfg: dict, targets: list[tuple[str, str]]) -> dict[str, tuple]:
    """X 트윗 페이지에서 (conversation_id, 본문, 다른 계정 답글 여부)를 확인한다.
    targets: [(X 사용자명, 트윗 id)]. 못 찾은 트윗은 결과에 없다."""
    found: dict[str, tuple] = {}
    if not targets:
        return found
    print(f"로컬 기록에 없는 트윗 {len(targets)}개를 X에서 확인합니다...")
    async with async_playwright() as p:
        browser, context = await open_context(p, cfg["headless"], BASE_DIR / cfg["session_path"])
        try:
            for i, (username, tweet_id) in enumerate(targets):
                if i > 0:
                    await asyncio.sleep(random.uniform(2, 5))  # 연속 요청 간격
                try:
                    tweet = await lookup_tweet(context, username, tweet_id)
                except (SessionExpired, PageBlocked, RateLimited) as exc:
                    print(f"  X 조회 중단: {exc}")
                    break
                if tweet is not None:
                    found[tweet_id] = (tweet.conversation_id, tweet.text, tweet.is_reply)
        finally:
            await browser.close()
    print(f"  {len(found)}개 확인\n")
    return found


async def run(limit: int, apply: bool, lookup: bool) -> None:
    cfg = yaml.safe_load((BASE_DIR / "config.yaml").read_text(encoding="utf-8"))
    usernames = {a["official_account"]: a["username"] for a in cfg["accounts"]}
    store = Storage(str(BASE_DIR / cfg["db_path"]))
    col = mongo_sync._officials_col()

    cursor = col.find(
        {
            "created_by": "auto",
            "deleted_at": None,
            "title": EMPTY,
            "source_tweet_id": {"$exists": True},
        },
        {"title": 1, "content": 1, "source_tweet_id": 1, "account": 1, "posted_at": 1},
        sort=[("posted_at", -1)],
        limit=limit,
    )
    docs = await cursor.to_list(length=limit)
    print(f"대상 DB: {env.MONGODB_DB} | (본문 없음) 글 최신 {len(docs)}개\n")

    # 트윗 id -> (conversation_id, 본문, 다른 계정 답글 여부)
    info: dict[str, tuple] = {}
    missing: list[tuple[str, str]] = []
    for doc in docs:
        tweet_id = doc["source_tweet_id"]
        row = store.conn.execute(
            "SELECT conversation_id, text, is_reply FROM tweets WHERE id = ?", (tweet_id,)
        ).fetchone()
        if row is not None:
            info[tweet_id] = (row[0], row[1], bool(row[2]))
        elif lookup and doc["account"] in usernames:
            missing.append((usernames[doc["account"]], tweet_id))
    info.update(await _lookup_missing(cfg, missing))

    fixed = skipped = 0
    for doc in docs:
        tweet_id = doc["source_tweet_id"]
        head = f"{doc['posted_at'][:16]} {doc['account']} {doc['_id']} (트윗 {tweet_id})"

        def skip(reason: str, head: str = head) -> None:
            nonlocal skipped
            print(f"[건너뜀] {head}\n         {reason}")
            skipped += 1

        if tweet_id not in info:
            skip("원글을 알 수 없음(로컬 기록에 없고 X에서도 못 찾음 — 삭제됐을 수 있음)")
            continue
        conversation_id, text, is_reply = info[tweet_id]
        if is_reply:
            skip("다른 계정에 단 답글")
            continue
        if not conversation_id or conversation_id == tweet_id:
            skip("타래가 아닌 단일 글(본문이 원래 없음)")
            continue
        root = await mongo_sync.find_official_by_tweet(conversation_id)
        if root is None:
            skip(f"타래 원글(트윗 {conversation_id})이 DB에 없음")
            continue

        own_text = (text or "").strip()
        if not own_text and doc["content"] != EMPTY:
            own_text = doc["content"]
        new_title = thread_title(root["title"])
        new_content = thread_content(own_text, f"{env.SITE_URL}/official/{root['_id']}")
        print(f"[수정]   {head}\n         제목: {doc['title']!r} → {new_title!r}")
        print(f"         본문: {doc['content'][:40]!r} → {new_content[:120]!r}")
        fixed += 1
        if apply:
            await col.update_one(
                {"_id": doc["_id"]},
                {
                    "$set": {
                        "title": new_title,
                        "content": new_content,
                        "source_conversation_id": conversation_id,
                        # updated_by는 관리자 UUID만 받는 필드라 비워 둔다(created_by="auto"와 다름)
                        "updated_at": mongo_sync._iso(datetime.now(timezone.utc)),
                    }
                },
            )

    action = "수정함" if apply else "수정 예정(미리보기 — 반영하려면 --apply)"
    print(f"\n{action}: {fixed}개 / 건너뜀: {skipped}개")


def main() -> None:
    ap = argparse.ArgumentParser(description="(본문 없음) 타래 글을 새 타래 규칙으로 고침")
    ap.add_argument("--limit", type=int, default=10, help="최신 몇 개까지 볼지(기본 10)")
    ap.add_argument("--apply", action="store_true", help="실제로 DB를 고침(없으면 미리보기)")
    ap.add_argument(
        "--no-lookup",
        action="store_true",
        help="로컬 기록에 없는 트윗을 X에서 확인하지 않음",
    )
    args = ap.parse_args()
    asyncio.run(run(args.limit, args.apply, lookup=not args.no_lookup))


if __name__ == "__main__":
    main()
