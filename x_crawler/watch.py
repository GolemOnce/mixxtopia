"""크롤러 감시 프로그램 — 휴대폰 알림으로 들어온 실행 요청과 보조 주기에 맞춰 크롤러를 돌린다.

    x_crawler/.venv/bin/python -m x_crawler.watch          # Windows 로그인 시 작업 스케줄러가 띄움
    x_crawler/.venv/bin/python -m x_crawler.watch --once   # 요청 확인 한 번만(점검용)

흐름(docs/x_crawler/크롤러_자동화.md):
1. 휴대폰(MacroDroid)이 X의 NMIXX_official·WE_NMIXX 새 글 알림을 받으면
   POST https://mixxtopia.site/api/crawler-triggers 로 실행 요청을 남긴다.
2. 이 프로그램이 trigger_poll_sec마다 /api/crawler-triggers/claim 으로 요청을 가져간다.
   PC는 바깥으로 요청만 보내므로 포트를 열 필요가 없다.
3. 요청이 있으면 trigger_delay_sec 기다렸다가(몰려온 알림을 합침) scheduled_run.sh를 실행한다.
4. 요청이 없어도 마지막 실행 뒤 fallback_hours가 지나면 한 번 실행한다(알림을 놓친 경우,
   형식 변경 감지).
"""

import argparse
import fcntl
import json
import logging
import subprocess
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx
import yaml

from . import env

BASE_DIR = Path(__file__).resolve().parent
DATA = BASE_DIR / "data"
HEALTH_PATH = DATA / "health.json"
log = logging.getLogger("watch")


def load_cfg() -> tuple[dict, dict[str, str]]:
    cfg = yaml.safe_load((BASE_DIR / "config.yaml").read_text(encoding="utf-8"))
    # 서버 요청엔 official_account(nmixx_official)가 오고, 크롤러는 X 계정명(NMIXX_official)을 쓴다
    usernames = {a["official_account"]: a["username"] for a in cfg["accounts"]}
    return cfg.get("automation", {}), usernames


def claim(client: httpx.Client) -> list[str]:
    """서버에 쌓인 실행 요청을 가져온다(가져가면 서버에서 지워짐). 실패하면 빈 목록."""
    if not env.CRAWLER_CLAIM_TOKEN:
        return []
    try:
        resp = client.post(
            f"{env.SITE_URL}/api/crawler-triggers/claim",
            headers={"X-Claim-Token": env.CRAWLER_CLAIM_TOKEN},
        )
    except httpx.HTTPError as exc:
        log.warning("실행 요청 확인 실패: %s", type(exc).__name__)
        return []
    if resp.status_code != 200:
        log.warning("실행 요청 확인 실패: HTTP %s", resp.status_code)
        return []
    data = resp.json()
    if data["accounts"]:
        log.info("실행 요청 %s (처음 요청 %s)", data["accounts"], data.get("requested_at"))
    return data["accounts"]


def last_run_at() -> float:
    try:
        finished = json.loads(HEALTH_PATH.read_text(encoding="utf-8"))["finished_at"]
        return datetime.fromisoformat(finished).timestamp()
    except (FileNotFoundError, KeyError, ValueError):
        return 0.0


def crawl_args(requested: list[str], usernames: dict[str, str]) -> list[str]:
    """요청이 한 계정뿐이면 그 계정만, 그 밖(전체·여러 계정·보조 실행)은 전 계정."""
    targets = {usernames.get(r) for r in requested}
    if "all" in requested or len(targets) != 1 or None in targets:
        return []
    return ["--account", targets.pop()]


def run_crawler(args: list[str], dry_run: bool = False) -> None:
    log.info("크롤러 실행 %s", " ".join(args) or "(전 계정)")
    if dry_run:
        log.info("--dry-run이라 실제 실행은 건너뜀")
        return
    result = subprocess.run([str(BASE_DIR / "scheduled_run.sh"), *args], check=False)
    log.info("크롤러 종료 코드 %s", result.returncode)


def watch(once: bool = False, dry_run: bool = False) -> None:
    cfg, usernames = load_cfg()
    poll = cfg.get("trigger_poll_sec", 60)
    delay = cfg.get("trigger_delay_sec", 30)
    gap = cfg.get("min_run_gap_sec", 120)
    fallback = cfg.get("fallback_hours", 3) * 3600
    if not env.CRAWLER_CLAIM_TOKEN:
        log.warning("CRAWLER_CLAIM_TOKEN이 없어 알림 기반 실행은 꺼짐 — 보조 주기 실행만 함")

    with httpx.Client(timeout=15, headers={"User-Agent": "mixxtopia-crawler-watch/0.1"}) as client:
        pending: list[str] = []
        last_attempt = 0.0  # 실행이 health.json을 못 남기고 죽어도 매 분 재시도하지 않게
        while True:
            pending += claim(client)
            since_last = time.time() - max(last_run_at(), last_attempt)
            if pending and since_last >= gap:
                time.sleep(delay)
                pending += claim(client)  # 기다리는 동안 더 온 알림까지 합친다
                last_attempt = time.time()
                run_crawler(crawl_args(pending, usernames), dry_run)
                pending = []
            elif since_last >= fallback:
                log.info("보조 주기 실행(마지막 실행 %.1f시간 전)", since_last / 3600)
                last_attempt = time.time()
                run_crawler([], dry_run)
            if once:
                return
            time.sleep(poll)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    # 요청 확인·계정 판정까지만 하고 크롤러는 돌리지 않음(연결 테스트용)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    (DATA / "logs").mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(DATA / "logs" / "watch.log", maxBytes=1_000_000, backupCount=3)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[handler, logging.StreamHandler()],
    )
    # 감시 프로그램은 하나만 — 작업 스케줄러가 두 번 띄워도 두 번째는 바로 끝난다
    lock = open(DATA / "watch.lock", "w")  # noqa: SIM115 — 프로세스가 살아 있는 동안 유지
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.info("이미 감시 중인 프로그램이 있어 종료")
        return
    log.info("감시 시작 (%s)", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    watch(args.once, args.dry_run)


if __name__ == "__main__":
    main()
