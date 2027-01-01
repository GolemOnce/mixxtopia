"""사진 → 512차원 벡터(OpenCLIP xlm-roberta-base-ViT-B-32의 이미지 인코더, ONNX).

Lambda(사용자가 올린 사진)와 인덱서(공식 게시판 사진)가 이 파일 하나를 같이 쓴다 — 검색이 맞으려면
두 쪽이 같은 모델·같은 전처리로 벡터를 만들어야 하기 때문이다. PyTorch 없이 onnxruntime만 쓴다.

전처리는 open_clip의 preprocess와 같게 맞췄다:
    Resize(224, bicubic, 짧은 변 기준) → CenterCrop(224) → RGB → [0,1] → Normalize(CLIP mean/std)
"""

import io

import numpy as np
from PIL import Image, ImageOps

MODEL_ID = "openclip/xlm-roberta-base-ViT-B-32/laion5b_s13b_b90k"
DIM = 512
SIZE = 224
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)

# 압축 폭탄(작은 파일이 거대한 이미지로 풀리는 것) 방지 — 기본값(약 1.8억 픽셀)보다 훨씬 낮게.
# 휴대폰 원본(약 5,000만 픽셀)까지는 받는다.
MAX_PIXELS = 60_000_000


class InvalidImageError(ValueError):
    """이미지로 읽을 수 없는 입력."""


def decode(data: bytes) -> Image.Image:
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise InvalidImageError("이미지를 읽을 수 없습니다.") from exc
    # 휴대폰 사진은 EXIF 회전 정보로만 세워져 있는 경우가 있다(X 사진은 이미 회전돼 있어 영향 없음)
    return ImageOps.exif_transpose(img).convert("RGB")


def preprocess(img: Image.Image) -> np.ndarray:
    """(3, 224, 224) float32. torchvision Resize/CenterCrop과 같은 크기 계산을 쓴다."""
    w, h = img.size
    if w <= h:
        nw, nh = SIZE, int(SIZE * h / w)
    else:
        nw, nh = int(SIZE * w / h), SIZE
    img = img.resize((nw, nh), Image.BICUBIC)
    left = int(round((nw - SIZE) / 2.0))
    top = int(round((nh - SIZE) / 2.0))
    img = img.crop((left, top, left + SIZE, top + SIZE))
    x = np.asarray(img, dtype=np.float32) / 255.0
    x = (x - MEAN) / STD
    return x.transpose(2, 0, 1)


def normalize(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


class ImageEmbedder:
    def __init__(self, model_path: str, threads: int | None = None):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(
            model_path, sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self.input_name = self.session.get_inputs()[0].name

    def embed_images(self, imgs: list[Image.Image]) -> np.ndarray:
        batch = np.stack([preprocess(i) for i in imgs])
        (out,) = self.session.run(None, {self.input_name: batch})
        return normalize(out.astype(np.float32))

    def embed_bytes(self, data: bytes) -> np.ndarray:
        return self.embed_images([decode(data)])[0]
