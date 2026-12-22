import pytest

from app.core.env_guard import (
    RemoteDatabaseError,
    check_database_target,
    is_remote_mongo,
    mongo_hosts,
)

ATLAS = "mongodb+srv://app:pw@mixxtopia-prod.abcde.mongodb.net/?retryWrites=true"


@pytest.mark.parametrize(
    "uri, hosts",
    [
        ("mongodb://localhost:27018", ["localhost"]),
        ("mongodb://user:p%40ss@127.0.0.1:27017/mixxtopia?authSource=admin", ["127.0.0.1"]),
        (
            "mongodb://a.example.com:27017,b.example.com:27017/db",
            ["a.example.com", "b.example.com"],
        ),
        ("mongodb://[::1]:27017", ["::1"]),
        ("mongodb://mongo:27017", ["mongo"]),
        # 비밀번호에 @나 :가 들어가도 계정 부분으로 처리
        ("mongodb://user:a@b:c@db.example.com:27017", ["db.example.com"]),
    ],
)
def test_mongo_hosts(uri, hosts):
    assert mongo_hosts(uri) == hosts


@pytest.mark.parametrize(
    "uri, remote",
    [
        (ATLAS, True),
        ("mongodb://cluster0-shard-00-00.abcde.mongodb.net:27017", True),
        ("mongodb://10.0.1.5:27017", True),
        ("mongodb://localhost:27018", False),
        ("mongodb://127.0.0.1:27017", False),
        ("mongodb://[::1]:27017", False),
        ("mongodb://mongo:27017", False),  # docker-compose 서비스 이름
        ("mongodb://host.docker.internal:27017", False),
        ("mongodb://localhost:27017,db.example.com:27017", True),  # 하나라도 원격이면 원격
    ],
)
def test_is_remote_mongo(uri, remote):
    assert is_remote_mongo(uri) is remote


def test_local_db_always_allowed():
    assert check_database_target("mongodb://localhost:27018", "local", False) is None


def test_remote_db_blocked_outside_production():
    with pytest.raises(RemoteDatabaseError, match="--env-file .env.local"):
        check_database_target(ATLAS, "local", False)


def test_remote_db_allowed_in_production():
    assert check_database_target(ATLAS, "production", False) is None


def test_remote_db_explicit_override_warns():
    warning = check_database_target(ATLAS, "local", True)
    assert warning and "ALLOW_REMOTE_DB=1" in warning


def test_settings_import_blocks_remote_db(monkeypatch):
    """app.core.config를 원격 DB + APP_ENV 없이 import하면 시작 자체가 막힌다."""
    import importlib

    import app.core.config as config

    monkeypatch.setenv("MONGODB_URI", ATLAS)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ALLOW_REMOTE_DB", raising=False)
    try:
        with pytest.raises(RemoteDatabaseError):
            importlib.reload(config)
        monkeypatch.setenv("APP_ENV", "production")
        importlib.reload(config)
        assert config.settings.app_env == "production"
    finally:
        monkeypatch.undo()
        importlib.reload(config)
