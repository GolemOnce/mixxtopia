# 최신 Ubuntu 22.04 LTS AMI를 매번 자동으로 찾는다(AMI ID를 하드코딩하지 않음).
data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd/ubuntu-jammy-22.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

resource "aws_key_pair" "app" {
  key_name   = "${var.project_name}-app"
  public_key = file(var.ssh_public_key_path)
}

resource "aws_security_group" "app" {
  name        = "${var.project_name}-app"
  description = "mixxtopia app server - SSH(restricted)/HTTP/HTTPS only"

  ingress {
    description = "SSH"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = var.ssh_allowed_cidr
  }

  ingress {
    description = "HTTP (also needed for certbot cert issuance)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.project_name}-app"
  }
}

# EC2가 presigned URL 발급을 위해 미디어 버킷에만 접근할 수 있게 하는 최소 권한 역할.
# back-end/app/database.py의 get_s3()가 "EC2에서는 인스턴스 역할로 자동 인증"을 전제로
# 짜여 있어 애플리케이션 코드 변경은 필요 없다.
resource "aws_iam_role" "app" {
  name = "${var.project_name}-app"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "app_s3_media" {
  name = "${var.project_name}-media-bucket-access"
  role = aws_iam_role.app.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.media.arn}/*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.media.arn
      }
    ]
  })
}

resource "aws_iam_instance_profile" "app" {
  name = "${var.project_name}-app"
  role = aws_iam_role.app.name
}

resource "aws_instance" "app" {
  ami                    = data.aws_ami.ubuntu.id
  instance_type          = var.instance_type
  key_name               = aws_key_pair.app.key_name
  vpc_security_group_ids = [aws_security_group.app.id]
  iam_instance_profile   = aws_iam_instance_profile.app.name

  user_data = templatefile("${path.module}/user_data.sh.tpl", {
    git_repo_url = var.git_repo_url
    domain_name  = var.domain_name
  })

  # 백엔드가 Docker 컨테이너 안에서 인스턴스 역할 자격증명(사진 검색 Lambda 호출 등)을 받으려면
  # 메타데이터 응답이 한 단계(docker 브리지) 더 건너가야 해서 hop limit을 2로 둔다. IMDSv2만 허용.
  # 인스턴스 교체 없이 제자리에서 바뀐다.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  root_block_device {
    volume_size = 20
    volume_type = "gp3"
  }

  tags = {
    Name = "${var.project_name}-app"
  }

  # data.aws_ami.ubuntu는 most_recent라 Canonical이 새 AMI를 낼 때마다 ID가 바뀐다.
  # 그대로 두면 plan마다 운영 인스턴스 교체(destroy → create)가 잡히므로 최초 생성 후엔 무시한다.
  # OS를 올리고 싶으면 이 줄을 잠깐 빼고 의도적으로 교체할 것.
  lifecycle {
    ignore_changes = [ami]
  }
}

# 인스턴스를 교체해도(테라폼 재생성 등) IP가 바뀌지 않게 고정 — 가비아 DNS A레코드를
# 매번 다시 바꾸지 않아도 된다.
resource "aws_eip" "app" {
  instance = aws_instance.app.id
  domain   = "vpc"

  tags = {
    Name = "${var.project_name}-app"
  }
}
