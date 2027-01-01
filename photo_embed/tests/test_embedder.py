"""모델 파일 없이 도는 테스트 — 전처리(인덱서·Lambda가 같은 벡터를 만들기 위한 핵심)와 입력 검증.

모델까지 포함한 정확도 검증(open_clip 대비 전처리 오차 0, ONNX fp32 대비 int8 검색 정확도)은
export_onnx.py 문서에 결과를 적어 두었다.
"""

import base64
import io

import numpy as np
import pytest
from PIL import Image

from photo_embed import embedder, lambda_handler
from photo_embed.embedder import MEAN, SIZE, STD, InvalidImageError, decode, preprocess


def _jpeg(w: int, h: int, color=(255, 0, 0), exif_orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        img.save(buf, "JPEG", exif=exif)
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


@pytest.mark.parametrize("size", [(640, 480), (480, 640), (224, 224), (1000, 300), (50, 80)])
def test_preprocess_shape(size):
    x = preprocess(Image.new("RGB", size, (10, 20, 30)))
    assert x.shape == (3, SIZE, SIZE)
    assert x.dtype == np.float32


def test_preprocess_normalizes_with_clip_mean_std():
    x = preprocess(Image.new("RGB", (300, 300), (255, 255, 255)))
    np.testing.assert_allclose(x[:, 0, 0], (1.0 - MEAN) / STD, rtol=1e-5)


def test_preprocess_center_crops_long_side():
    # 가로로 긴 사진: 가운데만 남고 양 끝(파란 띠)은 잘려야 한다
    img = Image.new("RGB", (900, 300), (255, 0, 0))
    img.paste((0, 0, 255), (0, 0, 150, 300))
    img.paste((0, 0, 255), (750, 0, 900, 300))
    x = preprocess(img)
    red = (1.0 - MEAN[0]) / STD[0]
    assert x[0].min() > red - 0.1  # 빨강 채널이 전부 빨강 → 파란 띠가 남지 않음


def test_decode_rejects_non_image():
    with pytest.raises(InvalidImageError):
        decode(b"not an image")


def test_decode_rejects_decompression_bomb(monkeypatch):
    monkeypatch.setattr(embedder, "MAX_PIXELS", 1000)
    with pytest.raises(InvalidImageError):
        decode(_jpeg(100, 100))


def test_decode_applies_exif_rotation():
    # 방향 6(시계 90도)이면 가로 사진이 세로로 세워져야 한다
    img = decode(_jpeg(400, 200, exif_orientation=6))
    assert img.size == (200, 400)


class FakeEmbedder:
    def embed_bytes(self, data: bytes) -> np.ndarray:
        decode(data)
        v = np.ones(embedder.DIM, dtype=np.float32)
        return v / np.linalg.norm(v)


@pytest.fixture
def fake_model(monkeypatch):
    monkeypatch.setattr(lambda_handler, "_embedder", FakeEmbedder())


def test_handler_returns_embedding(fake_model):
    r = lambda_handler.handler({"image_b64": base64.b64encode(_jpeg(64, 64)).decode()})
    assert r["dim"] == 512 and len(r["embedding"]) == 512
    assert abs(sum(x * x for x in r["embedding"]) - 1) < 1e-3


@pytest.mark.parametrize(
    "event,error",
    [
        ({}, "bad_request"),
        ("not a dict", "bad_request"),
        ({"image_b64": 123}, "bad_request"),
        ({"image_b64": "@@@ not base64"}, "bad_request"),
        ({"image_b64": base64.b64encode(b"hello").decode()}, "invalid_image"),
        ({"image_b64": "A" * (lambda_handler.MAX_BYTES * 2)}, "too_large"),
    ],
)
def test_handler_rejects_bad_input(fake_model, event, error):
    assert lambda_handler.handler(event) == {"error": error}
