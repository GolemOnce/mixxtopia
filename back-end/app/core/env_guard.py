"""로컬에서 실수로 운영 DB에 붙는 것을 막는 시작 시점 가드.

로컬 백엔드를 --env-file .env.local 없이 켜면 .env(운영 Atlas)를 읽어, 로컬 화면에서 한
삭제/수정이 그대로 운영 데이터에 반영된 사고가 있었다(총공 캠페인 삭제). 그래서 원격 DB
주소는 운영 컨테이너(docker-compose.yml이 APP_ENV=production을 넣음)에서만 허용하고,
그 밖에서는 ALLOW_REMOTE_DB=1을 직접 줘야만 시작되게 한다.
"""

import sys
from urllib.parse import unquote

PRODUCTION = "production"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}


class RemoteDatabaseError(RuntimeError):
    pass


def mongo_hosts(uri: str) -> list[str]:
    """mongodb:// 또는 mongodb+srv:// 주소에서 호스트 이름만 뽑는다(계정·포트·옵션 제외)."""
    rest = uri.split("://", 1)[1] if "://" in uri else uri
    authority = rest.split("/", 1)[0].split("?", 1)[0]
    authority = authority.rsplit("@", 1)[-1]
    hosts = []
    for part in authority.split(","):
        part = unquote(part.strip())
        if not part:
            continue
        if part.startswith("["):  # [::1]:27017
            host = part[1:].split("]", 1)[0]
        else:
            host = part.rsplit(":", 1)[0] if part.count(":") == 1 else part
        hosts.append(host.lower())
    return hosts


def is_remote_mongo(uri: str) -> bool:
    """로컬(루프백, 도커 서비스 이름처럼 점 없는 이름)이 아닌 호스트가 하나라도 있으면 원격.
    mongodb+srv는 DNS로 원격 클러스터를 찾는 방식이라 항상 원격으로 본다."""
    if uri.startswith("mongodb+srv://"):
        return True
    return any(h not in _LOCAL_HOSTS and "." in h for h in mongo_hosts(uri))


def check_database_target(uri: str, app_env: str, allow_remote: bool) -> str | None:
    """시작해도 되면 None 또는 경고 문구, 막아야 하면 RemoteDatabaseError."""
    if not is_remote_mongo(uri) or app_env == PRODUCTION:
        return None
    if allow_remote:
        return (
            "[경고] 운영 컨테이너가 아닌데 원격 DB에 연결합니다(ALLOW_REMOTE_DB=1). "
            "이 서버에서 한 쓰기·삭제는 실제 데이터에 반영됩니다."
        )
    raise RemoteDatabaseError(
        "로컬 환경에서 원격 DB(운영 Atlas로 보임)에 연결하려고 해서 시작을 멈췄습니다.\n"
        "  - 로컬 개발: uvicorn app.main:app --reload --env-file .env.local\n"
        "  - 정말 원격 DB를 써야 하면: ALLOW_REMOTE_DB=1을 함께 지정"
    )


def enforce(uri: str, app_env: str, allow_remote: bool) -> None:
    warning = check_database_target(uri, app_env, allow_remote)
    if warning:
        print(warning, file=sys.stderr)
