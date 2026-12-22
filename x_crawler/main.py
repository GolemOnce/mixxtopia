"""실행(mixxtopia/ 레포 루트에서):
      python -m x_crawler.main                  (전체 계정 순차)
      python -m x_crawler.main --account WE_NMIXX  (계정 하나만 → cron으로 주기 따로 줄 때)"""
import argparse
import asyncio
import logging
import random
from datetime import datetime
from pathlib import Path

import httpx
import yaml
from playwright.async_api import BrowserContext, async_playwright

from . import env, health, mongo_sync, s3_upload
from .browser import PageBlocked, RateLimited, SessionExpired, crawl_account, open_context
from .formatter import build_post, is_thread, save_post, thread_content, thread_title
from .media import download_all
from .models import Tweet
from .storage import Storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("main")

# config.yaml/session/data 전부 x_crawler/ 기준 상대경로 — cwd가 레포 루트든 x_crawler/든
# 항상 같은 위치를 보게 한다(python -m x_crawler.main은 레포 루트에서 실행해야 하므로).
BASE_DIR = Path(__file__).resolve().parent


async def sync_to_mixxtopia(
    tweet: Tweet, files: list, official_account: str | None, title: str
) -> None:
    """officials 컬렉션에 바로 적재. 실패하면 호출부에서 store.save()를 건너뛰어
    다음 실행 때 이 트윗부터 다시 시도하게 한다(미디어 다운로드 실패 처리와 동일한 전략)."""
    if official_account is None:
        log.warning("config.yaml에 official_account가 없어 mixxtopia 동기화를 건너뜀")
        return
    if await mongo_sync.official_exists(tweet.id):
        return

    content = tweet.text
    if is_thread(tweet):
        # 타래 글: 제목은 🧵 + 원글 제목, 본문 끝엔 mixxtopia의 원글 링크. 트윗은 오래된
        # 순으로 처리해서 같은 실행에서 원글이 먼저 들어가 있다.
        root = await mongo_sync.find_official_by_tweet(tweet.conversation_id)
        if root is not None:
            title = thread_title(root["title"])
            content = thread_content(tweet.text, f"{env.SITE_URL}/official/{root['_id']}")
        else:
            log.warning("[%s] 타래 원글(%s)이 DB에 없음 → 원글 링크 없이 저장", tweet.username,
                        tweet.conversation_id)
            title = thread_title(title)

    # 원본은 전부(사진+영상) S3에 올려서 로컬 디스크에만 의존하지 않게 한다.
    # officials.photo_links/video_links는 타입별로 나눠 담는다(각각 최대 4개 —
    # X 자체 업로드 제한과 동일. animated_gif도 parser.py에서 이미 mp4로 받아와서 영상 취급).
    photo_links = []
    video_links = []
    for i, media, local_path in files:
        key = f"{tweet.username}/{tweet.id}_{i}.{media.ext}"
        url = s3_upload.upload_file(local_path, key)
        if media.type == "photo":
            photo_links.append(url)
        else:
            video_links.append(url)

    await mongo_sync.insert_official(
        tweet, official_account, title, content, photo_links[:4], video_links[:4]
    )


