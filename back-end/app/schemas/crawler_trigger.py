from datetime import datetime

from pydantic import BaseModel

from app.model.official import OfficialAccount


class CrawlerTriggerCreateRequest(BaseModel):
    # 비우면 두 계정 모두 수집
    account: OfficialAccount | None = None


class CrawlerTriggerCreateResponse(BaseModel):
    accepted: bool


class CrawlerTriggerClaimResponse(BaseModel):
    # 비어 있으면 대기 중인 요청 없음. "all"이면 전 계정
    accounts: list[str]
    requested_at: datetime | None = None
