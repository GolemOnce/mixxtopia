"""Playwright로 프로필 페이지를 열고, 타임라인 GraphQL 응답을 가로채서 수집.

오퍼레이션 이름이 X 쪽에서 예고 없이 바뀐다(예: UserTweets → UserOriginalsTimeline,
2026-10 확인). 여러 이름을 한 번에 받아두고, 또 바뀌면 DevTools > Network에서
graphql로 필터링 후 트윗 목록을 실어나르는(사이즈 큰) 요청 이름을 OPERATION_NAMES에 추가.

2026-12부터 첫 페이지(최신 글)는 GraphQL 요청 없이 페이지 HTML에 실려 온다 — HTML 안의
응답도 같이 꺼내 읽는다(extract_embedded_responses). 원인 추적이 필요하면 --debug-dump."""
import itertools
import json
import logging
import random
import re
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Playwright, Response

from .models import Tweet
from .parser import _to_tweet, parse_user_tweets

log = logging.getLogger(__name__)

OPERATION_NAMES = ("UserTweets", "UserTweetsAndReplies", "UserOriginalsTimeline")

# 수집이 0개로 끝났을 때 원인 확인용으로 GraphQL 응답 원문을 남기는 곳(.gitignore 처리된 data/ 아래)
DEBUG_DIR = Path(__file__).resolve().parent / "data" / "debug"

# 페이지 HTML에 실려 오는 응답을 진단 로그/저장에서 부르는 이름
HTML_OP = "PageHTML"

# 페이지 HTML 스크립트 안에 GraphQL 응답이 JS 문자열로 들어 있다:
#   result:$R[48]={kind:0,value:"{\"data\":{\"user_result_by_screen_name\":...}}"}
_EMBED_RE = re.compile(r'value:"((?:[^"\\]|\\.)*)"', re.S)

# 페이지를 연 뒤 첫 타임라인 응답을 기다리는 최대 시간(초)
TIMELINE_WAIT_SEC = 20

# /graphql/{해시}/{이름} 형식. 해시 없이 /graphql/{이름}으로 바뀌어도 잡히게 해시는 선택
_OPERATION_RE = re.compile(r"/graphql/(?:[^/?]+/)?([A-Za-z0-9_]+)(?:\?|$)")


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)


async def open_context(
    p: Playwright, headless: bool, session_path: Path | None
) -> tuple[Browser, BrowserContext]:
    """크롤러 공용 브라우저/컨텍스트. save_session.py와 동일하게 자동화 탐지 신호를 줄여서,
    저장된 세션으로 돌아다닐 때도 X가 "자동화된 브라우저"로 보고 더 자주 막거나 rate-limit
    걸지 않게 한다. session_path=None이면 로그아웃(게스트) 상태."""
    browser = await p.chromium.launch(
        headless=headless, args=["--disable-blink-features=AutomationControlled"]
    )
    context = await browser.new_context(
        storage_state=str(session_path) if session_path else None,
        locale="ko-KR",
        timezone_id="Asia/Seoul",
        viewport={"width": 1280, "height": 900},
        user_agent=USER_AGENT,
    )
    return browser, context


class SessionExpired(Exception):
    pass


class RateLimited(Exception):
    pass


class PageBlocked(Exception):
    """프로필 페이지 자체가 4xx/5xx로 거부됨(차단/점검 등). 이때는 타임라인 응답이 아예
    안 오므로, 그냥 두면 "새 트윗 없음"과 구분이 안 된다."""