async def process_account(
    context: BrowserContext,
    http: httpx.AsyncClient,
    store: Storage,
    cfg: dict,
    acc: dict,
    backfill: bool = False,
    max_scrolls_override: int | None = None,
    debug_dump: bool = False,
    report: dict | None = None,
) -> dict:
    """한 계정을 수집·저장하고 {"saved", "already"} 개수를 돌려준다. report엔 crawl_account의
    응답/파싱 요약이 채워진다(health.json 판정용)."""
    username = acc["username"]
    sync_enabled = cfg.get("mixxtopia_sync", {}).get("enabled", False)
    last_id = store.get_last_id(username)
    if last_id is None and sync_enabled and acc.get("official_account") and not backfill:
        # 로컬 아카이브가 비어 있으면(새 PC/초기화) "첫 실행"으로 보고 과거까지 전부 훑게 된다.
        # 운영 DB에 마지막으로 적재한 트윗을 시작점으로 써서 이미 있는 글을 다시 받지 않는다.
        last_id = await mongo_sync.latest_tweet_id(acc["official_account"])
        if last_id is not None:
            log.info("[%s] 로컬 기록 없음 → 운영 DB의 마지막 트윗(%d)부터 수집", username, last_id)
    # --backfill이면 last_id를 무시하고 처음부터 다시 훑는다(이미 받은 트윗은
    # store.exists()가 걸러주니 재다운로드/재업로드는 안 됨 — 더 과거 글만 새로 처리됨).
    crawl_since = None if backfill else last_id
    # or로 쓰면 --max-scrolls 0(=무제한)이 falsy라서 무시되고 config 기본값으로 빠지는
    # 버그가 생기므로 is not None으로 명시적으로 구분한다.
    if max_scrolls_override is not None:
        max_scrolls = max_scrolls_override
    else:
        max_scrolls = acc.get("max_scrolls", cfg["max_scrolls"])
    log.info("[%s] 시작 (last_id=%s, backfill=%s, max_scrolls=%d)", username, last_id, backfill, max_scrolls)

    dump_dir = None
    if debug_dump:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dump_dir = BASE_DIR / "data" / "debug" / f"{username}_{stamp}"
    tweets = await crawl_account(
        context, username, crawl_since,
        max_scrolls=max_scrolls,
        stall_limit=cfg["stall_limit"],
        dump_dir=dump_dir,
        report=report,
    )
    if debug_dump:
        # 진단 모드는 수집 결과를 로그로만 보여주고 로컬 기록/운영 DB/S3엔 아무것도 쓰지 않는다
        newest = tweets[-1].created_at.isoformat() if tweets else "-"
        log.info("[%s] 진단 모드: 파싱 %d개(최신 %s), 저장 안 함", username, len(tweets), newest)
        return {"saved": 0, "already": 0}

    new_last_id = last_id
    saved = 0
    already = 0
    for t in tweets:  # 오래된 순
        skip = (t.is_retweet and not acc.get("include_retweets", False)) or \
               (t.is_reply and not acc.get("include_replies", False))
        if not skip and not store.exists(t.id) and sync_enabled and \
                await mongo_sync.official_exists(t.id):
            # 운영 DB에 이미 있는 글 — 미디어를 다시 받지 않고 로컬에 처리 기록만 남긴다
            store.save(t, [])
            already += 1
        elif not skip and not store.exists(t.id):
            try:
                files = await download_all(t, BASE_DIR / cfg["media_dir"], http)
                post = build_post(t, files)
                if sync_enabled:
                    await sync_to_mixxtopia(t, files, acc.get("official_account"), post["title"])
            except Exception as e:
                # 실패 지점에서 멈춰야 다음 실행 때 이 트윗부터 다시 시도함
                # (미디어 다운로드 httpx 에러든, mongo_sync/s3_upload 에러든 전략은 동일)
                log.error("[%s] 처리 실패 %s: %s", username, t.id, e)
                break
            store.save(t, files)
            save_post(post, BASE_DIR / cfg["post_dir"])
            saved += 1
        new_last_id = int(t.id)

    if new_last_id is not None and new_last_id != last_id:
        store.set_last_id(username, new_last_id)
    log.info(
        "[%s] 완료: 수집 %d / 저장 %d / 운영 DB에 이미 있음 %d",
        username,
        len(tweets),
        saved,
        already,
    )
    return {"saved": saved, "already": already}


async def run(
    only: str | None,
    guest: bool = False,
    backfill: bool = False,
    max_scrolls_override: int | None = None,
    debug_dump: bool = False,
) -> None:
    cfg = yaml.safe_load((BASE_DIR / "config.yaml").read_text(encoding="utf-8"))
    accounts = [a for a in cfg["accounts"] if only is None or a["username"].lower() == only.lower()]
    if not accounts:
        raise SystemExit(f"config에 없는 계정: {only}")

    started_at = datetime.now()
    results: list[dict] = []
    run_error = ""
    try:
        if cfg.get("mixxtopia_sync", {}).get("enabled", False):
            s3_upload.ensure_bucket()
            await mongo_sync.ensure_indexes()
        store = Storage(str(BASE_DIR / cfg["db_path"]))
        await _run_accounts(
            cfg, accounts, store, guest, backfill, max_scrolls_override, debug_dump, results
        )
    except Exception as exc:
        run_error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        # 진단 모드는 실제 수집이 아니므로 상태를 덮어쓰지 않는다. 예외로 끝나도 기록은 남긴다.
        # 계정을 하나도 못 돌리고 실패했으면(DB·S3·브라우저 준비 단계) 전 계정을 error로 남긴다.
        if not debug_dump:
            done = {r["username"] for r in results}
            missed = "error" if run_error and not results else "skipped"
            results += [
                health.account_result(a["username"], missed, {}, message=run_error)
                for a in accounts
                if a["username"] not in done
            ]
            report = health.build(started_at, results)
            health.write(BASE_DIR / "data" / "health.json", report)
            log.info("실행 상태: %s (data/health.json)", report["status"])


