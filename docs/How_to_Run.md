# Back-end
- 커맨드 입력 경로 : mixxtopia/back-end/
- case 1, 2 중 선택
- 로컬은 반드시 `--env-file .env.local`로 실행 — 그냥 켜면 `.env`(운영 Atlas)를 읽는데, 운영 컨테이너(`APP_ENV=production`)가 아니면 원격 DB 연결을 거부하고 시작을 멈춘다(`app/core/env_guard.py`). 정말 원격 DB를 써야 할 때만 `ALLOW_REMOTE_DB=1`을 함께 지정
## case 1.
- 가상환경 실행 후 uvicorn으로 run
```
# 가상환경 실행
.venv/Scripts/activate   # Windows
.venv/bin/activate       # macOS/Linux/WSL

# run
uvicorn app.main:app --reload --env-file .env.local
``` 
## case 2.
- 가상환경을 실행해도 uvicorn: command not found가 뜨는 경우
- CI/CD/배포 스크립트에서 사용하는 경우
```
.venv/Scripts/Python.exe -m uvicorn app.main:app --reload --env-file .env.local   # Windows
.venv/bin/python -m uvicorn app.main:app --reload --env-file .env.local           # macOS/Linux/WSL
```
<br></br>

---

<br></br>

# front-end
- 커맨드 입력 경로 : mixxtopia/front-end/
```
npm run dev (개발서버)
npm run build (배포서버, front-end/dist/에 정적 파일 생성)
npm run preview (빌드 결과 로컬 프리뷰)
```

<br></br>

---

<br></br>

# 패키지 설치

```bash
# back-end — uv 사용(pip보다 빠름, pip 호환이라 requirements.txt 그대로 사용)
uv pip install -r requirements.txt
uv pip install -r requirements-dev.txt   # ruff, pytest 등 개발용 도구 포함
```

<br></br>

---

<br></br>

# 린트/포맷

```bash
# front-end — ESLint(flat config) + typescript-eslint, 포맷은 Prettier
npm run lint        # eslint .
npm run lint:fix    # eslint . --fix
npm run format      # prettier --write .

# back-end — ruff(린트+포맷+import 정리, back-end/pyproject.toml에 설정)
ruff check .
ruff format .
```

`.claude/hooks/post_edit_check.sh`가 Write/Edit 직후 위 도구로 자동 체크한다(node_modules/venv 설치 전이면 tsc --noEmit / py_compile로 폴백).

<br></br>

---

<br></br>

# 테스트

```bash
# back-end — pytest(설정은 back-end/pyproject.toml). DB/Redis/네트워크 없이 돈다
cd back-end
pytest -q

# X 크롤러 — 파서 회귀 테스트(실제 응답을 줄인 자료) + 자동화 판정 테스트. 레포 루트에서
x_crawler/.venv/bin/python -m pytest -q x_crawler/tests

# MCP 서버(mcp_server/README.md) — 가짜 API 응답으로 도구 호출. Python 3.11 이상
mcp_server/.venv/bin/python -m pytest -q mcp_server/tests

# 사진으로 찾기 임베딩(photo_embed/README.md) — 모델 파일 없이 전처리·입력 검증
x_crawler/.venv/bin/python -m pytest -q photo_embed/tests
```

main push 시 CI(`.github/workflows/deploy.yml`의 build-check)에서 린트와 함께 실행되고, 실패하면 배포되지 않는다. PR과 dev push에서는 `.github/workflows/test.yml`이 같은 Python 테스트를 돌린다(배포 없음).
