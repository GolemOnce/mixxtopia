import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.core.config import settings
from app.core.rate_limit import rate_limit
from app.schemas.crawler_trigger import (
    CrawlerTriggerClaimResponse,
    CrawlerTriggerCreateRequest,
    CrawlerTriggerCreateResponse,
)
from app.service import crawler_trigger as crawler_trigger_service

router = APIRouter(prefix="/api/crawler-triggers", tags=["crawler-trigger"])


def _check_token(expected: str, given: str | None) -> None:
    # 토큰이 설정 안 된 환경(로컬 등)에선 API 자체가 없는 것처럼 404
    if not expected:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    if not given or not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "토큰이 올바르지 않습니다.")


@router.post(
    "",
    response_model=CrawlerTriggerCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("crawler_trigger", 30, 3600))],
)
async def create_trigger(
    payload: CrawlerTriggerCreateRequest | None = None,
    x_trigger_token: str | None = Header(default=None),
):
    _check_token(settings.crawler_trigger_token, x_trigger_token)
    account = payload.account.value if payload and payload.account else None
    await crawler_trigger_service.request_crawl(account)
    return CrawlerTriggerCreateResponse(accepted=True)


@router.post(
    "/claim",
    response_model=CrawlerTriggerClaimResponse,
    dependencies=[Depends(rate_limit("crawler_trigger_claim", 180, 3600))],
)
async def claim_triggers(x_claim_token: str | None = Header(default=None)):
    _check_token(settings.crawler_claim_token, x_claim_token)
    accounts, requested_at = await crawler_trigger_service.claim_requests()
    return CrawlerTriggerClaimResponse(accounts=accounts, requested_at=requested_at)