async def _run_accounts(
    cfg: dict,
    accounts: list[dict],
    store: Storage,
    guest: bool,
    backfill: bool,
    max_scrolls_override: int | None,
    debug_dump: bool,
    results: list[dict],
) -> None:
    async with async_playwright() as p, httpx.AsyncClient(timeout=60, follow_redirects=True) as http:
        # --guest면 세션을 아예 안 실어서 로그아웃 상태(게스트)로 접속한다 — 공개 계정
        # 타임라인은 비로그인으로도 보이므로, "세션 쿠키 문제"와 "파서/엔드포인트 문제"를
        # 구분하는 용도로만 쓴다(실제 운영은 로그인 세션 기준).
        browser, context = await open_context(
            p, cfg["headless"], None if guest else BASE_DIR / cfg["session_path"]
        )
        session_expired = False
        try:
            for i, acc in enumerate(accounts):
                if i > 0:
                    await asyncio.sleep(random.uniform(*cfg["account_delay_sec"]))
                report: dict = {}

                def record(
                    outcome: str,
                    counts: dict | None = None,
                    message: str = "",
                    username: str = acc["username"],
                    report: dict = report,
                ) -> None:
                    results.append(
                        health.account_result(username, outcome, report, counts, message)
                    )

                try:
                    counts = await process_account(
                        context, http, store, cfg, acc,
                        backfill=backfill, max_scrolls_override=max_scrolls_override,
                        debug_dump=debug_dump, report=report,
                    )
                    record("ok", counts)
                except RateLimited:
                    log.warning("rate limit → 남은 계정은 다음 실행으로 미룸")
                    record("rate_limited")
                    break
                except PageBlocked as exc:
                    log.error("%s → X가 접속을 거부함, 남은 계정은 다음 실행으로 미룸", exc)
                    record("blocked", message=str(exc))
                    break
                except SessionExpired:
                    # 로그인 세션이 깨진 채로 끝까지 돌면 guest 쿠키가 쌓여서, 아래에서
                    # state.json에 그 쿠키를 저장해버리면 멀쩡했던 세션까지 덮어써진다.
                    # 저장을 아예 건너뛰어 기존 세션을 보존한다 — save_session.py/
                    # import_cookies.py로 다시 세션을 만들어야 함.
                    log.error("[%s] 세션 만료됨 → state.json 저장 건너뜀, 세션 재발급 필요", acc["username"])
                    record("session_expired")
                    session_expired = True
                    break
                except Exception as exc:
                    # 운영 DB·S3 연결 실패 등 — 상태를 남기고 예전처럼 실행은 실패로 끝낸다
                    record("error", message=f"{type(exc).__name__}: {exc}")
                    raise

            if not guest and not session_expired:
                cookies = await context.cookies()
                if any(c["name"] == "auth_token" and c["value"] for c in cookies):
                    await context.storage_state(path=str(BASE_DIR / cfg["session_path"]))  # 갱신된 쿠키 저장
                else:
                    log.error("auth_token 쿠키가 없어 로그인되지 않은 것으로 보임 → state.json 저장 건너뜀")
        finally:
            await browser.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", help="이 계정만 실행")
    ap.add_argument(
        "--guest",
        action="store_true",
        help="로그인 세션 없이 게스트로 접속(진단용) — mixxtopia_sync는 하지 않는 게 안전하니 "
        "config.yaml의 mixxtopia_sync.enabled를 꺼두고 쓰는 걸 권장",
    )
    ap.add_argument(
        "--backfill",
        action="store_true",
        help="last_id 무시하고 처음부터 다시 훑기(이미 받은 트윗은 재처리 안 됨). "
        "--max-scrolls랑 같이 써서 한 번에 더 멀리까지 긁을 때 사용",
    )
    ap.add_argument(
        "--max-scrolls",
        type=int,
        help="이번 실행만 config.yaml의 max_scrolls를 무시하고 이 값 사용. "
        "0이면 횟수 상한 없이 stall_limit에 도달할 때까지(=진짜 끝까지) 돈다",
    )
    ap.add_argument(
        "--debug-dump",
        action="store_true",
        help="진단용: 페이지 HTML/API 응답/화면을 data/debug/에 저장만 하고 "
        "로컬 기록·운영 DB·S3엔 아무것도 쓰지 않음",
    )
    args = ap.parse_args()
    asyncio.run(
        run(
            args.account,
            guest=args.guest,
            backfill=args.backfill,
            max_scrolls_override=args.max_scrolls,
            debug_dump=args.debug_dump,
        )
    )
