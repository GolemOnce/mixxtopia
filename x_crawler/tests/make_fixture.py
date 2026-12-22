"""X 응답 원문(data/debug/*.json)을 커밋해도 되는 테스트 자료로 줄인다.

    x_crawler/.venv/bin/python -m x_crawler.tests.make_fixture <원문.json> <출력.json> [--keep 6]

- 타임라인 항목은 앞에서 --keep개 트윗과 커서만 남긴다(고정 트윗 지시는 유지).
- 로그인한 크롤러 계정과 대상 계정의 관계 필드(팔로우·차단·뮤트 등)는 지운다.
- 쿠키·토큰처럼 보이는 문자열이 남아 있으면 저장하지 않고 멈춘다.
페이지 HTML 원문은 세션 정보가 섞일 수 있어 이 도구로도 다루지 않는다(테스트는 HTML을
JSON에서 합성한다).
"""

import argparse
import json
import re
import sys
from pathlib import Path

DROP_KEYS = {
    "relationship_perspectives",
    "relationship_counts",
    "perspective",
    "following",
    "followed_by",
    "is_following",
    "blocking",
    "blocked_by",
    "muting",
    "super_following",
    "super_followed_by",
    "super_follow_eligible",
    "can_dm",
    "can_media_tag",
    "notifications",
    "want_retweets",
}
SECRET_RE = re.compile(r"auth_token|\bct0\b|csrf|Bearer\s+[A-Za-z0-9%]{20,}|guest_id", re.I)


def scrub(obj):
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items() if k not in DROP_KEYS}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def trim_entries(obj, keep: int) -> None:
    """instructions 안의 entries를 트윗 keep개 + 커서로 줄인다(경로가 바뀌어도 재귀로 찾음)."""
    if isinstance(obj, dict):
        entries = obj.get("entries")
        if isinstance(entries, list):
            tweets = [
                e for e in entries if "cursor" not in str(e.get("entryId") or e.get("entry_id"))
            ]
            cursors = [e for e in entries if e not in tweets]
            obj["entries"] = tweets[:keep] + cursors
        for v in obj.values():
            trim_entries(v, keep)
    elif isinstance(obj, list):
        for v in obj:
            trim_entries(v, keep)


def make(src: Path, keep: int) -> dict:
    data = json.loads(src.read_text(encoding="utf-8"))
    trim_entries(data, keep)
    data = scrub(data)
    found = SECRET_RE.search(json.dumps(data, ensure_ascii=False))
    if found:
        raise SystemExit(f"민감해 보이는 문자열({found.group(0)!r})이 남아 있어 저장하지 않음")
    return data


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--keep", type=int, default=6)
    args = ap.parse_args()
    fixture = make(args.src, args.keep)
    args.out.write_text(json.dumps(fixture, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"저장: {args.out} ({args.out.stat().st_size // 1024}KB)", file=sys.stderr)
