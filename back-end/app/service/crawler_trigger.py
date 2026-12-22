"""X 크롤러 실행 신호 — 휴대폰이 남긴 실행 요청을 Redis에 모아 두고 PC가 가져간다.

PC에 외부 포트를 열지 않으려고 서버를 우편함처럼 쓴다. 요청은 계정 이름 집합(SET)으로
쌓아서 알림이 몰려와도 한 번의 실행으로 합쳐지고, 하루 안에 안 가져가면 사라진다.
"""

from datetime import datetime, timezone

from app.database import redis_client

PENDING_KEY = "crawler_trigger:pending"
REQUESTED_AT_KEY = "crawler_trigger:requested_at"
ALL = "all"
TTL_SECONDS = 24 * 60 * 60


async def request_crawl(account: str | None) -> None:
    await redis_client.sadd(PENDING_KEY, account or ALL)
    await redis_client.expire(PENDING_KEY, TTL_SECONDS)
    # 첫 요청 시각만 남긴다(얼마나 늦게 처리됐는지 확인용)
    await redis_client.set(
        REQUESTED_AT_KEY, datetime.now(timezone.utc).isoformat(), nx=True, ex=TTL_SECONDS
    )


async def claim_requests() -> tuple[list[str], datetime | None]:
    # SPOP은 꺼내기와 지우기가 한 번에 일어나서, 동시에 두 번 가져가도 같은 요청이
    # 두 번 나가지 않는다
    accounts = await redis_client.spop(PENDING_KEY, 10) or []
    if not accounts:
        return [], None
    requested_at = await redis_client.getdel(REQUESTED_AT_KEY)
    return sorted(accounts), datetime.fromisoformat(requested_at) if requested_at else None