async def crawl_account(
    context: BrowserContext,
    username: str,
    last_id: int | None,
    max_scrolls: int,
    stall_limit: int = 3,
    dump_dir: Path | None = None,
    report: dict | None = None,
) -> list[Tweet]:
    """last_id보다 새로운 트윗을 오래된 순으로 반환. last_id가 None이면 max_scrolls만큼 백필.
    max_scrolls <= 0이면 횟수 상한 없이, stall_limit(연속으로 새 글 안 잡히는 횟수)에만
    의존해서 진짜 끝까지 돈다 — 대량 백필(수천~수만 개) 때 임의의 숫자를 안 넣어도 됨.
    report를 넘기면 받은 응답·파싱 결과 요약을 채워준다(health.py가 형식 변경 판정에 씀)."""
    page = await context.new_page()
    collected: dict[str, Tweet] = {}
    state = {"reached": False, "rate_limited": False, "timeline_seen": False}
    # 오퍼레이션 이름 -> [응답 수, 최대 크기(B), 이 계정 트윗으로 파싱된 수]. 수집 0개일 때 진단용
    seen_ops: dict[str, list[int]] = {}
    debug_bodies: dict[str, bytes] = {}
    announced: set[str] = set()

    def handle(op: str, data: dict, known: bool) -> None:
        stats = seen_ops.setdefault(op, [0, 0, 0])
        mine = [
            t
            for t in parse_user_tweets(data)
            if not t.username or t.username.lower() == username.lower()
        ]
        stats[2] += len(mine)
        if known or mine:
            state["timeline_seen"] = True
        if mine and not known and op not in announced:
            # X가 타임라인 오퍼레이션 이름을 또 바꾼 경우 — 이 계정 트윗이 실려 오면 받아준다
            announced.add(op)
            log.warning(
                "[%s] 등록 안 된 오퍼레이션 %s에서 트윗 수집 — OPERATION_NAMES에 추가 권장",
                username,
                op,
            )

        for t in mine:
            # tweet id는 snowflake라 시간순 증가 → 숫자 비교로 since 판정.
            # 등록 안 된 오퍼레이션(추천/검색 등일 수도 있음)은 since 판정에 쓰지 않는다.
            if last_id is not None and int(t.id) <= last_id:
                if known:
                    state["reached"] = True
                continue
            collected[t.id] = t

    async def on_response(res: Response) -> None:
        if res.request.resource_type == "document":
            # 타임라인 첫 페이지(=최신 글)는 GraphQL 요청 없이 페이지 HTML에 실려 온다
            # (2026-12 확인). GraphQL 요청은 스크롤할 때 나가는 두 번째 페이지부터.
            if res.status != 200:
                return
            try:
                html = (await res.body()).decode("utf-8", errors="replace")
            except Exception:
                return
            stats = seen_ops.setdefault(HTML_OP, [0, 0, 0])
            stats[0] += 1
            if len(html) > stats[1]:
                stats[1] = len(html)
                debug_bodies[HTML_OP] = html.encode("utf-8")
            for data in extract_embedded_responses(html):
                handle(HTML_OP, data, known=True)
            return

        m = _OPERATION_RE.search(res.url)
        if not m:
            return
        op = m.group(1)
        known = op in OPERATION_NAMES
        stats = seen_ops.setdefault(op, [0, 0, 0])
        stats[0] += 1

        if res.status == 429:
            if known:
                state["rate_limited"] = True
            return
        if res.status != 200:
            if known:
                log.warning("타임라인 응답 %s: %s (%s)", res.status, username, res.url)
            return
        try:
            body = await res.body()
            data = json.loads(body)
        except Exception:
            return
        if len(body) > stats[1]:
            stats[1] = len(body)
            debug_bodies[op] = body
        handle(op, data, known)

    page.on("response", on_response)  # goto 전에 등록해야 첫 응답을 안 놓침
    dump_index: list[str] = []
    if dump_dir is not None:
        page.on("response", _make_dumper(dump_dir, dump_index))
    try:
        nav = await page.goto(f"https://x.com/{username}", wait_until="domcontentloaded")
        if "/login" in page.url or "/i/flow" in page.url:
            raise SessionExpired("세션 만료 → save_session.py 다시 실행")
        if nav is not None and nav.status >= 400:
            raise PageBlocked(f"{username} 프로필 페이지 응답 {nav.status}")
        # 타임라인 첫 페이지 요청이 페이지 로드 직후가 아니라 스크롤/화면 노출 뒤에 나가는
        # 경우가 있다(2026-12 확인) — 가만히 기다리면 안 오므로, 창을 앞으로 가져오고
        # 조금씩 스크롤하면서 첫 응답이 올 때까지 기다린다.
        await page.bring_to_front()
        await page.wait_for_timeout(random.randint(3000, 5000))
        for sec in range(TIMELINE_WAIT_SEC):
            if state["timeline_seen"] or state["rate_limited"]:
                break
            if sec % 3 == 0:
                await page.mouse.wheel(0, random.randint(400, 900))
            await page.wait_for_timeout(1000)
        else:
            log.warning("[%s] %d초 넘게 타임라인 응답이 없음", username, TIMELINE_WAIT_SEC)

        stall = 0
        scroll_iter = itertools.count() if max_scrolls <= 0 else range(max_scrolls)
        for i in scroll_iter:
            if state["reached"] or state["rate_limited"]:
                break
            before = len(collected)
            # window.scrollBy()도 안 먹힐 수 있다 — X 타임라인은 window가 아니라
            # 내부의 가상화된(virtualized) div가 스크롤 컨테이너인 경우가 있어서,
            # 그러면 창을 스크롤해봤자 그 안쪽 리스트는 안 움직여 다음 페이지 로드가
            # 안 터진다. 마지막 트윗 엘리먼트를 직접 찾아 그쪽으로 스크롤시키면
            # Playwright가 실제 스크롤 컨테이너가 뭐든 알아서 맞춰 스크롤해준다.
            tweets_locator = page.locator('article[data-testid="tweet"]')
            tweet_count = await tweets_locator.count()
            if tweet_count > 0:
                try:
                    await tweets_locator.nth(tweet_count - 1).scroll_into_view_if_needed(
                        timeout=5000
                    )
                except Exception:
                    pass
            await page.evaluate(f"window.scrollBy(0, {random.randint(2500, 4000)})")
            await page.mouse.wheel(0, random.randint(2500, 4000))
            await page.wait_for_timeout(random.randint(1500, 3500))
            dom_count = await page.locator('article[data-testid="tweet"]').count()
            total_label = "무제한" if max_scrolls <= 0 else str(max_scrolls)
            log.info(
                "[%s] 스크롤 %d/%s — 누적 수집 %d개, DOM에 렌더된 트윗 %d개",
                username, i + 1, total_label, len(collected), dom_count,
            )
            stall = stall + 1 if len(collected) == before else 0
            if stall >= stall_limit:
                log.info("새 트윗 없음, 스크롤 중단 (%s, %d회)", username, i + 1)
                break

        await page.wait_for_timeout(1000)  # 마지막 응답 핸들러 마무리 대기
        dom_count = await page.locator('article[data-testid="tweet"]').count()
        if dump_dir is not None:
            (dump_dir / "rendered.html").write_text(await page.content(), encoding="utf-8")
            await page.screenshot(path=str(dump_dir / "screen.png"), full_page=False)
            (dump_dir / "index.tsv").write_text("\n".join(dump_index) + "\n", encoding="utf-8")
            log.warning("[%s] 진단 저장 완료(응답 %d개): %s", username, len(dump_index), dump_dir)
    finally:
        await page.close()

    # 이 계정 트윗이 하나라도 파싱됐으면 파서/오퍼레이션은 정상이고 정말 새 글이 없는 것
    parsed_total = sum(parsed for _, _, parsed in seen_ops.values())
    debug_files: list[str] = []
    if not collected and not parsed_total:
        debug_files = _report_empty(username, dom_count, seen_ops, debug_bodies)
    if report is not None:
        report.update(
            ops={
                op: {"responses": n, "max_bytes": size, "parsed": parsed}
                for op, (n, size, parsed) in seen_ops.items()
            },
            parsed=parsed_total,
            collected=len(collected),
            timeline_seen=state["timeline_seen"],
            rate_limited=state["rate_limited"],
            unknown_ops_with_tweets=sorted(announced),
            dom_count=dom_count,
            debug_files=debug_files,
        )

    if state["rate_limited"]:
        log.warning("rate limit 감지: %s", username)
        if not collected:
            raise RateLimited(username)

    return sorted(collected.values(), key=lambda t: int(t.id))


