from datetime import datetime

from pydantic import BaseModel

from app.model.official import OfficialAccount


class PhotoSearchResultResponse(BaseModel):
    official_id: str
    photo_url: str
    account: OfficialAccount
    posted_at: datetime
    title: str
    link: str
    similarity: float


class PhotoSearchResponse(BaseModel):
    items: list[PhotoSearchResultResponse]
