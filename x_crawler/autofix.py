"""X 응답 형식 변경 자동 수정 — Claude Code(헤드리스)로 파서를 고치고 검증을 통과하면 PR을 만든다.

    x_crawler/.venv/bin/python -m x_crawler.autofix <이슈번호> [응답 원문 파일 ...]

alert.py가 형식 변경을 감지하면 이슈당 한 번 부른다. "사람이 판단하고 에이전트가 실행한다":
- 에이전트는 별도 git worktree(수정 브랜치)에서만 일하고, 파일 읽기·수정과 정해진 테스트
  명령만 쓸 수 있다. git·네트워크 명령은 막는다. 커밋·푸시·PR은 이 스크립트가 검증 뒤에 한다.
- 검증: 고칠 수 있는 파일 범위(파서·브라우저·테스트·문서) 밖을 건드렸거나, 민감해 보이는
  문자열이 있거나, 테스트가 실패하거나, 실제로 받은 응답 원문에서 트윗이 파싱되지 않으면 PR을
  만들지 않고 이슈에 이유만 남긴다.
- PR은 autofix_base(dev)로 연다. 머지와 운영 반영(main 푸시)은 사람이 한다.
"""

import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

from .tests.make_fixture import SECRET_RE

BASE_DIR = Path(__file__).resolve().parent
REPO = BASE_DIR.parent
PYTHON = BASE_DIR / ".venv" / "bin" / "python"
ALLOWED_PREFIXES = (
    "x_crawler/parser.py",
    "x_crawler/browser.py",
    "x_crawler/tests/",
    "docs/x_crawler/",
)
MAX_FILE_BYTES = 300 * 1024
EXTRA_SECRET_RE = re.compile(r"mongodb(?:\+srv)?://[^@\s/]+@|AKIA[0-9A-Z]{16}")
TIMEOUT_SEC = 40 * 60

PROMPT = """\
X(트위터) 크롤러가 방금 트윗을 하나도 파싱하지 못했습니다(GitHub 이슈 #{issue}). X가 응답 형식이나
전달 경로를 바꾼 것으로 보입니다. 이 저장소의 x_crawler를 새 형식에 맞게 고쳐 주세요.

참고 자료
- 지난번 형식 변경 대응 기록: docs/x_crawler/261218_크롤러_정책_변경.md (구조 비교표, 진단 순서)
- 이번에 받은 응답 원문(커밋 금지, x_crawler/data/는 git 대상이 아님): {dumps}
  파일 이름의 끝(_PageHTML 등)이 응답 종류입니다. PageHTML은 페이지 HTML(첫 페이지가 JS 문자열로
  박혀 옴, browser.extract_embedded_responses), 나머지는 GraphQL 응답 JSON입니다.
- 파서: x_crawler/parser.py, 응답 수집·HTML 추출: x_crawler/browser.py
- 회귀 테스트: x_crawler/tests/test_parser.py, 자료: x_crawler/tests/fixtures/

해야 할 일
1. 응답 원문에서 트윗 목록이 어디에 어떤 모양으로 있는지 확인하고, 이전 형식과 무엇이 달라졌는지
   정리합니다.
2. parser.py(필요하면 browser.py)를 고칩니다. 이전 형식도 계속 읽혀야 합니다(지우지 말고 대체 경로를
   추가). 본문·작성 시각·링크·미디어·답글 대상·타래(conversation_id)를 모두 확인하세요.
3. 새 형식 자료를 만듭니다: {python} -m x_crawler.tests.make_fixture <원문.json> \
x_crawler/tests/fixtures/timeline_<YYYY-MM>.json --keep 5
   페이지 HTML 원문은 자료로 만들지 마세요(세션 정보가 섞일 수 있음). HTML 경로가 바뀌었다면 테스트
   안에서 JSON으로 HTML을 합성하세요(test_first_page_embedded_in_html_is_extracted 참고).
4. test_parser.py에 새 형식 테스트를 추가하고 `{python} -m pytest -q x_crawler/tests`가 모두
   통과하게 합니다. 기존 테스트는 지우거나 약하게 바꾸지 마세요.
5. docs/x_crawler/에 오늘 날짜로 변경 기록(바뀐 점 표, 고친 내용)을 추가합니다.

지켜야 할 것
- 수정해도 되는 파일: x_crawler/parser.py, x_crawler/browser.py,
  x_crawler/tests/ 아래, docs/x_crawler/ 아래
- git 명령, 네트워크 요청, 패키지 설치는 하지 마세요. 커밋·PR은 검증 스크립트가 합니다.
- 쿠키·토큰·세션 값을 파일에 옮겨 적지 마세요.
- 마지막 답변은 PR 설명으로 그대로 쓰입니다: 원인, 바뀐 형식, 고친 내용, 테스트 결과를 한국어로
  짧게 정리하세요.
"""


