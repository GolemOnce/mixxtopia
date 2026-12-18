"""링크 미리보기(/api/link-preview)의 SSRF 방어 테스트.

실제 네트워크는 쓰지 않는다 — DNS(socket.getaddrinfo)와 HTTP(httpx 전송 계층)를 가짜로
바꿔서, 어떤 IP로 접속을 시도하는지와 어떤 요청을 거부하는지만 검증한다.
"""

import socket

import httpx
import pytest

from app.service import link_preview as lp

# ---------------------------------------------------------------------------
# 테스트 도구: 가짜 DNS / 가짜 HTTP
# ---------------------------------------------------------------------------


class FakeDns:
    """hostname -> 조회 결과(IP 목록) 표. 값이 리스트의 리스트면 조회할 때마다 다음 결과를
    돌려준다(DNS rebinding 흉내)."""

    def __init__(self, table: dict):
        self.table = table
        self.calls: list[str] = []

    def __call__(self, host, port, *args, **kwargs):
        self.calls.append(host)
        answer = self.table.get(host)
        if answer is None:
            raise socket.gaierror("not found")
        if answer and isinstance(answer[0], list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        return [(None, None, None, "", (ip, 0)) for ip in answer]


@pytest.fixture
def fake_dns(monkeypatch):
    def install(table: dict) -> FakeDns:
        dns = FakeDns(table)
        monkeypatch.setattr(lp.socket, "getaddrinfo", dns)
        return dns

    return install


@pytest.fixture
def fake_http(monkeypatch):
    """_fetch가 만드는 AsyncClient에 가짜 전송 계층을 끼운다. handler(request)가 응답을
    정하고, 보낸 요청은 sent에 쌓인다."""

    def install(handler):
        sent: list[httpx.Request] = []

        def record(request: httpx.Request) -> httpx.Response:
            sent.append(request)
            return handler(request)

        real_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            return real_client(*args, transport=httpx.MockTransport(record), **kwargs)

        monkeypatch.setattr(lp.httpx, "AsyncClient", client_factory)
        return sent

    return install


def html_ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="<html><title>ok</title></html>")


# ---------------------------------------------------------------------------
# 1. IP 판별
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",  # 루프백
        "10.0.0.1",  # 사설
        "172.16.0.1",
        "192.168.0.1",
        "169.254.169.254",  # 클라우드 메타데이터(링크로컬)
        "0.0.0.0",
        "100.64.0.1",  # CGNAT 공유 대역 — is_private에 안 잡혀서 is_global로 막음
        "198.18.0.1",  # 벤치마크 대역
        "224.0.0.1",  # 멀티캐스트
        "::1",
        "fe80::1",
        "fd00::1",
        "fd00:ec2::254",  # AWS IMDS IPv6
        "::ffff:127.0.0.1",  # IPv4-mapped IPv6
        "::ffff:169.254.169.254",
        "::ffff:100.64.0.1",
    ],
)
def test_internal_ips_are_rejected(ip):
    assert lp._is_safe_ip(ip) is False


@pytest.mark.parametrize(
    "ip",
    ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "::ffff:8.8.8.8"],
)
def test_public_ips_are_allowed(ip):
    assert lp._is_safe_ip(ip) is True


# ---------------------------------------------------------------------------
# 2. URL 형식
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/",
        "gopher://example.com/",
        "javascript:alert(1)",
        "http://",
        "example.com",
    ],
)
def test_non_http_urls_are_rejected(url):
    with pytest.raises(lp.InvalidUrlError):
        lp._validate_format(url)


# ---------------------------------------------------------------------------
# 3. DNS 조회 결과 검증
# ---------------------------------------------------------------------------


def test_hostname_resolving_to_internal_ip_is_rejected(fake_dns):
    fake_dns({"evil.example": ["169.254.169.254"]})
    with pytest.raises(lp.InvalidUrlError):
        lp._resolve_safe_ip("evil.example")


def test_public_ip_is_picked_when_mixed_with_internal(fake_dns):
    fake_dns({"mixed.example": ["10.0.0.5", "93.184.216.34"]})
    assert lp._resolve_safe_ip("mixed.example") == "93.184.216.34"


def test_unresolvable_hostname_is_rejected(fake_dns):
    fake_dns({})
    with pytest.raises(lp.InvalidUrlError):
        lp._resolve_safe_ip("nowhere.example")


# ---------------------------------------------------------------------------
# 4. 접속 IP 고정(DNS rebinding) + 리다이렉트 재검증
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_request_goes_to_verified_ip_with_original_host_and_sni(fake_dns, fake_http):
    fake_dns({"site.example": ["93.184.216.34"]})
    sent = fake_http(html_ok)

    await lp._fetch("https://site.example/page")

    req = sent[0]
    assert req.url.host == "93.184.216.34"  # 호스트명이 아니라 검증한 IP로 접속
    assert req.headers["Host"] == "site.example"  # 가상호스팅용 Host 헤더는 원래 이름
    assert req.extensions["sni_hostname"] == "site.example"  # 인증서 검증도 원래 이름


@pytest.mark.anyio
async def test_dns_rebinding_cannot_switch_to_internal_ip(fake_dns, fake_http):
    # 첫 조회는 공인 IP, 그 다음 조회부터는 내부 IP를 주는 rebinding 시나리오.
    dns = fake_dns({"rebind.example": [["93.184.216.34"], ["127.0.0.1"]]})
    sent = fake_http(html_ok)

    await lp._fetch("http://rebind.example/")

    assert dns.calls == ["rebind.example"]  # 연결 시점에 다시 조회하지 않음
    assert [r.url.host for r in sent] == ["93.184.216.34"]


@pytest.mark.anyio
async def test_ipv6_address_is_pinned_with_brackets(fake_dns, fake_http):
    fake_dns({"v6.example": ["2606:4700:4700::1111"]})
    sent = fake_http(html_ok)

    await lp._fetch("https://v6.example/")

    assert sent[0].url.host == "2606:4700:4700::1111"
    assert sent[0].url.port in (None, 443)  # httpx는 기본 포트를 생략함


@pytest.mark.anyio
@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:127.0.0.1]/",
        "http://internal.example/",  # 내부 IP로 풀리는 호스트명
    ],
)
async def test_redirect_to_internal_target_is_blocked(fake_dns, fake_http, location):
    fake_dns({"public.example": ["93.184.216.34"], "internal.example": ["10.0.0.7"]})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "93.184.216.34":
            return httpx.Response(302, headers={"Location": location})
        return httpx.Response(200, text="secret")

    sent = fake_http(handler)

    with pytest.raises(lp.InvalidUrlError):
        await lp._fetch("http://public.example/")

    # 내부 주소로는 요청이 한 번도 나가지 않아야 한다
    assert [r.url.host for r in sent] == ["93.184.216.34"]


@pytest.mark.anyio
async def test_too_many_redirects_are_rejected(fake_dns, fake_http):
    fake_dns({"loop.example": ["93.184.216.34"]})
    sent = fake_http(lambda request: httpx.Response(302, headers={"Location": "/again"}))

    with pytest.raises(lp.LinkPreviewFetchError):
        await lp._fetch("http://loop.example/")

    assert len(sent) == lp.MAX_REDIRECTS + 1


@pytest.mark.anyio
async def test_response_body_is_capped(fake_dns, fake_http):
    fake_dns({"big.example": ["93.184.216.34"]})
    fake_http(lambda request: httpx.Response(200, content=b"x" * (lp.MAX_BYTES * 3)))

    content = await lp._fetch("http://big.example/")

    assert len(content) == lp.MAX_BYTES
