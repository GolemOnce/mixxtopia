"""Lambda 배포 zip 만들기 → photo_embed/build/photo_embed_lambda.zip

python photo_embed/build_lambda.py   (레포 루트에서, uv 필요. 모델은 export_onnx로 먼저 만들어 둔다)

Lambda(python3.12, x86_64, Amazon Linux 2023)용 리눅스 휠을 받아 코드·모델과 함께 묶는다.
압축을 푼 크기가 Lambda 한도(250MB)를 넘지 않게 테스트·캐시 파일은 뺀다.
"""

import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
PKG = BUILD / "lambda"
ZIP = BUILD / "photo_embed_lambda.zip"
MODEL = ROOT / "models" / "image_int8.onnx"
CODE = ["__init__.py", "embedder.py", "lambda_handler.py"]
LIMIT_MB = 250
SKIP_DIRS = {"tests", "__pycache__", "bin", "include"}


def main() -> None:
    if not MODEL.exists():
        sys.exit(f"모델이 없음: {MODEL} — 먼저 python -m photo_embed.export_onnx")
    if PKG.exists():
        shutil.rmtree(PKG)
    PKG.mkdir(parents=True)
    subprocess.run(
        [
            "uv", "pip", "install", "--quiet", "--target", str(PKG),
            "--python-platform", "x86_64-manylinux_2_28", "--python-version", "3.12",
            "--only-binary", ":all:", "-r", str(ROOT / "requirements.txt"),
        ],
        check=True,
    )  # fmt: skip
    for d in list(PKG.rglob("*")):
        if d.is_dir() and d.name in SKIP_DIRS and d.exists():
            shutil.rmtree(d)
    (PKG / "photo_embed").mkdir()
    for name in CODE:
        shutil.copy2(ROOT / name, PKG / "photo_embed" / name)
    (PKG / "models").mkdir()
    shutil.copy2(MODEL, PKG / "models" / MODEL.name)

    size_mb = sum(f.stat().st_size for f in PKG.rglob("*") if f.is_file()) / 2**20
    if size_mb > LIMIT_MB:
        sys.exit(f"압축 해제 크기 {size_mb:.0f}MB가 Lambda 한도 {LIMIT_MB}MB를 넘음")

    # 같은 내용이면 같은 zip이 나오게(파일 순서·시각 고정) — terraform이 쓸데없이 재배포하지 않도록
    if ZIP.exists():
        ZIP.unlink()
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(p for p in PKG.rglob("*") if p.is_file()):
            info = zipfile.ZipInfo(str(f.relative_to(PKG)), date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, f.read_bytes())
    digest = hashlib.sha256(ZIP.read_bytes()).hexdigest()[:16]
    print(f"{ZIP} — 압축 {ZIP.stat().st_size / 2**20:.0f}MB, 풀면 {size_mb:.0f}MB, sha256 {digest}")


if __name__ == "__main__":
    main()
