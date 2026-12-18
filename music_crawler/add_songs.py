#!/usr/bin/env python3
"""새로 나온 곡만 music 컬렉션에 추가한다(기존 문서는 지우지 않음).

load_mongo.py는 컬렉션을 통째로 지우고 다시 넣어서 모든 곡의 _id가 바뀐다 — 추천
플레이리스트(song_ids)가 music._id를 참조하므로 운영 DB에서는 그 방식 대신 이 스크립트로
곡을 추가한다.

입력은 additions/*.json(곡 목록, 필드는 load_mongo.py와 동일). 각 곡은 멜론 곡 번호로,
멜론 번호가 없으면 (song, album)으로 기존 문서를 찾는다.
- 없으면 새 문서로 추가(album_cover는 album_cover.py 규칙으로 S3에 있을 때만 채움)
- 있으면 DB에서 비어 있는 필드만 파일 값으로 채운다(나중에 지니/벅스/플로/바이브 번호나
  재생시간을 파일에 채우고 다시 실행하면 그 값만 반영됨). 이미 값이 있는 필드는 안 건드린다.

사용법(music_crawler/ 안에서):
    python add_songs.py additions/xxx.json                            # 미리보기(로컬 테스트 Mongo)
    python add_songs.py additions/xxx.json --apply                    # 로컬 테스트 Mongo에 반영
    python add_songs.py additions/xxx.json --mongo-uri mongodb+srv://... [--apply]   # 운영
"""

import argparse
import json
from pathlib import Path
from uuid import uuid4

from pymongo import MongoClient

from album_cover import available_cover_url, iso_now

FIELDS = ["song", "album", "artist", "duration", "melon", "genie", "bugs", "flo", "vibe"]
LIMITS = {"song": 50, "album": 100, "artist": 50, "duration": 5}  # app/model/music.py
SITE_LIMIT = 16


def validate(s: dict) -> None:
    for f in ("song", "album", "artist"):
        if not s.get(f):
            raise SystemExit(f"{f}가 비어 있음: {s}")
    for f in FIELDS:
        v = s.get(f)
        limit = LIMITS.get(f, SITE_LIMIT)
        if v is not None and len(str(v)) > limit:
            raise SystemExit(f"{f}가 {limit}자를 넘음: {s}")


def main() -> None:
    ap = argparse.ArgumentParser(description="music 컬렉션에 새 곡 추가(기존 문서 유지)")
    ap.add_argument("file", type=Path, help="추가할 곡 목록 JSON")
    ap.add_argument("--mongo-uri", default="mongodb://localhost:27018", help="Mongo 접속 URI")
    ap.add_argument("--db", default="mixxtopia", help="DB 이름")
    ap.add_argument("--apply", action="store_true", help="실제로 반영(없으면 미리보기만)")
    args = ap.parse_args()

    songs = json.loads(args.file.read_text(encoding="utf-8"))
    for s in songs:
        validate(s)

    col = MongoClient(args.mongo_uri)[args.db]["music"]
    now = iso_now()
    inserts, updates = [], []
    for s in songs:
        if s.get("melon"):
            query = {"melon": s["melon"], "deleted_at": None}
        else:
            query = {"song": s["song"], "album": s["album"], "deleted_at": None}
        doc = col.find_one(query)
        if doc is None:
            inserts.append(
                {
                    "_id": str(uuid4()),
                    **{f: s.get(f) for f in FIELDS},
                    "album_cover": available_cover_url(s["album"]),
                    "created_at": now,
                    "created_by": "auto",
                    "updated_at": None,
                    "updated_by": None,
                    "deleted_at": None,
                    "deleted_by": None,
                }
            )
            continue
        fill = {f: s[f] for f in FIELDS if s.get(f) is not None and doc.get(f) is None}
        if doc.get("album_cover") is None and available_cover_url(doc["album"]):
            fill["album_cover"] = available_cover_url(doc["album"])
        if fill:
            updates.append((doc, fill))

    print(f"[추가] {len(inserts)}곡")
    for d in inserts:
        cover = "커버 있음" if d["album_cover"] else "커버 없음"
        print(f"  {d['album']} / {d['song']} / {d['artist']} (melon={d['melon']}, {cover})")
    print(f"[빈 필드 채움] {len(updates)}곡")
    for doc, fill in updates:
        print(f"  {doc['album']} / {doc['song']}: {sorted(fill)}")
    print(f"[변경 없음] {len(songs) - len(inserts) - len(updates)}곡")

    if not args.apply:
        print("\n미리보기만 했습니다. 반영하려면 --apply를 붙이세요.")
        return

    if inserts:
        col.insert_many(inserts)
    for doc, fill in updates:
        col.update_one({"_id": doc["_id"]}, {"$set": {**fill, "updated_at": now}})
    print(f"\n{len(inserts)}곡 추가, {len(updates)}곡 갱신 → {args.db}.music")


if __name__ == "__main__":
    main()
