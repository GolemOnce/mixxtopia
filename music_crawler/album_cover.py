#!/usr/bin/env python3
"""music 컬렉션의 album 값을 기준으로 album_cover에 CloudFront 커버 URL을 채운다.

커버 원본은 s3://mixxtopia-media/album_cover/에 수동으로 올려둔다. 파일명 규칙은
`{앨범명}_album_cover.jpg` — 앨범명은 music.album 값 그대로 쓰고 공백만 '_'로 바꾼다
(예: "Fe3O4: BREAK" → Fe3O4:_BREAK_album_cover.jpg). 한글 앨범명은 ENGLISH_TITLES의
영어 제목을 쓰고, S3에서 피해야 하는 문자(< > ? 등)는 뺀다. 새 커버는 이 규칙대로 올리고
(한글 앨범이면 ENGLISH_TITLES에 한 줄 추가) 다시 실행하면 된다.

S3에 커버가 없는 앨범은 CloudFront 확인에서 걸러져 album_cover를 건드리지 않는다.

버킷은 비공개(CloudFront OAC 전용, terraform/s3_cloudfront.tf)라서 S3 주소가 아니라
CloudFront 주소를 저장한다. 프론트(Playlist.tsx)는 이 값을 <img src>에 그대로 쓴다.

load_mongo.py는 music 컬렉션을 통째로 지우고 다시 넣기 때문에, 거기서도
available_cover_url()로 album_cover를 함께 채운다(재적재해도 커버가 날아가지 않게).

사용법(music_crawler/ 안에서):
    python album_cover.py                                   # 미리보기(로컬 테스트 Mongo)
    python album_cover.py --apply                           # 로컬 테스트 Mongo에 반영
    python album_cover.py --mongo-uri mongodb+srv://...           # 운영 미리보기
    python album_cover.py --mongo-uri mongodb+srv://... --apply   # 운영 반영
"""

import argparse
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from functools import cache
from urllib.parse import quote

from pymongo import MongoClient

# terraform output cloudfront_domain
CLOUDFRONT_BASE_URL = "https://d1glyumt99ytvb.cloudfront.net"
S3_PREFIX = "album_cover/"

# 한글 앨범명 → 파일명에 쓸 영어 제목(공식 영문명이 없으면 직역)
ENGLISH_TITLES: dict[str, str] = {
    "K팝 스타 시즌4 - 캐스팅 오디션 Part.1": "K-POP STAR Season4 - Casting Audition Part.1",
    "K팝 스타 시즌4 TOP10 Part.1": "K-POP STAR Season4 TOP10 Part.1",
    "K팝 스타 시즌4 TOP4 Part.1": "K-POP STAR Season4 TOP4 Part.1",
    "K팝 스타 시즌4 TOP6": "K-POP STAR Season4 TOP6",
    "K팝 스타 시즌6 TOP2": "K-POP STAR Season6 TOP2",
    "蜚蜚 (FEIFEI)": "FEIFEI",
    "개비의 매직하우스 OST x NMIXX": "Gabby's Dollhouse OST x NMIXX",
    "놀면 뭐하니? 윈터송 - 겨울에 부르고 싶은 노래 Part 1.": "Hangout with Yoo Winter Song Part 1",
    "놀면 뭐하니? 윈터송 - 겨울에 부르고 싶은 노래 Part 2.": "Hangout with Yoo Winter Song Part 2",
    "마루는 강쥐 X 해원 (NMIXX)": "Maru Is a Puppy X HAEWON (NMIXX)",
    "연애대전 OST": "Love to Hate You OST",
    "연애대전 OST Part 4": "Love to Hate You OST Part 4",
    "오렌지 마말레이드 OST": "Orange Marmalade OST",
    "오렌지 마말레이드 OST Part.3": "Orange Marmalade OST Part.3",
    "오렌지 마말레이드 OST Part.7": "Orange Marmalade OST Part.7",
    "오렌지 마말레이드 OST 시즌1": "Orange Marmalade OST Season1",
    "월드 오브 스트릿 우먼 파이터(WSWF) Original Vol.2 (계급미션)": (
        "World of Street Woman Fighter(WSWF) Original Vol.2 (Class Mission)"
    ),
    "제4차 사랑혁명 OST Part.1": "LOVE.exe OST Part.1",
    "제4차 사랑혁명 Original Sound Track Final": "LOVE.exe Original Sound Track Final",
    "지금 이대로만": "Always",
    "취한다 취해 그루비 힙합 반주 Vol.11": "Groovy Hiphop Instrumental Vol.11",
}

# S3 객체 키에 쓰지 말라고 권장되는 문자
_S3_AVOID = re.compile(r'[<>?#%{}^`\[\]|\\"~]')


def cover_filename(album: str) -> str:
    title = _S3_AVOID.sub("", ENGLISH_TITLES.get(album, album)).strip()
    return re.sub(r" +", "_", title) + "_album_cover.jpg"


def cover_url(album: str) -> str:
    """규칙대로 만든 커버 URL(실제로 있는지는 확인 안 함). ' , : ( ) 등은 URL 인코딩."""

    return f"{CLOUDFRONT_BASE_URL}/{quote(S3_PREFIX + cover_filename(album))}"


@cache
def available_cover_url(album: str) -> str | None:
    """CloudFront에서 실제로 받을 수 있을 때만 커버 URL, 아니면 None."""

    url = cover_url(album)
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return url if res.status == 200 else None
    except urllib.error.URLError:
        return None


def iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def main() -> None:
    ap = argparse.ArgumentParser(description="music.album 기준으로 album_cover URL 채우기")
    ap.add_argument("--mongo-uri", default="mongodb://localhost:27018", help="Mongo 접속 URI")
    ap.add_argument("--db", default="mixxtopia", help="DB 이름")
    ap.add_argument("--apply", action="store_true", help="실제로 반영(없으면 미리보기만)")
    args = ap.parse_args()

    col = MongoClient(args.mongo_uri)[args.db]["music"]
    albums = {
        r["_id"]: r["n"]
        for r in col.aggregate(
            [{"$match": {"deleted_at": None}}, {"$group": {"_id": "$album", "n": {"$sum": 1}}}]
        )
    }

    matched = sorted(a for a in albums if available_cover_url(a))
    unmatched = sorted(a for a in albums if not available_cover_url(a))

    print(f"[커버 있음] {len(matched)}개 앨범, {sum(albums[a] for a in matched)}곡")
    for a in matched:
        print(f"  {a} ({albums[a]}곡) → {cover_filename(a)}")
    unmatched_songs = sum(albums[a] for a in unmatched)
    print(f"[S3에 커버 없음 — 그대로 둠] {len(unmatched)}개 앨범, {unmatched_songs}곡")
    for a in unmatched:
        print(f"  {a} ({albums[a]}곡) — 올릴 파일명: {cover_filename(a)}")

    if not args.apply:
        print("\n미리보기만 했습니다. 반영하려면 --apply를 붙이세요.")
        return

    now = iso_now()
    modified = 0
    for a in matched:
        url = available_cover_url(a)
        result = col.update_many(
            {"album": a, "deleted_at": None, "album_cover": {"$ne": url}},
            {"$set": {"album_cover": url, "updated_at": now}},
        )
        modified += result.modified_count
    print(f"\n{modified}곡의 album_cover를 갱신했습니다 → {args.db}.music")


if __name__ == "__main__":
    main()
