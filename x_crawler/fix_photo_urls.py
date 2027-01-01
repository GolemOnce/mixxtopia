"""깨진 미디어 주소("None/mixxtopia-media/<key>") 고치기 — S3_PUBLIC_BASE_URL을 비운 채 실제 AWS로
크롤링했던 글(2026-12-06~)의 사진·영상 주소를 CloudFront 주소로 바꾼다.

실행(레포 루트에서). 기본은 미리보기, --apply를 붙여야 실제로 고친다:
    python -m x_crawler.fix_photo_urls
    python -m x_crawler.fix_photo_urls --apply

- x_crawler/.env의 S3_PUBLIC_BASE_URL(https://<cloudfront 도메인>)이 있어야 한다.
- 새 주소를 하나씩 HEAD로 확인해서, 파일이 실제로 있는 글만 고친다(하나라도 없으면 그 글은 건너뜀).
- 파일은 이미 S3에 올라가 있고 DB의 주소만 잘못 만들어졌던 것이라 S3는 건드리지 않는다.
"""

import argparse
import asyncio
from datetime import datetime, timezone

import httpx

from x_crawler import env, mongo_sync
from x_crawler.s3_upload import check_public_base_url

BROKEN_PREFIX = f"None/{env.S3_BUCKET}/"
FIELDS = ("photo_links", "video_links")


def fixed_url(url: str) -> str:
    return (
        f"{env.S3_PUBLIC_BASE_URL}/{url[len(BROKEN_PREFIX) :]}"
        if url.startswith(BROKEN_PREFIX)
        else url
    )


async def run(apply: bool) -> None:
    check_public_base_url()
    col = mongo_sync._officials_col()
    query = {"$or": [{f: {"$regex": "^None/"}} for f in FIELDS]}
    docs = (
        await col.find(query, {"posted_at": 1, "account": 1, **{f: 1 for f in FIELDS}})
        .sort("posted_at", -1)
        .to_list(length=None)
    )
    base = env.S3_PUBLIC_BASE_URL
    print(f"대상 DB: {env.MONGODB_DB} | 깨진 주소가 있는 글 {len(docs)}개 → {base}/...\n")

    fixed = skipped = urls = 0
    async with httpx.AsyncClient(timeout=20) as client:
        for doc in docs:
            new = {f: [fixed_url(u) for u in doc.get(f) or []] for f in FIELDS}
            changed = [
                (o, n)
                for f in FIELDS
                for o, n in zip(doc.get(f) or [], new[f], strict=True)
                if o != n
            ]
            missing = []
            for _, n in changed:
                r = await client.head(n)
                if r.status_code != 200:
                    missing.append(f"{r.status_code} {n}")
            head = f"{doc['posted_at']} {doc['account']} {doc['_id']} ({len(changed)}개)"
            if missing or any(u.startswith("None/") for f in FIELDS for u in new[f]):
                skipped += 1
                print(
                    f"[건너뜀] {head}\n         "
                    + "\n         ".join(missing or ["다른 형식의 깨진 주소"])
                )
                continue
            fixed += 1
            urls += len(changed)
            print(f"[수정]   {head}\n         {changed[0][0]} → {changed[0][1]}")
            if apply:
                await col.update_one(
                    {"_id": doc["_id"]},
                    {
                        "$set": {
                            **new,
                            # updated_by는 관리자 UUID만 받는 필드라 비워 둔다
                            "updated_at": mongo_sync._iso(datetime.now(timezone.utc)),
                        }
                    },
                )

    action = "수정함" if apply else "수정 예정(미리보기 — 반영하려면 --apply)"
    print(f"\n{action}: 글 {fixed}개(주소 {urls}개) / 건너뜀: {skipped}개")


def main() -> None:
    ap = argparse.ArgumentParser(
        description='깨진 미디어 주소("None/...")를 CloudFront 주소로 고침'
    )
    ap.add_argument("--apply", action="store_true", help="실제로 DB를 고침(없으면 미리보기)")
    asyncio.run(run(ap.parse_args().apply))


if __name__ == "__main__":
    main()
