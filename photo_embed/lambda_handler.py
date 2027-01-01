"""사진으로 찾기 — 사용자가 올린 사진을 벡터로 바꾸는 Lambda.

입력  {"image_b64": "<base64 이미지>"}
출력  {"model": ..., "dim": 512, "embedding": [...]}
      또는 {"error": "bad_request|too_large|invalid_image"}

사진은 메모리에서 벡터로 바꾼 뒤 버린다(저장·로그 없음).
호출은 백엔드(EC2 인스턴스 역할)만 할 수 있다.
"""

import base64
import binascii
import os
from pathlib import Path

from photo_embed.embedder import DIM, MODEL_ID, ImageEmbedder, InvalidImageError

# 동기 호출 요청 한도(6MB)에서 base64로 늘어나는 몫을 빼고 남는 크기
MAX_BYTES = 4_000_000
MODEL_PATH = os.environ.get("MODEL_PATH") or str(
    Path(os.environ.get("LAMBDA_TASK_ROOT", Path(__file__).resolve().parent.parent))
    / "models"
    / "image_int8.onnx"
)

_embedder: ImageEmbedder | None = None


def get_embedder() -> ImageEmbedder:
    # 콜드 스타트에 한 번만 모델을 올리고, 같은 실행 환경의 다음 호출에서 재사용한다
    global _embedder
    if _embedder is None:
        _embedder = ImageEmbedder(MODEL_PATH)
    return _embedder


def handler(event, context=None) -> dict:
    data_b64 = event.get("image_b64") if isinstance(event, dict) else None
    if not isinstance(data_b64, str) or not data_b64:
        return {"error": "bad_request"}
    if len(data_b64) > MAX_BYTES * 4 // 3 + 4:
        return {"error": "too_large"}
    try:
        data = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError):
        return {"error": "bad_request"}
    if len(data) > MAX_BYTES:
        return {"error": "too_large"}
    try:
        vec = get_embedder().embed_bytes(data)
    except InvalidImageError:
        return {"error": "invalid_image"}
    return {"model": MODEL_ID, "dim": DIM, "embedding": [round(float(x), 6) for x in vec]}
