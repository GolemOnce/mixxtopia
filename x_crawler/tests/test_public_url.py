"""S3_PUBLIC_BASE_URL — 실제 AWS에서 비워 두면 "None/..." 주소가 저장되던 문제 재발 방지."""

import importlib

import pytest

from x_crawler import env, s3_upload


@pytest.fixture
def reload_env(monkeypatch):
    def load(**values):
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        return importlib.reload(env)

    yield load
    monkeypatch.undo()
    importlib.reload(env)


def test_real_aws_without_public_url_is_empty_not_none(reload_env):
    e = reload_env(S3_ENDPOINT_URL="", S3_PUBLIC_BASE_URL="")
    assert e.S3_ENDPOINT_URL is None
    assert e.S3_PUBLIC_BASE_URL == ""
    with pytest.raises(RuntimeError, match="CloudFront"):
        s3_upload.check_public_base_url()


def test_cloudfront_url_is_used_without_trailing_slash(reload_env):
    e = reload_env(S3_ENDPOINT_URL="", S3_PUBLIC_BASE_URL="https://d1.cloudfront.net/")
    assert e.S3_PUBLIC_BASE_URL == "https://d1.cloudfront.net"
    s3_upload.check_public_base_url()


def test_localstack_default_stays_path_style(reload_env):
    e = reload_env(S3_ENDPOINT_URL="http://localhost:4566", S3_PUBLIC_BASE_URL="", S3_BUCKET="b")
    assert e.S3_PUBLIC_BASE_URL == "http://localhost:4566/b"


def test_fixed_url_maps_broken_prefix(reload_env):
    reload_env(
        S3_ENDPOINT_URL="",
        S3_PUBLIC_BASE_URL="https://d1.cloudfront.net",
        S3_BUCKET="mixxtopia-media",
    )
    from x_crawler import fix_photo_urls

    importlib.reload(fix_photo_urls)
    assert (
        fix_photo_urls.fixed_url("None/mixxtopia-media/WE_NMIXX/1_0.jpg")
        == "https://d1.cloudfront.net/WE_NMIXX/1_0.jpg"
    )
    assert (
        fix_photo_urls.fixed_url("https://d1.cloudfront.net/a.jpg")
        == "https://d1.cloudfront.net/a.jpg"
    )
