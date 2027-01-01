import asyncio
import base64
import json

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pymongo.errors import PyMongoError

from app.core.config import settings
from app.model.official import officials_col
from app.model.photo import (
    PHOTO_EMBED_MODEL,
    PHOTO_VECTOR_DIM,
    PHOTO_VECTOR_INDEX,
    photo_vectors_col,
)


class PhotoSearchUnavailableError(Exception):
    """임베딩 Lambda나 벡터 인덱스를 쓸 수 없음(설정 없음·장애)."""


class InvalidPhotoError(Exception):
    """이미지로 읽을 수 없는 업로드."""


_lambda_client = None


def _client():
    global _lambda_client
    if _lambda_client is None:
        _lambda_client = boto3.client(
            "lambda",
            region_name=settings.aws_region,
            endpoint_url=settings.photo_embed_endpoint_url,
            # 콜드 스타트(모델 로드)까지 기다릴 수 있게 읽기 제한을 넉넉히, 재시도는 한 번만
            config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}),
        )
    return _lambda_client


def _invoke(data: bytes) -> list[float]:
    resp = _client().invoke(
        FunctionName=settings.photo_embed_function,
        Payload=json.dumps({"image_b64": base64.b64encode(data).decode()}).encode(),
    )
    body = json.loads(resp["Payload"].read())
    if resp.get("FunctionError"):
        raise PhotoSearchUnavailableError(f"Lambda 오류: {body.get('errorType')}")
    if body.get("error"):
        raise InvalidPhotoError(body["error"])
    vector = body.get("embedding")
    if body.get("model") != PHOTO_EMBED_MODEL or len(vector or []) != PHOTO_VECTOR_DIM:
        # 인덱스와 다른 모델로 만든 벡터는 비교 자체가 무의미하다
        raise PhotoSearchUnavailableError(f"임베딩 모델 불일치: {body.get('model')}")
    return vector


async def embed_photo(data: bytes) -> list[float]:
    """올린 사진 → 벡터. 사진은 Lambda로 넘기기만 하고 어디에도 저장하지 않는다."""
    if not settings.photo_embed_function:
        raise PhotoSearchUnavailableError("PHOTO_EMBED_FUNCTION 미설정")
    try:
        return await asyncio.to_thread(_invoke, data)
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise PhotoSearchUnavailableError(str(exc)) from exc


async def search_similar(vector: list[float], limit: int) -> list[dict]:
    """벡터와 가까운 공식 게시판 사진. 삭제됐거나 사진이 바뀐 글은 뺀다."""
    pipeline = [
        {
            "$vectorSearch": {
                "index": PHOTO_VECTOR_INDEX,
                "path": "embedding",
                "queryVector": vector,
                "numCandidates": limit * 20,
                # 아래에서 걸러질 몫까지 넉넉히 받는다
                "limit": limit * 2,
            }
        },
        {
            "$project": {
                "official_id": 1,
                "photo_url": 1,
                "score": {"$meta": "vectorSearchScore"},
            }
        },
    ]
    try:
        hits = [doc async for doc in photo_vectors_col.aggregate(pipeline)]
        ids = list({h["official_id"] for h in hits})
        posts = {
            doc["_id"]: doc
            async for doc in officials_col.find(
                {"_id": {"$in": ids}, "deleted_at": None},
                {"posted_at": 1, "account": 1, "title": 1, "link": 1, "photo_links": 1},
            )
        }
    except PyMongoError as exc:
        # 벡터 인덱스가 없는 DB(로컬 Mongo 등)거나 Atlas 장애
        raise PhotoSearchUnavailableError(str(exc)) from exc

    results = []
    for h in hits:
        post = posts.get(h["official_id"])
        if post is None or h["photo_url"] not in post.get("photo_links", []):
            continue
        results.append(
            {
                "official_id": post["_id"],
                "photo_url": h["photo_url"],
                "account": post["account"],
                "posted_at": post["posted_at"],
                "title": post["title"],
                "link": post["link"],
                # dotProduct 인덱스의 점수는 (1 + 코사인 유사도) / 2
                "similarity": round(2 * h["score"] - 1, 4),
            }
        )
        if len(results) >= limit:
            break
    return results
