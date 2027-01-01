import os

from dotenv import load_dotenv

from app.core import env_guard

load_dotenv(".env")


class Settings:
    # production은 운영 컨테이너(docker-compose.yml)에서만 지정. 그 밖에선 원격 DB 연결을 막는다.
    app_env: str = os.environ.get("APP_ENV", "local")
    allow_remote_db: bool = os.environ.get("ALLOW_REMOTE_DB", "") == "1"
    mongodb_uri: str = os.environ["MONGODB_URI"]
    redis_host: str = os.environ.get("REDIS_HOST", "127.0.0.1")
    redis_port: int = int(os.environ.get("REDIS_PORT", "6379"))

    jwt_secret_key: str = os.environ["JWT_SECRET_KEY"]
    access_token_expire_minutes: int = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
    refresh_token_expire_days: int = int(os.environ.get("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

    frontend_origin: str = os.environ.get("FRONTEND_ORIGIN", "https://mixxtopia.site")
    cookie_secure: bool = os.environ.get("COOKIE_SECURE", "true").lower() == "true"

    aws_region: str = os.environ.get("AWS_REGION", "ap-northeast-2")

    # X 크롤러 실행 신호(router/crawler_trigger.py). 비어 있으면 해당 API가 꺼진다(404).
    # trigger: 휴대폰 자동화(MacroDroid)가 새 글 알림을 받으면 보내는 토큰 — 실행 요청만 가능
    # claim: PC 크롤러(x_crawler/watch.py)가 요청을 가져갈 때 쓰는 토큰
    crawler_trigger_token: str = os.environ.get("CRAWLER_TRIGGER_TOKEN", "")
    crawler_claim_token: str = os.environ.get("CRAWLER_CLAIM_TOKEN", "")

    # 사진으로 찾기(router/photo.py) — 올린 사진을 벡터로 바꾸는 Lambda 함수 이름
    # (terraform/lambda.tf).
    # 비어 있으면 사진 검색 API가 503(준비 중)을 돌려준다.
    photo_embed_function: str = os.environ.get("PHOTO_EMBED_FUNCTION", "")
    # 로컬 개발 전용: Lambda 이미지(public.ecr.aws/lambda/python:3.12)로 띄운 에뮬레이터 주소.
    # 이때 PHOTO_EMBED_FUNCTION=function (photo_embed/README.md "로컬 개발")
    photo_embed_endpoint_url: str | None = os.environ.get("PHOTO_EMBED_ENDPOINT_URL") or None


settings = Settings()
env_guard.enforce(settings.mongodb_uri, settings.app_env, settings.allow_remote_db)
