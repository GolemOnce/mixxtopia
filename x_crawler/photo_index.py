"""사진으로 찾기 인덱서 — 공식 게시판(officials) 사진을 벡터로 바꿔 photo_vectors에 넣는다.

    python -m x_crawler.photo_index --dry-run     # 할 일만 출력(쓰기 없음)
    python -m x_crawler.photo_index               # 새 사진만 처리 + 지워진 글의 벡터 정리
    python -m x_crawler.photo_index --limit 50    # 일부만(처음 시험용)

- 대상은 공식 계정(X) 글의 사진뿐이다. 유료(버블·팬클럽) 콘텐츠는 이 컬렉션에 절대 넣지 않는다.
- 이미 같은 주소·같은 모델로 만든 벡터는 건너뛰므로 여러 번 돌려도 된다
  (scheduled_run.sh가 매번 부름).
- 모델(photo_embed/models/image_int8.onnx)이 없으면 아무것도 하지 않고 끝난다.
- 쓰는 DB는 x_crawler/.env의 MONGODB_URI(크롤러와 같은 곳)다.
"""

import argparse
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

from x_crawler import env

log = logging.getLogger("photo_index")

REPO = Path(__file__).resolve().parent.parent
MODEL_PATH = Path(
    os.environ.get("PHOTO_EMBED_MODEL_PATH", REPO / "photo_embed" / "models" / "image_int8.onnx")
)
BATCH = 16
DOWNLOAD_WORKERS = 8


def vector_id(official_id: str, idx: int) -> str:
    return f"{official_id}:{idx}"


def plan(posts: list[dict], existing: dict[str, tuple[str, str]], model: str) -> dict:
    """무엇을 새로 만들고 무엇을 지울지. existing = {_id: (photo_url, model)}"""
    todo, keep, skipped = [], set(), []
    for post in posts:
        for idx, url in enumerate(post.get("photo_links") or []):
            vid = vector_id(post["_id"], idx)
            if not url.startswith(("https://", "http://")):
                skipped.append((vid, url))  # 깨진 주소(예: "None/...")는 고쳐질 때까지 건너뜀
                continue
            keep.add(vid)
            if existing.get(vid) != (url, model):
                todo.append({"_id": vid, "post": post, "idx": idx, "url": url})
    stale = sorted(set(existing) - keep)
    return {"todo": todo, "stale": stale, "skipped": skipped}


def download(client: httpx.Client, url: str) -> bytes | None:
    try:
        r = client.get(url)
        r.raise_for_status()
        return r.content
    except httpx.HTTPError as exc:
        log.warning("내려받기 실패 %s: %s", url, exc)
        return None


def run(dry_run: bool, limit: int | None) -> int:
    from bson.binary import Binary, BinaryVectorDtype
    from pymongo import MongoClient, UpdateOne

    from photo_embed.embedder import MODEL_ID, ImageEmbedder, InvalidImageError, decode

    if not MODEL_PATH.exists():
        log.info("모델이 없어 건너뜀(%s) — python -m photo_embed.export_onnx", MODEL_PATH)
        return 0

    db = MongoClient(env.MONGODB_URI)[env.MONGODB_DB]
    posts = list(
        db.officials.find(
            {"deleted_at": None, "photo_links.0": {"$exists": True}},
            {"account": 1, "posted_at": 1, "photo_links": 1},
        ).sort("posted_at", -1)
    )
    existing = {
        d["_id"]: (d["photo_url"], d["model"])
        for d in db.photo_vectors.find({}, {"photo_url": 1, "model": 1})
    }
    p = plan(posts, existing, MODEL_ID)
    todo = p["todo"][:limit] if limit else p["todo"]
    log.info(
        "글 %d개 / 벡터 %d개 — 새로 만들 사진 %d장(이번 %d장), 지울 벡터 %d개, 깨진 주소 %d장",
        len(posts), len(existing), len(p["todo"]), len(todo), len(p["stale"]), len(p["skipped"]),
    )  # fmt: skip
    for vid, url in p["skipped"][:5]:
        log.info("  깨진 주소 %s %s", vid, url)
    if dry_run:
        return 0

    if p["stale"]:
        db.photo_vectors.delete_many({"_id": {"$in": p["stale"]}})

    embedder = ImageEmbedder(str(MODEL_PATH))
    done = failed = 0
    started = time.time()
    with (
        httpx.Client(timeout=30, follow_redirects=True) as client,
        ThreadPoolExecutor(DOWNLOAD_WORKERS) as pool,
    ):
        for start in range(0, len(todo), BATCH):
            chunk = todo[start : start + BATCH]
            images, ok = [], []
            for item, data in zip(
                chunk, pool.map(lambda t: download(client, t["url"]), chunk), strict=True
            ):
                if data is None:
                    failed += 1
                    continue
                try:
                    images.append(decode(data))
                    ok.append(item)
                except InvalidImageError:
                    log.warning("이미지로 읽을 수 없음 %s", item["url"])
                    failed += 1
            if not ok:
                continue
            vectors = embedder.embed_images(images)
            now = datetime.now(timezone.utc)
            db.photo_vectors.bulk_write(
                [
                    UpdateOne(
                        {"_id": item["_id"]},
                        {
                            "$set": {
                                "official_id": item["post"]["_id"],
                                "idx": item["idx"],
                                "photo_url": item["url"],
                                "account": item["post"]["account"],
                                "posted_at": item["post"]["posted_at"],
                                "model": MODEL_ID,
                                "embedding": Binary.from_vector(
                                    vec.tolist(), BinaryVectorDtype.FLOAT32
                                ),
                                "indexed_at": now,
                            }
                        },
                        upsert=True,
                    )
                    for item, vec in zip(ok, vectors, strict=True)
                ]
            )
            done += len(ok)
            log.info("  %d/%d장 (%.0f초)", done + failed, len(todo), time.time() - started)
    log.info("완료: 저장 %d장, 실패 %d장, 정리 %d개", done, failed, len(p["stale"]))
    return 1 if failed and not done else 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sys.exit(run(args.dry_run, args.limit))


if __name__ == "__main__":
    main()
