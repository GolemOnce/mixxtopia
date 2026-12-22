"""자동화(health 판정, alert 결정, watch 요청 처리, autofix 검증) 테스트 — 네트워크·gh 없이."""

from datetime import datetime, timedelta, timezone

from x_crawler import alert, autofix, health, watch

NOW = datetime(2026, 12, 22, 3, 0, tzinfo=timezone.utc)
CFG = {"remind_hours": 12, "autofix": True}


def acc(username, outcome, parsed=5, message=""):
    report = {
        "parsed": parsed,
        "collected": 1,
        "ops": {"PageHTML": {"responses": 1, "max_bytes": 2048, "parsed": parsed}},
    }
    return health.account_result(username, outcome, report, {"saved": 1}, message)


def run(*accounts):
    return health.build(NOW, list(accounts))


# ---------- health ----------


def test_parsed_zero_means_format_changed_not_no_new_tweets():
    assert health.classify("ok", {"parsed": 0}) == "format_changed"
    assert health.classify("ok", {"parsed": 3, "collected": 0}) == "ok"  # 새 글이 없을 뿐
    assert health.classify("session_expired", {}) == "session_expired"


def test_overall_takes_most_severe():
    report = run(acc("A", "ok"), acc("B", "ok", parsed=0), acc("C", "rate_limited"))
    assert report["status"] == "format_changed"
    assert run(acc("A", "ok"), acc("B", "skipped"))["status"] == "skipped"


def test_messages_are_redacted():
    a = acc("A", "error", message="mongodb+srv://u:p@x.mongodb.net auth_token=abc")
    assert "u:p" not in a["message"] and "abc" not in a["message"]


# ---------- alert ----------


def test_new_problem_creates_issue_and_autofix():
    actions = alert.decide(run(acc("A", "ok", parsed=0)), [], {}, NOW, CFG)
    assert [a[0] for a in actions] == ["create", "autofix"]
    assert actions[0][2] == alert.TITLES["format_changed"]
    assert "파싱" in actions[0][3]


def test_same_problem_comments_only_after_remind_interval():
    issues = [{"number": 7, "title": alert.TITLES["session_expired"]}]
    report = run(acc("A", "session_expired"))
    recent = {"last_comment": {"7": (NOW - timedelta(hours=1)).isoformat()}}
    assert alert.decide(report, issues, recent, NOW, CFG) == []
    old = {"last_comment": {"7": (NOW - timedelta(hours=13)).isoformat()}}
    assert [a[0] for a in alert.decide(report, issues, old, NOW, CFG)] == ["comment"]


def test_autofix_runs_once_per_issue():
    issues = [{"number": 9, "title": alert.TITLES["format_changed"]}]
    state = {"last_comment": {"9": NOW.isoformat()}, "autofix": {"9": NOW.isoformat()}}
    assert alert.decide(run(acc("A", "ok", parsed=0)), issues, state, NOW, CFG) == []


def test_session_problem_never_autofixes():
    kinds = [a[0] for a in alert.decide(run(acc("A", "session_expired")), [], {}, NOW, CFG)]
    assert kinds == ["create"]


def test_recovery_closes_session_issue_but_leaves_format_issue_to_fix_commit():
    issues = [
        {"number": 3, "title": alert.TITLES["session_expired"]},
        {"number": 4, "title": alert.TITLES["format_changed"]},
    ]
    actions = alert.decide(run(acc("A", "ok")), issues, {}, NOW, CFG)
    assert ("close", 3) == actions[0][:2]
    assert ("comment", 4) == actions[1][:2]
    # 정상 확인 댓글은 한 번만
    assert alert.decide(run(acc("A", "ok")), issues[1:], {"recovered": {"4": "x"}}, NOW, CFG) == []


def test_rate_limit_alone_is_not_alerted():
    assert alert.decide(run(acc("A", "rate_limited")), [], {}, NOW, CFG) == []


# ---------- watch ----------

USERNAMES = {"nmixx_official": "NMIXX_official", "we_nmixx": "WE_NMIXX"}


def test_crawl_args_single_account_or_all():
    assert watch.crawl_args(["we_nmixx"], USERNAMES) == ["--account", "WE_NMIXX"]
    assert watch.crawl_args(["we_nmixx", "we_nmixx"], USERNAMES) == ["--account", "WE_NMIXX"]
    assert watch.crawl_args(["all"], USERNAMES) == []
    assert watch.crawl_args(["we_nmixx", "nmixx_official"], USERNAMES) == []
    assert watch.crawl_args(["unknown"], USERNAMES) == []


def test_claim_without_token_does_not_call_server(monkeypatch):
    monkeypatch.setattr(watch.env, "CRAWLER_CLAIM_TOKEN", "")

    class Boom:
        def post(self, *a, **k):
            raise AssertionError("호출되면 안 됨")

    assert watch.claim(Boom()) == []


# ---------- autofix ----------


def test_autofix_rejects_files_outside_scope_and_secrets(tmp_path):
    (tmp_path / "x_crawler" / "tests").mkdir(parents=True)
    (tmp_path / "x_crawler" / "parser.py").write_text("ok = 1\n")
    (tmp_path / "x_crawler" / "tests" / "leak.json").write_text('{"cookie": "auth_token=abc"}')
    (tmp_path / "back-end").mkdir()
    (tmp_path / "back-end" / "x.py").write_text("")
    problems = autofix.check_changes(
        tmp_path, ["x_crawler/parser.py", "x_crawler/tests/leak.json", "back-end/x.py"]
    )
    assert any("허용 범위 밖" in p and "back-end/x.py" in p for p in problems)
    assert any("민감" in p and "leak.json" in p for p in problems)
    assert not any("parser.py" in p for p in problems)


def test_autofix_ignores_windows_claude(monkeypatch):
    monkeypatch.setattr(
        autofix.shutil, "which", lambda _: "/mnt/c/Users/x/AppData/Roaming/npm/claude"
    )
    assert autofix.find_claude() is None
    monkeypatch.setattr(
        autofix.shutil, "which", lambda _: "/home/x/.nvm/versions/node/v22/bin/claude"
    )
    assert autofix.find_claude().endswith("/claude")


# ---------- main.run → health.json ----------


def test_startup_failure_is_recorded_for_every_account(monkeypatch):
    import asyncio

    import pytest

    from x_crawler import main as crawler_main

    written = {}

    def boom():
        raise RuntimeError("S3 연결 실패 mongodb+srv://u:p@h")

    monkeypatch.setattr(crawler_main.s3_upload, "ensure_bucket", boom)
    monkeypatch.setattr(crawler_main.health, "write", lambda path, report: written.update(report))
    with pytest.raises(RuntimeError):
        asyncio.run(crawler_main.run(None))
    assert written["status"] == "error"
    assert {a["username"] for a in written["accounts"]} == {"NMIXX_official", "WE_NMIXX"}
    assert all("u:p" not in a["message"] for a in written["accounts"])
