"""X 응답 파서 회귀 테스트.

X가 응답 형식을 바꾸면 fixtures/에 새 형식 자료를 추가하고 여기에 테스트를 더한다.
예전 형식 테스트는 지우지 않는다(형식이 되돌아오거나 섞여 오는 경우가 있었음).
자료는 tests/make_fixture.py로 만든다(관계 필드 제거, 민감 문자열 검사).
"""

import json
from datetime import timezone
from pathlib import Path

import pytest

from x_crawler.browser import extract_embedded_responses
from x_crawler.parser import parse_user_tweets

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def new_format():
    return parse_user_tweets(load("timeline_2026-12.json"))


def test_new_format_parses_every_timeline_tweet(new_format):
    # 고정 트윗(TimelinePinEntry)과 커서는 제외, 타임라인 트윗 5개(공식 4 + 타래 1)
    assert [t.id for t in new_format] == [
        "2130278831575703892",
        "2130105092846338232",
        "2129774866236915730",
        "2129590435232333951",
        "2043600958891159895",
    ]


def test_new_format_fields(new_format):
    by_id = {t.id: t for t in new_format}
    for t in new_format:
        assert t.username and t.text
        assert t.created_at.tzinfo is not None
        assert "https://t.co/" not in t.text  # 링크는 원래 주소로, 미디어 링크는 제거
        assert t.conversation_id
    assert [m.type for m in by_id["2130278831575703892"].media] == ["video"]
    assert by_id["2130278831575703892"].media[0].url.startswith("https://video.twimg.com/")
    assert [m.type for m in by_id["2129590435232333951"].media] == ["photo"] * 3
    assert by_id["2129590435232333951"].media[0].url.endswith("&name=orig")
    assert by_id["2130105092846338232"].media == []
    assert "https://" in by_id["2130105092846338232"].text  # 기사 링크가 원래 주소로 남음


def test_new_format_self_reply_is_thread_not_reply(new_format):
    thread = next(t for t in new_format if t.id == "2043600958891159895")
    assert thread.username.lower() == "we_nmixx"
    assert thread.is_reply is False
    assert thread.conversation_id == "2043600946023039276"


def test_first_page_embedded_in_html_is_extracted():
    """타임라인 첫 페이지는 GraphQL 요청 없이 페이지 HTML의 JS 문자열로 실려 온다(2026-12)."""
    data = load("timeline_2026-12.json")
    literal = json.dumps(json.dumps(data, ensure_ascii=False), ensure_ascii=False)[1:-1]
    html = (
        "<html><script>window.__x={a:1};"
        f'$R[0]={{kind:0,value:"{literal}"}};</script>'
        '<script>$R[1]={kind:0,value:"{\\"no\\":\\"tweets\\"}"}</script></html>'
    )
    embedded = extract_embedded_responses(html)
    assert len(embedded) == 1
    assert [t.id for t in parse_user_tweets(embedded[0])] == [t.id for t in parse_user_tweets(data)]


def test_legacy_format_still_supported():
    tweets = parse_user_tweets(load("timeline_legacy.json"))
    assert [t.id for t in tweets] == ["2001", "2002"]  # 고정·삭제·광고·커서 제외
    photo, reply = tweets
    assert photo.text == "[📸] 사진 & 공지 https://nmixx.example/notice"
    assert photo.created_at.tzinfo == timezone.utc
    assert photo.media[0].url == "https://pbs.twimg.com/media/AAA?format=jpg&name=orig"
    assert reply.is_reply is True
    assert reply.media[0].url == "https://video.twimg.com/high.mp4"  # 가장 높은 비트레이트


def test_unknown_shape_returns_empty_not_error():
    assert parse_user_tweets({"data": {"something": "else"}}) == []