def log(msg: str) -> None:
    print(f"[autofix] {msg}", flush=True)


def git(*args: str, cwd: Path = REPO) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def gh(*args: str, cwd: Path = REPO) -> str:
    return subprocess.run(
        ["gh", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def find_claude() -> str | None:
    """WSL(리눅스)용 claude CLI. Windows 쪽 CLI(/mnt/c/...)는 WSL 경로를 제대로 못 다뤄서
    쓰지 않는다."""
    path = shutil.which("claude")
    return path if path and not path.startswith("/mnt/") else None


def changed_files(worktree: Path) -> list[str]:
    out = git("status", "--porcelain", "--untracked-files=all", cwd=worktree)
    return [line[3:].strip() for line in out.splitlines() if line.strip()]


def check_changes(worktree: Path, files: list[str]) -> list[str]:
    """PR을 만들면 안 되는 이유 목록(비어 있으면 통과)."""
    problems = []
    for f in files:
        if not f.startswith(ALLOWED_PREFIXES):
            problems.append(f"허용 범위 밖 파일 수정: {f}")
            continue
        path = worktree / f
        if not path.is_file():
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            problems.append(f"파일이 너무 큼({path.stat().st_size // 1024}KB): {f}")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        found = SECRET_RE.search(text) or EXTRA_SECRET_RE.search(text)
        if found:
            problems.append(f"민감해 보이는 문자열({found.group(0)[:20]!r}): {f}")
    return problems


def parses_dumps(worktree: Path, dumps: list[Path]) -> int:
    """고친 파서로 실제 받은 응답 원문에서 트윗이 몇 개 나오는지(0이면 못 고친 것)."""
    code = (
        "import json, sys\n"
        "from x_crawler.browser import extract_embedded_responses\n"
        "from x_crawler.parser import parse_user_tweets\n"
        "n = 0\n"
        "for p in sys.argv[1:]:\n"
        "    raw = open(p, encoding='utf-8', errors='replace').read()\n"
        "    datas = extract_embedded_responses(raw) if raw.lstrip().startswith('<') "
        "else [json.loads(raw)]\n"
        "    n += sum(len(parse_user_tweets(d)) for d in datas)\n"
        "print(n)\n"
    )
    out = subprocess.run(
        [str(PYTHON), "-c", code, *map(str, dumps)],
        cwd=worktree,
        capture_output=True,
        text=True,
        check=False,
    )
    return int(out.stdout.strip() or 0) if out.returncode == 0 else 0


def run_tests(worktree: Path) -> tuple[bool, str]:
    out = subprocess.run(
        [str(PYTHON), "-m", "pytest", "-q", "x_crawler/tests"],
        cwd=worktree,
        capture_output=True,
        text=True,
        check=False,
    )
    tail = "\n".join((out.stdout + out.stderr).strip().splitlines()[-15:])
    return out.returncode == 0, tail


def report(issue: int, body: str) -> None:
    try:
        gh("issue", "comment", str(issue), "--body", body)
    except subprocess.CalledProcessError as exc:
        log(f"이슈 댓글 실패: {exc.stderr.strip()[:200]}")


def main(issue: int, dump_args: list[str]) -> int:
    cfg = (yaml.safe_load((BASE_DIR / "config.yaml").read_text(encoding="utf-8")) or {}).get(
        "automation", {}
    )
    base = cfg.get("autofix_base", "dev")
    dumps = [Path(d).resolve() for d in dump_args if Path(d).is_file()]
    claude = find_claude()
    if claude is None:
        report(
            issue,
            "자동 수정 생략: WSL에 claude CLI가 없습니다"
            "(`npm i -g @anthropic-ai/claude-code` 후 로그인).",
        )
        return 1
    if not dumps:
        report(
            issue,
            "자동 수정 생략: 저장된 응답 원문이 없어 무엇이 바뀌었는지 볼 수 없습니다. "
            "`--debug-dump`로 진단하세요.",
        )
        return 1

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    branch = f"crawler-fix/{stamp}"
    worktree = REPO.parent / f"mixxtopia-crawler-fix-{stamp}"
    log_dir = BASE_DIR / "data" / "autofix"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{stamp}.json"

    git("fetch", "origin", base)
    git("worktree", "add", "-b", branch, str(worktree), f"origin/{base}")
    # 응답 원문은 worktree의 data/(git 대상 아님)로 복사해서 에이전트가 작업 폴더 안에서 읽게 한다
    dump_dir = worktree / "x_crawler" / "data" / "debug"
    dump_dir.mkdir(parents=True, exist_ok=True)
    local_dumps = []
    for d in dumps:
        shutil.copy2(d, dump_dir / d.name)
        local_dumps.append(dump_dir / d.name)
    rel_dumps = ", ".join(str(p.relative_to(worktree)) for p in local_dumps)

    log(f"{branch}에서 Claude Code 실행")
    prompt = PROMPT.format(issue=issue, dumps=rel_dumps, python=PYTHON)
    try:
        result = subprocess.run(
            [
                claude,
                "-p",
                prompt,
                "--output-format",
                "json",
                "--max-turns",
                "60",
                "--permission-mode",
                "acceptEdits",
                "--allowedTools",
                "Read",
                "Edit",
                "Write",
                "Glob",
                "Grep",
                f"Bash({PYTHON} -m pytest:*)",
                f"Bash({PYTHON} -m x_crawler.tests.make_fixture:*)",
                "--disallowedTools",
                "Bash(git:*)",
                "Bash(curl:*)",
                "Bash(gh:*)",
                "WebFetch",
                "WebSearch",
            ],
            cwd=worktree,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SEC,
            check=False,
        )
    except subprocess.TimeoutExpired:
        report(issue, f"자동 수정 시간 초과({TIMEOUT_SEC // 60}분). 작업 폴더: `{worktree}`")
        return 1
    log_path.write_text(result.stdout or result.stderr, encoding="utf-8")
    try:
        summary = json.loads(result.stdout).get("result", "")
    except ValueError:
        summary = ""

    files = changed_files(worktree)
    files = [f for f in files if not f.startswith("x_crawler/data/")]
    problems = [] if files else ["에이전트가 아무 파일도 바꾸지 않음"]
    problems += check_changes(worktree, files)
    ok, test_tail = run_tests(worktree)
    if not ok:
        problems.append("테스트 실패:\n```\n" + test_tail + "\n```")
    parsed = parses_dumps(worktree, local_dumps)
    if parsed == 0:
        problems.append("고친 파서로도 받은 응답 원문에서 트윗이 0개")

    if problems:
        report(
            issue,
            "자동 수정 결과를 PR로 만들지 않았습니다.\n\n- "
            + "\n- ".join(problems)
            + f"\n\n작업 폴더(검토용): `{worktree}`, 브랜치 `{branch}`, 로그 `{log_path}`",
        )
        return 1

    git("add", "--", *files, cwd=worktree)
    message = (
        f"fix: X 응답 형식 변경 자동 대응 (#{issue})\n\n"
        f"- 받은 응답 원문에서 트윗 {parsed}개 파싱 확인, x_crawler 테스트 통과\n\n"
        f"- 변경 파일: {', '.join(files)}\n\n"
        f"fixes #{issue}\n\n"
        "Co-Authored-By: Claude <noreply@anthropic.com>\n"
    )
    git("commit", "-m", message, cwd=worktree)
    git("push", "-u", "origin", branch, cwd=worktree)
    body = (
        f"이슈 #{issue}에서 감지한 X 응답 형식 변경을 Claude Code가 자동으로 고친 PR입니다. "
        "**머지 전에 사람이 검토하세요.**\n\n"
        f"## 자동 검증\n- 수정 범위: {', '.join(files)}\n- 실제 응답 원문 파싱: 트윗 {parsed}개\n"
        f"- x_crawler 테스트:\n```\n{test_tail}\n```\n\n"
        f"## 에이전트 요약\n{summary or '(요약 없음)'}\n\n"
        f"🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"
    )
    url = gh(
        "pr",
        "create",
        "--base",
        base,
        "--head",
        branch,
        "--title",
        f"fix: X 응답 형식 변경 자동 대응 (#{issue})",
        "--body",
        body,
        cwd=worktree,
    )
    report(
        issue,
        f"자동 수정 PR을 만들었습니다: {url}\n검토 후 머지하고, 운영 반영은 평소대로 진행하세요.",
    )
    try:
        git(
            "worktree", "remove", "--force", str(worktree)
        )  # 복사해 둔 응답 원문(무시 대상)까지 정리
    except subprocess.CalledProcessError:
        log(f"작업 폴더 정리 실패(직접 지워도 됨): {worktree}")
    log(f"PR 생성: {url}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("사용법: python -m x_crawler.autofix <이슈번호> [응답 원문 파일 ...]")
    raise SystemExit(main(int(sys.argv[1]), sys.argv[2:]))
