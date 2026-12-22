"""정기 실행 뒤 data/health.json을 보고 GitHub 이슈로 알리고, 형식 변경이면 자동 수정을 시작한다.

    x_crawler/.venv/bin/python -m x_crawler.alert            # scheduled_run.sh가 크롤러 다음에 부름
    x_crawler/.venv/bin/python -m x_crawler.alert --dry-run  # 이슈/PR 없이 무엇을 할지만 출력

- 문제 종류(형식 변경·세션 만료·차단·오류)마다 열린 이슈를 하나만 둔다(라벨 crawler-alert).
  같은 문제가 이어지면 remind_hours 간격으로만 댓글을 단다(매시간 알림 방지).
- 정상 수집이 다시 확인되면 세션·차단·오류 이슈는 댓글을 남기고 닫는다. 형식 변경 이슈는
  수정 커밋의 `fixes #번호`가 main에 반영될 때 닫히게 둔다.
- 형식 변경이면 autofix.py로 수정 브랜치와 PR을 만든다(이슈당 한 번). 머지는 사람이 한다.
- 이슈 본문엔 응답 이름·개수·크기 같은 요약만 넣는다. 응답 원문·쿠키·DB 주소는 넣지 않는다.
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import health

BASE_DIR = Path(__file__).resolve().parent
HEALTH_PATH = BASE_DIR / "data" / "health.json"
STATE_PATH = BASE_DIR / "data" / "alert_state.json"
LABEL = "crawler-alert"
KST = timezone(timedelta(hours=9))

TITLES = {
    "format_changed": "[크롤러] X 응답 형식 변경 감지",
    "session_expired": "[크롤러] X 로그인 세션 만료",
    "blocked": "[크롤러] X 접속 거부",
    "error": "[크롤러] 실행 오류",
}
NEXT_STEPS = {
    "format_changed": (
        "페이지는 열렸지만 트윗을 하나도 파싱하지 못했습니다. X가 응답 형식이나 전달 경로를 "
        "바꾼 것으로 보입니다. 자동 수정이 켜져 있으면 수정 PR을 만듭니다. 직접 고칠 때는 "
        "`docs/x_crawler/` 문서의 진단 순서(`--debug-dump`)를 따르세요."
    ),
    "session_expired": (
        "로그인 세션이 만료됐습니다. `import_cookies.py`(브라우저 쿠키) 또는 "
        "`save_session.py`로 세션을 다시 만드세요. 자동 수정 대상이 아닙니다."
    ),
    "blocked": (
        "X가 프로필 페이지를 거부했습니다(403 등). 브라우저로 계정 상태를 확인하고, "
        "반복 시도는 제한을 길게 만들 수 있으니 잠시 기다리세요."
    ),
    "error": "크롤러 실행 중 예외가 났습니다. 메시지와 로그(`x_crawler/data/logs/`)를 확인하세요.",
}
RECOVERY_CLOSES = {"session_expired", "blocked", "error"}


class GitHub:
    """gh CLI 래퍼. 테스트에선 가짜로 바꾼다."""

    def run(self, *args: str) -> str:
        out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True)
        return out.stdout.strip()

    def open_issues(self) -> list[dict]:
        out = self.run(
            "issue", "list", "--label", LABEL, "--state", "open", "--json", "number,title"
        )
        return json.loads(out or "[]")

    def ensure_label(self) -> None:
        self.run(
            "label",
            "create",
            LABEL,
            "--color",
            "D93F0B",
            "--force",
            "--description",
            "X 크롤러 자동 감지",
        )

    def create_issue(self, title: str, body: str) -> int:
        url = self.run("issue", "create", "--title", title, "--label", LABEL, "--body", body)
        return int(url.rstrip("/").rsplit("/", 1)[-1])

    def comment(self, number: int, body: str) -> None:
        self.run("issue", "comment", str(number), "--body", body)

    def close(self, number: int, body: str) -> None:
        self.run("issue", "close", str(number), "--comment", body)


def _kst(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(KST).strftime("%Y-%m-%d %H:%M KST")


def render(report: dict) -> str:
    lines = [
        f"**상태: `{report['status']}`** · 실행 {_kst(report['started_at'])}",
        "",
        NEXT_STEPS.get(report["status"], ""),
        "",
        "| 계정 | 상태 | 파싱 | 새 글 | 저장 | 받은 응답(이름×개수, 최대 크기, 파싱) |",
        "|---|---|---|---|---|---|",
    ]
    for acc in report["accounts"]:
        ops = sorted(acc["ops"].items(), key=lambda kv: -kv[1]["max_bytes"])[:6]
        op_text = ", ".join(
            f"{op}×{o['responses']} {o['max_bytes'] // 1024}KB 파싱{o['parsed']}" for op, o in ops
        )
        counts = acc.get("counts") or {}
        lines.append(
            f"| {acc['username']} | `{acc['status']}` | {acc['parsed']} | {acc['collected']} "
            f"| {counts.get('saved', '-')} | {op_text or '-'} |"
        )
    for acc in report["accounts"]:
        for w in acc.get("warnings", []):
            lines.append(f"- ⚠️ {acc['username']}: {w}")
        if acc.get("message"):
            lines.append(f"- {acc['username']} 메시지: `{health.redact(acc['message'])}`")
        if acc.get("debug_files"):
            names = ", ".join(Path(f).name for f in acc["debug_files"])
            lines.append(f"- {acc['username']} 응답 원문(로컬 `x_crawler/data/debug/`): {names}")
    lines += ["", "<sub>x_crawler/alert.py가 자동으로 작성했습니다.</sub>"]
    return "\n".join(lines)


def _load_json(path: Path, default: dict) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def decide(report: dict, open_issues: list[dict], state: dict, now: datetime, cfg: dict) -> list:
    """할 일 목록을 만든다(부수효과 없음 — 테스트 대상).
    항목: ("create", status, title, body) | ("comment", number, body) | ("close", number, body)
          | ("autofix", number_or_status)"""
    actions: list = []
    status = report["status"]
    by_title = {i["title"]: i["number"] for i in open_issues}
    remind = timedelta(hours=cfg.get("remind_hours", 12))

    if status in TITLES:
        title = TITLES[status]
        number = by_title.get(title)
        last = state.get("last_comment", {}).get(str(number)) if number else None
        if number is None:
            actions.append(("create", status, title, render(report)))
        elif last is None or now - datetime.fromisoformat(last) >= remind:
            actions.append(("comment", number, "같은 문제가 계속됩니다.\n\n" + render(report)))
        if status == "format_changed" and cfg.get("autofix", False):
            key = str(number) if number else "new"
            if key not in state.get("autofix", {}):
                actions.append(("autofix", number))
    elif status == "ok":
        for title, number in by_title.items():
            if title in (TITLES[s] for s in RECOVERY_CLOSES):
                actions.append(("close", number, "정상 수집이 다시 확인되어 닫습니다."))
            elif title == TITLES["format_changed"]:
                if not state.get("recovered", {}).get(str(number)):
                    actions.append(
                        (
                            "comment",
                            number,
                            "정상 수집이 다시 확인됐습니다. 수정이 main에 "
                            "반영되면(`fixes #번호`) 이 이슈가 닫힙니다.",
                        )
                    )
    return actions


def main(dry_run: bool = False) -> None:
    cfg = (yaml.safe_load((BASE_DIR / "config.yaml").read_text(encoding="utf-8")) or {}).get(
        "automation", {}
    )
    report = _load_json(HEALTH_PATH, {})
    if not report:
        print("health.json이 없어 할 일 없음")
        return
    if not cfg.get("github_alerts", True):
        print(f"상태 {report['status']} — GitHub 알림 꺼짐(config.yaml automation.github_alerts)")
        return

    gh = GitHub()
    state = _load_json(STATE_PATH, {"last_comment": {}, "autofix": {}, "recovered": {}})
    now = datetime.now(timezone.utc)
    actions = decide(report, gh.open_issues(), state, now, cfg)
    print(f"상태 {report['status']} → 할 일 {[a[0] for a in actions] or '없음'}")
    if dry_run:
        for a in actions:
            print(" ", a[:2])
        return

    created: int | None = None
    for action in actions:
        kind = action[0]
        if kind == "create":
            gh.ensure_label()
            created = gh.create_issue(action[2], action[3])
            state["last_comment"][str(created)] = now.isoformat()
            print(f"이슈 생성 #{created}")
        elif kind == "comment":
            gh.comment(action[1], action[2])
            state["last_comment"][str(action[1])] = now.isoformat()
            if report["status"] == "ok":
                state["recovered"][str(action[1])] = now.isoformat()
        elif kind == "close":
            gh.close(action[1], action[2])
        elif kind == "autofix":
            number = action[1] or created
            if number is None:
                continue
            state["autofix"][str(number)] = now.isoformat()
            health.write(STATE_PATH, state)  # 자동 수정이 오래 걸려도 중복 실행 안 되게 먼저 기록
            files = [f for a in report["accounts"] for f in a.get("debug_files", [])]
            cmd = [sys.executable, "-m", "x_crawler.autofix", str(number), *files]
            print("자동 수정 시작:", " ".join(cmd[2:4]))
            subprocess.run(cmd, cwd=BASE_DIR.parent, check=False)
    health.write(STATE_PATH, state)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    main(ap.parse_args().dry_run)