def _report_empty(
    username: str, dom_count: int, seen_ops: dict[str, list[int]], bodies: dict[str, bytes]
) -> list[str]:
    """이 계정 트윗을 하나도 파싱하지 못한 경우 — 진짜 새 글이 없는 게 아니라 응답
    형식/이름이 바뀌었을 가능성이 크다. 받은 GraphQL 응답 요약을 로그로 남기고
    원문을 data/debug/에 저장해서 바로 원인을 볼 수 있게 한다."""
    summary = ", ".join(
        f"{op}(x{n}, {size // 1024}KB, 파싱 {parsed})"
        for op, (n, size, parsed) in sorted(seen_ops.items(), key=lambda kv: -kv[1][1])
    )
    log.warning(
        "[%s] 수집 0개 — 화면 트윗 %d개, 받은 GraphQL: %s",
        username,
        dom_count,
        summary or "없음",
    )
    # 타임라인 오퍼레이션이거나 10KB 이상인 응답만 저장(배지 카운트 같은 자잘한 응답 제외).
    # 화면 트윗 수(DOM 셀렉터)도 X 마크업이 바뀌면 0이 나오므로 저장 조건에 쓰지 않는다.
    targets = {
        op: body
        for op, body in bodies.items()
        if op in OPERATION_NAMES or len(body) >= 10 * 1024
    }
    if not targets:
        return []
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    saved = []
    for op, body in targets.items():
        path = DEBUG_DIR / f"{username}_{op}.json"
        path.write_bytes(body)
        saved.append(str(path))
    log.warning(
        "[%s] 트윗 파싱 0개 — 응답 원문 저장(%s): %s",
        username,
        ", ".join(targets),
        DEBUG_DIR,
    )
    return saved


