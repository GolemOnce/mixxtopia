from datetime import datetime

from pydantic import BaseModel

from app.database import db
from app.model.official import OfficialAccount

# 공식 게시판 사진의 이미지 벡터. x_crawler/photo_index.py가 채우고 백엔드는 읽기만 한다.
# _id = "{official_id}:{사진 순번}". 공식 계정(X) 사진만 넣는다 — 유료 콘텐츠는 넣지 않는다.
photo_vectors_col = db["photo_vectors"]

# Atlas Vector Search 인덱스(terraform/atlas.tf) — embedding(512차원, dotProduct)
PHOTO_VECTOR_INDEX = "photo_vector_index"
PHOTO_VECTOR_DIM = 512
# 인덱서(photo_embed/embedder.py)와 Lambda가 같은 모델이어야 검색이 맞는다
PHOTO_EMBED_MODEL = "openclip/xlm-roberta-base-ViT-B-32/laion5b_s13b_b90k"


class PhotoVector(BaseModel):
    official_id: str
    idx: int
    photo_url: str
    account: OfficialAccount
    posted_at: datetime
    model: str
    embedding: bytes  # BSON binData vector(float32 × 512, 정규화됨)
    indexed_at: datetime
