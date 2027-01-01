"""OpenCLIP 이미지 인코더를 ONNX로 내보낸다(1회). PyTorch가 필요해 requirements-export.txt로 설치.

python -m photo_embed.export_onnx --out photo_embed/models
  → image_int8.onnx(채널별 동적 양자화, 약 85MB). image_fp32.onnx(약 335MB)는 중간 산출물.

int8은 원본(fp32) 대비 "변형한 사진으로 원본 찾기" 1위 92.0% → 88.7%, 5위 안 100% → 100%,
1위가 같은 날짜(같은 트윗) 사진인 비율 98.7% → 97.3%(로컬 사진 548장, 150회). 크기 1/4를 택했다.
"""

import argparse
from pathlib import Path


def main() -> None:
    import open_clip
    import torch
    from onnxruntime.quantization import QuantType, quantize_dynamic

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="photo_embed/models")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    model, _, _ = open_clip.create_model_and_transforms(
        "xlm-roberta-base-ViT-B-32", pretrained="laion5b_s13b_b90k"
    )
    visual = model.visual.eval()
    fp32 = out / "image_fp32.onnx"
    torch.onnx.export(
        visual,
        (torch.zeros(1, 3, 224, 224),),
        str(fp32),
        input_names=["pixel_values"],
        output_names=["image_embeds"],
        dynamic_axes={"pixel_values": {0: "batch"}, "image_embeds": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    int8 = out / "image_int8.onnx"
    quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8, per_channel=True)
    for p in (fp32, int8):
        print(p, f"{p.stat().st_size / 2**20:.1f}MB")


if __name__ == "__main__":
    main()
