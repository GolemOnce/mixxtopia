#!/usr/bin/env bash
# 크롤러 1회 실행 + 결과 알림(alert.py). watch.py가 부르고, 직접 실행해도 된다.
#   x_crawler/scheduled_run.sh                         # 전 계정
#   x_crawler/scheduled_run.sh --account WE_NMIXX      # 인자는 x_crawler.main에 그대로 전달
# 동시에 두 번 돌지 않게 잠근다(이미 돌고 있으면 바로 종료).
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO" || exit 1
DATA=x_crawler/data
mkdir -p "$DATA/logs"

exec 9>"$DATA/scheduled_run.lock"
if ! flock -n 9; then
  echo "이전 실행이 아직 진행 중이라 건너뜀"
  exit 0
fi

# Windows 작업 스케줄러 → wsl.exe로 뜨면 로그인 셸 설정(nvm 등)이 안 읽힐 수 있다.
# 자동 수정(claude CLI)과 브라우저 창(WSLg)에 필요한 값만 채운다.
NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | tail -1)"
export PATH="$HOME/.local/bin:${NODE_BIN:+$NODE_BIN:}$PATH"
export DISPLAY="${DISPLAY:-:0}"

LOG="$DATA/logs/run_$(date +%Y%m%d_%H%M%S).log"
echo "== $(date '+%F %T') 크롤러 실행 $*" | tee -a "$LOG"
x_crawler/.venv/bin/python -m x_crawler.main "$@" >>"$LOG" 2>&1
rc=$?
x_crawler/.venv/bin/python -m x_crawler.alert >>"$LOG" 2>&1 || echo "alert 실패(로그 확인): $LOG"
# 새로 올라온 사진을 사진 검색 인덱스에 넣는다(새 사진만, 모델이 없으면 건너뜀). 실패해도 크롤 결과와 무관
if [ $rc -eq 0 ]; then
  x_crawler/.venv/bin/python -m x_crawler.photo_index >>"$LOG" 2>&1 || echo "사진 인덱싱 실패(로그 확인): $LOG"
fi
tail -n 3 "$LOG"
find "$DATA/logs" -name 'run_*.log' -mtime +14 -delete
exit $rc
