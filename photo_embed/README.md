# photo_embed — 사진으로 찾기 임베딩

사진을 512차원 벡터로 바꾸는 코드. **Lambda**(사용자가 올린 사진)와 **인덱서**(`x_crawler/photo_index.py`, 공식 게시판 사진)가 같은 파일(`embedder.py`)을 써서, 두 쪽 벡터가 항상 같은 모델·같은 전처리로 만들어진다.

```
사용자 사진 → 브라우저에서 1024px JPEG로 축소 → POST /api/photos/searches
  → 백엔드(EC2) ─invoke→ Lambda(photo_embed) → 512차원 벡터
  → Atlas Vector Search(photo_vectors) → 비슷한 공식 게시판 사진 + 날짜
공식 게시판 사진 → (크롤 직후) x_crawler/photo_index.py → photo_vectors
```

## 모델
- OpenCLIP `xlm-roberta-base-ViT-B-32`(laion5b_s13b_b90k)의 **이미지 인코더만** ONNX로 내보내 int8(채널별) 양자화 — 약 85MB, PyTorch 없이 onnxruntime으로 돈다
- 다국어 텍스트 인코더가 같은 벡터 공간에 있어서, 나중에 자연어 검색을 붙일 때 이미지 벡터를 다시 만들 필요가 없다
- 전처리는 open_clip과 같다(같은 사진의 입력 텐서 차이 0). ONNX fp32 결과는 PyTorch와 같다(코사인 0.99999 이상)
- 정확도(로컬 사진 548장, 잘라내기·축소·저화질 JPEG·워터마크로 변형한 사진 150장으로 원본 찾기):

  | | 1위가 원본 | 5위 안에 원본 | 1위가 같은 글(같은 날짜) |
  |---|---|---|---|
  | fp32 (335MB) | 92.0% | 100% | 98.7% |
  | **int8 채널별 (85MB, 사용)** | 88.7% | 100% | 97.3% |

  1위를 놓친 경우도 대부분 같은 글의 다른 사진이라 "언제 사진인지"는 거의 다 맞는다
- 실제 API 경로로 확인(로컬 Atlas + Lambda 에뮬레이터, 변형 사진 25장): 1위가 원본 글 24/25, 5위 안에 원본 사진 25/25. 콜드 스타트 약 2.7초, 이후 약 90ms

## 파일
| 파일 | 역할 |
|---|---|
| `embedder.py` | 디코딩(EXIF 회전, 압축 폭탄 제한) → 전처리 → ONNX 추론 → 정규화 |
| `lambda_handler.py` | Lambda 진입점. `{"image_b64"}` → `{"model", "dim", "embedding"}` 또는 `{"error"}` |
| `export_onnx.py` | 모델 내보내기(1회, PyTorch 필요 — `requirements-export.txt`) |
| `build_lambda.py` | 리눅스 휠 + 코드 + 모델을 Lambda zip으로(압축 해제 222MB, 한도 250MB) |
| `tests/` | 모델 없이 도는 테스트(전처리·입력 검증) — CI에서 실행 |

## 처음 배포 순서
레포 루트에서. 3번만 운영 DB에 쓰고, 4번은 AWS·Atlas를 바꾼다.

1. **모델 만들기**(1회): 아무 venv에 `pip install -r photo_embed/requirements-export.txt` 후
   `python -m photo_embed.export_onnx` → `photo_embed/models/image_int8.onnx`(git 제외)
2. **Lambda zip 만들기**: `python photo_embed/build_lambda.py` → `photo_embed/build/photo_embed_lambda.zip`(uv 필요)
3. **기존 사진 인덱싱**(약 9,500장, 이 PC에서 20분 안팎):
   ```bash
   x_crawler/.venv/bin/python -m x_crawler.photo_index --dry-run   # 할 일만 확인
   x_crawler/.venv/bin/python -m x_crawler.photo_index
   ```
   `photo_vectors` 컬렉션이 이때 생긴다(4번의 Atlas 인덱스가 컬렉션을 필요로 함)
4. **terraform apply**: Lambda·배포 버킷·IAM(EC2가 이 함수만 호출), Atlas 벡터 인덱스, EC2 메타데이터 hop limit 2(컨테이너가 인스턴스 역할을 쓰려면 필요)
5. **서버 .env**: EC2 `back-end/.env`에 `PHOTO_EMBED_FUNCTION=<terraform output photo_embed_function_name>` 추가 후 백엔드 컨테이너 재시작(또는 다음 배포)
6. 확인: 사이트 `/photos`에서 사진을 올려 본다. 503이면 5번(함수 이름·IAM), 결과 0개면 3·4번(인덱싱·인덱스 상태)

이후 새 사진은 `x_crawler/scheduled_run.sh`가 크롤 직후 자동으로 인덱싱한다. 모델을 바꾸면 인덱서가 `model` 값이 다른 벡터를 전부 다시 만든다.

## 로컬 개발
Lambda 대신 AWS Lambda 공식 이미지를 에뮬레이터로 띄우면 백엔드 코드를 그대로 쓸 수 있다(호출 경로가 실제 Invoke API와 같음).
```bash
docker run -d --rm --name photo-embed -p 127.0.0.1:9011:8080 \
  -v "$PWD/photo_embed/build/lambda:/var/task:ro" public.ecr.aws/lambda/python:3.12 \
  photo_embed.lambda_handler.handler
# back-end를 띄울 때
PHOTO_EMBED_FUNCTION=function PHOTO_EMBED_ENDPOINT_URL=http://127.0.0.1:9011 \
AWS_ACCESS_KEY_ID=local AWS_SECRET_ACCESS_KEY=local \
  uvicorn app.main:app --reload --env-file .env.local
```
벡터 검색(`$vectorSearch`)은 일반 MongoDB에선 안 되므로 `mongodb/mongodb-atlas-local` 이미지를 쓴다.

## 정책
- 올린 사진은 저장·로그하지 않는다(메모리에서 벡터로 바꾸고 버림)
- 인덱스에는 공식 X 계정 사진만 넣는다. 버블·팬클럽 등 유료 콘텐츠는 넣지 않는다(CLAUDE.md, 명세 #5)
