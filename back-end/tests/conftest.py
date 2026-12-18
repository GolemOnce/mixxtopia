import os

# app.core.config가 import 시점에 필수 환경변수를 읽으므로, 테스트용 더미 값을 먼저 넣는다.
# 실제 DB/Redis에는 접속하지 않는다(클라이언트 객체만 만들어지고 연결은 사용할 때 맺음).
os.environ.setdefault("MONGODB_URI", "mongodb://localhost:1")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret")
