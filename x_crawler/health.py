"""크롤러 실행 결과 판정과 data/health.json 기록.

계정마다 실행 결과(outcome)와 crawl_account의 report를 받아 상태를 정한다. 이 판정을
alert.py(GitHub 이슈·자동 수정)와 MCP 서버(crawler_status)가 같이 쓴다.

상태(심각한 순):
- format_changed: 페이지는 열렸는데 이 계정 트윗을 하나도 파싱하지 못함. 공식 계정은 첫
  페이지에 항상 글이 있으므로 "새 글 없음"이 아니라 X 응답 형식이나 전달 경로가 바뀐 것
- session_expired: 로그인 세션 만료(사람이 세션을 다시 만들어야 함)
- blocked: X가 페이지를 거부(403 등)
- error: 그 밖의 예외(운영 DB·S3 연결 실패 등)
- rate_limited: 요청 제한(대개 다음 실행에서 풀림)
- ok: 정상(새 글이 없어도 파싱이 됐으면 정상)
- skipped: 앞 계정에서 멈춰 이번엔 실행 안 함
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

SEVERITY = [
    "ok",
    "skipped",
    "rate_limited",
    "error",
    "blocked",
    "session_expired",
    "format_changed",
]
_SECRET_SUBS = [
    (re.compile(r"(mongodb(?:\+srv)?://)[^@\s/]+@"), r"\1***@"),
    (re.compile(r"\b(auth_token|ct0|twid)=[^;\s]+", re.I), r"\1=***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9%._-]{20,}", re.I), r"\1***"),
]


def redact(text: str) -> str:
    """이슈 본문에 들어갈 문자열에서 DB 계정·쿠키·토큰을 가린다."""
    for pattern, repl in _SECRET_SUBS:
        text = pattern.sub(repl, text)
    return text


def classify(outcome: str, report: dict) -> str:
    if outcome != "ok":
        return outcome
    if report.get("parsed", 0) == 0:
        return "format_changed"
    return "ok"


def warnings(report: dict) -> list[str]:
    out = []
    renamed = report.get("unknown_ops_with_tweets") or []
    if renamed:
        out.append(
            "등록 안 된 오퍼레이션에서 트윗이 왔음(이름 변경 의심): "
            + ", ".join(renamed)
            + " — browser.py OPERATION_NAMES에 추가 권장"
        )
    return out


def account_result(
    username: str, outcome: str, report: dict, counts: dict | None = None, message: str = ""
) -> dict:
    return {
        "username": username,
        "status": classify(outcome, report),
        "message": redact(message)[:500],
        "counts": counts or {},
        "parsed": report.get("parsed", 0),
        "collected": report.get("collected", 0),
        "ops": report.get("ops", {}),
        "warnings": warnings(report),
        "debug_files": report.get("debug_files", []),
    }


def overall(accounts: list[dict]) -> str:
    if not accounts:
        return "ok"
    return max((a["status"] for a in accounts), key=SEVERITY.index)


def build(started_at: datetime, accounts: list[dict]) -> dict:
    return {
        "started_at": started_at.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": overall(accounts),
        "accounts": accounts,
    }


def write(path: Path, health: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
