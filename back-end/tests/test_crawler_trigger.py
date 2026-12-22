"""X 크롤러 실행 신호 API — 실제 Redis 없이 가짜 Redis로 확인한다."""

import pytest
from fastapi.testclient import TestClient

import app.core.rate_limit as rate_limit_module
import app.service.crawler_trigger as service
from app.core.config import settings
from app.main import app


class FakeRedis:
    def __init__(self):
        self.data: dict = {}

    async def incr(self, key):
        self.data[key] = self.data.get(key, 0) + 1
        return self.data[key]

    async def expire(self, key, seconds):
        return True

    async def sadd(self, key, *members):
        self.data.setdefault(key, set()).update(members)

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def spop(self, key, count):
        members = self.data.pop(key, set())
        return list(members)[:count]

    async def getdel(self, key):
        return self.data.pop(key, None)


@pytest.fixture
def client(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(service, "redis_client", fake)
    monkeypatch.setattr(rate_limit_module, "redis_client", fake)
    monkeypatch.setattr(settings, "crawler_trigger_token", "phone-token")
    monkeypatch.setattr(settings, "crawler_claim_token", "pc-token")
    # lifespan(인덱스 생성 등 DB 접속)은 돌리지 않는다
    return TestClient(app), fake


def test_disabled_without_tokens(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(settings, "crawler_trigger_token", "")
    monkeypatch.setattr(settings, "crawler_claim_token", "")
    assert c.post("/api/crawler-triggers", headers={"X-Trigger-Token": "x"}).status_code == 404
    assert c.post("/api/crawler-triggers/claim").status_code == 404


def test_wrong_or_missing_token_rejected(client):
    c, fake = client
    assert c.post("/api/crawler-triggers").status_code == 401
    assert c.post("/api/crawler-triggers", headers={"X-Trigger-Token": "nope"}).status_code == 401
    # 휴대폰 토큰으로는 요청을 가져갈 수 없다
    r = c.post("/api/crawler-triggers/claim", headers={"X-Claim-Token": "phone-token"})
    assert r.status_code == 401
    assert service.PENDING_KEY not in fake.data


def test_triggers_merge_and_claim_once(client):
    c, _ = client
    phone = {"X-Trigger-Token": "phone-token"}
    pc = {"X-Claim-Token": "pc-token"}
    assert c.post("/api/crawler-triggers", headers=phone).status_code == 202
    assert (
        c.post("/api/crawler-triggers", headers=phone, json={"account": "we_nmixx"}).status_code
        == 202
    )
    assert c.post("/api/crawler-triggers", headers=phone).status_code == 202

    first = c.post("/api/crawler-triggers/claim", headers=pc).json()
    assert first["accounts"] == ["all", "we_nmixx"]  # 알림이 몰려와도 한 번으로 합쳐짐
    assert first["requested_at"] is not None
    second = c.post("/api/crawler-triggers/claim", headers=pc).json()
    assert second == {"accounts": [], "requested_at": None}


def test_unknown_account_rejected(client):
    c, _ = client
    r = c.post(
        "/api/crawler-triggers", headers={"X-Trigger-Token": "phone-token"}, json={"account": "x"}
    )
    assert r.status_code == 422


def test_trigger_rate_limited(client):
    c, _ = client
    codes = [
        c.post("/api/crawler-triggers", headers={"X-Trigger-Token": "phone-token"}).status_code
        for _ in range(31)
    ]
    assert codes[:30] == [202] * 30 and codes[30] == 429
