from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.rate_limit import rate_limit
from app.schemas.photo import PhotoSearchResponse, PhotoSearchResultResponse
from app.service import photo as photo_service

router = APIRouter(prefix="/api/photos", tags=["photo"])

# nginx 기본 요청 한도(1MB)와 맞춤. 프론트는 긴 변 1024px JPEG로 줄여서 보낸다.
MAX_UPLOAD_BYTES = 1_000_000
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}


def _looks_like_image(data: bytes) -> bool:
    return (
        data.startswith(b"\xff\xd8\xff")
        or data.startswith(b"\x89PNG\r\n\x1a\n")
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    )


async def _read_body(request: Request) -> bytes:
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "사진이 너무 큽니다.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "사진이 너무 큽니다.")
    return bytes(body)


@router.post(
    "/searches",
    response_model=PhotoSearchResponse,
    dependencies=[Depends(rate_limit("photo_search", 30, 3600))],
)
async def search_by_photo(request: Request, limit: int = Query(default=12, ge=1, le=24)):
    """사진으로 찾기 — 요청 본문이 이미지 자체(Content-Type: image/jpeg|png|webp).
    올린 사진은 벡터로 바꾸는 데만 쓰고 저장하지 않는다."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "JPEG, PNG, WEBP 사진만 올릴 수 있습니다."
        )
    data = await _read_body(request)
    if not _looks_like_image(data):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "JPEG, PNG, WEBP 사진만 올릴 수 있습니다."
        )

    try:
        vector = await photo_service.embed_photo(data)
        results = await photo_service.search_similar(vector, limit)
    except photo_service.InvalidPhotoError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "사진을 읽을 수 없습니다."
        ) from exc
    except photo_service.PhotoSearchUnavailableError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "사진 검색을 잠시 사용할 수 없습니다."
        ) from exc
    return PhotoSearchResponse(items=[PhotoSearchResultResponse(**r) for r in results])