def _make_dumper(dump_dir: Path, index: list[str]):
    """--debug-dump용: 페이지 HTML과 XHR/fetch 응답을 전부 파일로 남긴다. 타임라인이 GraphQL
    말고 다른 경로(HTML에 실려 오기 등)로 올 때 어디로 오는지 찾기 위한 것."""
    dump_dir.mkdir(parents=True, exist_ok=True)
    index.append("no\tstatus\ttype\tbytes\thas_tweet\turl")

    async def dump(res: Response) -> None:
        rtype = res.request.resource_type
        if rtype not in ("document", "xhr", "fetch", "eventsource", "websocket"):
            return
        try:
            body = await res.body()
        except Exception:
            body = b""
        n = len(index)
        ext = "html" if rtype == "document" else "txt"
        (dump_dir / f"{n:03d}_{rtype}.{ext}").write_bytes(body)
        has_tweet = b"full_text" in body or b"tweet_results" in body
        index.append(f"{n}\t{res.status}\t{rtype}\t{len(body)}\t{int(has_tweet)}\t{res.url[:300]}")

    return dump



def extract_embedded_responses(html: str) -> list[dict]:
    """페이지 HTML에 문자열로 박혀 있는 GraphQL 응답(JSON)들을 꺼낸다. 트윗이 든 것만."""
    out = []
    for m in _EMBED_RE.finditer(html):
        literal = m.group(1)
        if "tweet_results" not in literal:
            continue
        try:
            data = json.loads(json.loads(f'"{literal}"'))  # JS 문자열 → JSON 문자열 → 객체
        except ValueError:
            continue
        if isinstance(data, dict):
            out.append(data)
    return out


def _find_tweet_result(obj, tweet_id: str) -> dict | None:
    """응답 JSON 어디에 있든 rest_id가 tweet_id인 트윗 결과(legacy/details가 있는 것)를 찾는다."""
    if isinstance(obj, dict):
        if obj.get("rest_id") == tweet_id and ("legacy" in obj or "details" in obj):
            return obj
        values = obj.values()
    elif isinstance(obj, list):
        values = obj
    else:
        return None
    for v in values:
        found = _find_tweet_result(v, tweet_id)
        if found is not None:
            return found
    return None


async def lookup_tweet(
    context: BrowserContext, username: str, tweet_id: str, wait_sec: int = 15
) -> Tweet | None:
    """트윗 상세 페이지를 열어 그 트윗 하나를 파싱한다(타래 원글 = conversation_id 확인용).
    상세 페이지도 첫 데이터가 HTML에 실려 오거나 GraphQL(TweetDetail 등)로 오므로 둘 다 본다.
    삭제됐거나 못 찾으면 None."""
    page = await context.new_page()
    found: dict = {}

    async def on_response(res: Response) -> None:
        if "result" in found or res.status != 200:
            return
        try:
            if res.request.resource_type == "document":
                html = (await res.body()).decode("utf-8", errors="replace")
                payloads = extract_embedded_responses(html)
            elif _OPERATION_RE.search(res.url):
                payloads = [json.loads(await res.body())]
            else:
                return
        except Exception:
            return
        for data in payloads:
            result = _find_tweet_result(data, tweet_id)
            if result is not None:
                found["result"] = result.get("tweet", result)
                return

    page.on("response", on_response)
    try:
        url = f"https://x.com/{username}/status/{tweet_id}"
        nav = await page.goto(url, wait_until="domcontentloaded")
        if "/login" in page.url or "/i/flow" in page.url:
            raise SessionExpired("세션 만료 → save_session.py 다시 실행")
        if nav is not None and nav.status >= 400:
            raise PageBlocked(f"트윗 {tweet_id} 페이지 응답 {nav.status}")
        for _ in range(wait_sec):
            if "result" in found:
                break
            await page.wait_for_timeout(1000)
    finally:
        await page.close()

    return _to_tweet(found["result"]) if "result" in found else None
