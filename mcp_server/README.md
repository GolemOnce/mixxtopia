# mixxtopia MCP 서버

AI 에이전트(Claude Code 등)가 mixxtopia의 공개 데이터와 로컬 크롤러 상태를 **읽기 전용**으로
조회하는 MCP 서버(stdio).

## 설계 원칙
- **DB 자격증명을 주지 않는다:** 데이터는 `https://mixxtopia.site`의 공개 조회 API(GET)로만
  읽는다. 비로그인 사용자가 볼 수 있는 것만 보이고, 이 서버엔 DB 주소·토큰이 없다.
- **요청 출구는 한 곳:** 모든 요청은 `server.py`의 `_get()`만 거치고, `/api/` 아래 GET만 허용한다.
  글 ID는 UUID인지 먼저 확인해서 경로 조작으로 다른 API를 부를 수 없게 한다.
- **사용자 글·관리자 API는 도구로 만들지 않음:** 자유게시판·댓글·건의함·접속기록은 제외.
- **양 제한:** 한 번에 최대 50개, 검색은 최근 500개까지만 훑는다.
- 모든 도구에 `read_only_hint`를 단다(테스트가 확인).

## 도구
| 도구 | 내용 |
|---|---|
| `list_schedules` | 한 달치 일정(기본: 이번 달), 멤버·종류 필터 |
| `upcoming_schedules` | 지금부터 N일 안의 일정과 진행 중인 일정 |
| `list_official_posts` / `search_official_posts` / `get_official_post` | 공식 X 계정 글 목록·검색·상세 |
| `list_votes` | 진행 중인 팬 투표 |
| `search_songs` | 곡명·앨범으로 곡 찾기(음원 사이트별 곡 번호 포함) |
| `bustercall_stats` | 진행 중인 총공 현황 |
| `crawler_status` | 이 PC의 X 크롤러 수집 현황과 마지막 실행 결과(`x_crawler/data/health.json`) |

## 설치·등록
```bash
cd /home/son/mixxtopia
uv venv mcp_server/.venv && uv pip install --python mcp_server/.venv/bin/python -r mcp_server/requirements.txt

# Claude Code에 등록(이 PC의 이 사용자만)
claude mcp add mixxtopia -- /home/son/mixxtopia/mcp_server/.venv/bin/python /home/son/mixxtopia/mcp_server/server.py
```
- 로컬 백엔드를 보려면 `MIXXTOPIA_API_BASE=http://127.0.0.1:8000`을 환경변수로 준다.

## 테스트
```bash
mcp_server/.venv/bin/python -m pytest -q mcp_server/tests
```
가짜 API 응답으로 도구를 호출한다(네트워크 없음).
