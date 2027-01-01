# 사진으로 찾기 — 사용자가 올린 사진을 벡터로 바꾸는 Lambda(photo_embed/).
# 사이트 서버(t3.small, 2GB)와 메모리를 나누지 않도록 따로 떼었다. 호출은 EC2 백엔드만 한다.
#
# apply 전에 배포 zip을 만들어 둔다(없으면 plan이 실패한다):
#   python -m photo_embed.export_onnx   (모델, 최초 1회 — PyTorch 필요)
#   python photo_embed/build_lambda.py  → photo_embed/build/photo_embed_lambda.zip
# zip이 50MB를 넘어 S3를 거쳐 올린다.

data "aws_caller_identity" "current" {}

locals {
  photo_embed_zip = "${path.module}/../photo_embed/build/photo_embed_lambda.zip"
}

# Lambda 배포물 전용 비공개 버킷(미디어 버킷은 CloudFront로 공개되므로 섞지 않는다)
resource "aws_s3_bucket" "artifacts" {
  bucket = "${var.project_name}-artifacts-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_object" "photo_embed_zip" {
  bucket      = aws_s3_bucket.artifacts.id
  key         = "lambda/photo_embed_lambda.zip"
  source      = local.photo_embed_zip
  source_hash = filemd5(local.photo_embed_zip)
}

resource "aws_iam_role" "photo_embed" {
  name = "${var.project_name}-photo-embed"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

# 로그 쓰기만. 사진은 로그에 남기지 않는다(handler가 출력하지 않음)
resource "aws_iam_role_policy_attachment" "photo_embed_logs" {
  role       = aws_iam_role.photo_embed.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_cloudwatch_log_group" "photo_embed" {
  name              = "/aws/lambda/${var.project_name}-photo-embed"
  retention_in_days = 14
}

resource "aws_lambda_function" "photo_embed" {
  function_name = "${var.project_name}-photo-embed"
  role          = aws_iam_role.photo_embed.arn
  runtime       = "python3.12"
  architectures = ["x86_64"]
  handler       = "photo_embed.lambda_handler.handler"

  s3_bucket        = aws_s3_object.photo_embed_zip.bucket
  s3_key           = aws_s3_object.photo_embed_zip.key
  source_code_hash = filebase64sha256(local.photo_embed_zip)

  # 실측 메모리 156MB지만, Lambda는 메모리에 비례해 CPU를 주므로 추론 속도를 위해 넉넉히
  memory_size = 1536
  timeout     = 20

  depends_on = [aws_cloudwatch_log_group.photo_embed, aws_iam_role_policy_attachment.photo_embed_logs]
}

# EC2 백엔드(인스턴스 역할)가 이 함수만 호출할 수 있게
resource "aws_iam_role_policy" "app_photo_embed_invoke" {
  name = "${var.project_name}-photo-embed-invoke"
  role = aws_iam_role.app.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = aws_lambda_function.photo_embed.arn
    }]
  })
}
