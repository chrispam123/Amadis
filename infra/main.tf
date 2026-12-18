data "aws_caller_identity" "current" {}
data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  # PROP-001 carga su entrada manualmente solo cuando se repite el diagnóstico.
  probe_key = "input/probe.txt"

  name_prefix          = "prop001-tracer"
  bucket_name          = "${local.name_prefix}-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  frontend_bucket_name = "prop004-frontend-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  subnet_cidrs         = ["10.42.0.0/20", "10.42.16.0/20", "10.42.32.0/20"]
  az_names             = slice(data.aws_availability_zones.available.names, 0, 3)
}

# The API origin secret is injected only by CloudFront. Direct calls to the
# public API Gateway hostname are rejected by Lambda before any work is done.
resource "random_password" "api_origin_secret" {
  length  = 48
  special = false
}

# Package the small standard-library/boto3 Lambda source reproducibly at plan time.
data "archive_file" "prop004_api" {
  type        = "zip"
  source_dir  = "${path.module}/lambda"
  output_path = "${path.module}/prop004_api.zip"
  # Normalizar los permisos internos del ZIP entre Windows y el runner Linux.
  output_file_mode = "0644"
  # Evita que la caché local de Python cambie el ZIP de Lambda en CI.
  excludes = ["__pycache__", "**/__pycache__/**", "**/*.pyc"]
}

resource "aws_vpc" "lab" {
  cidr_block           = "10.42.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${local.name_prefix}-vpc" }
}

resource "aws_internet_gateway" "lab" {
  vpc_id = aws_vpc.lab.id
  tags   = { Name = "${local.name_prefix}-igw" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.lab.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.lab.id
  }

  tags = { Name = "${local.name_prefix}-public" }
}

resource "aws_subnet" "public" {
  count                   = 3
  vpc_id                  = aws_vpc.lab.id
  cidr_block              = local.subnet_cidrs[count.index]
  availability_zone       = local.az_names[count.index]
  map_public_ip_on_launch = true

  tags = { Name = "${local.name_prefix}-public-${count.index + 1}" }
}

resource "aws_route_table_association" "public" {
  count          = 3
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_security_group" "batch" {
  name        = "${local.name_prefix}-batch"
  description = "Sin trafico entrante; salida HTTPS necesaria para AWS y ECR."
  vpc_id      = aws_vpc.lab.id

  egress {
    description = "HTTPS de salida para ECS, ECR, S3 y CloudWatch"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${local.name_prefix}-batch" }
}

resource "aws_s3_bucket" "lab" {
  bucket        = local.bucket_name
  force_destroy = false
  tags          = { Name = local.name_prefix }
}

resource "aws_s3_bucket_public_access_block" "lab" {
  bucket                  = aws_s3_bucket.lab.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lab" {
  bucket = aws_s3_bucket.lab.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lab" {
  bucket = aws_s3_bucket.lab.id

  rule {
    id     = "expire-tracer-data-after-seven-days"
    status = "Enabled"

    filter {}

    expiration {
      days = 7
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

# Browser uploads go directly to S3 through short-lived presigned POST forms.
# This CORS rule permits only the CloudFront site, not arbitrary websites.
resource "aws_s3_bucket_cors_configuration" "lab_uploads" {
  bucket = aws_s3_bucket.lab.id

  cors_rule {
    allowed_methods = ["POST"]
    # localhost is for an explicitly configured Vite proxy; S3 still enforces
    # a valid, short-lived signed policy for every upload.
    allowed_origins = ["https://${aws_cloudfront_distribution.frontend.domain_name}", "http://localhost:5173"]
    allowed_headers = ["*"]
    expose_headers  = ["ETag"]
    max_age_seconds = 300
  }
}

# PROP-004 frontend is hosted separately from experiment inputs and outputs.
# This bucket stores only the compiled static site; it is never made public.
resource "aws_s3_bucket" "frontend" {
  bucket        = local.frontend_bucket_name
  force_destroy = false

  tags = { Name = "prop004-frontend" }
}

# Keep all public S3 access paths disabled; the CloudFront origin identity below
# is the only reader granted access by the bucket policy.
resource "aws_s3_bucket_public_access_block" "frontend" {
  bucket                  = aws_s3_bucket.frontend.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Encrypt the compiled website files at rest using S3-managed encryption.
resource "aws_s3_bucket_server_side_encryption_configuration" "frontend" {
  bucket = aws_s3_bucket.frontend.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# CloudFront signs requests to the private S3 REST endpoint with SigV4.
resource "aws_cloudfront_origin_access_control" "frontend" {
  name                              = "prop004-frontend-oac"
  description                       = "Private S3 access for the PROP-004 static frontend"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# A short cache window makes small prototype updates visible quickly without
# requiring a manual CloudFront invalidation after every upload.
resource "aws_cloudfront_cache_policy" "frontend" {
  name        = "prop004-frontend-short-cache"
  comment     = "Five-minute cache for the PROP-004 prototype frontend"
  default_ttl = 300
  max_ttl     = 300
  min_ttl     = 0

  parameters_in_cache_key_and_forwarded_to_origin {
    enable_accept_encoding_brotli = true
    enable_accept_encoding_gzip   = true

    cookies_config {
      cookie_behavior = "none"
    }

    headers_config {
      header_behavior = "none"
    }

    query_strings_config {
      query_string_behavior = "none"
    }
  }
}

# The site is delivered over HTTPS from CloudFront; viewers cannot read S3
# directly. PriceClass_100 limits edge locations to North America and Europe.
resource "aws_cloudfront_distribution" "frontend" {
  enabled             = true
  is_ipv6_enabled     = true
  comment             = "PROP-004 static frontend"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"

  origin {
    domain_name              = aws_s3_bucket.frontend.bucket_regional_domain_name
    origin_id                = "prop004-frontend-s3-origin"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # API traffic shares the CloudFront hostname, so the same WAF rules protect
  # both the static site and API requests. Lambda rejects direct-origin calls.
  origin {
    domain_name = replace(aws_apigatewayv2_api.prop004.api_endpoint, "https://", "")
    origin_id   = "prop004-api-origin"

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }

    custom_header {
      name  = "X-Prop004-Edge-Secret"
      value = random_password.api_origin_secret.result
    }
  }

  # Disable caching and forward request data for API calls; the API creates
  # per-request presigned URLs and job status responses.
  ordered_cache_behavior {
    path_pattern             = "/api/*"
    target_origin_id         = "prop004-api-origin"
    viewer_protocol_policy   = "https-only"
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad" # AWS managed CachingDisabled
    origin_request_policy_id = "b689b0a8-53d0-40ab-baf2-68738e2966ac" # AWS managed AllViewerExceptHostHeader
  }

  default_cache_behavior {
    target_origin_id       = "prop004-frontend-s3-origin"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD", "OPTIONS"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = aws_cloudfront_cache_policy.frontend.id
    compress               = true
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
    # CloudFront enforces TLSv1 when using its default *.cloudfront.net certificate.
    minimum_protocol_version = "TLSv1"
  }

  web_acl_id = aws_wafv2_web_acl.frontend_api.arn

  tags = { Name = "prop004-frontend" }
}

# Only this CloudFront distribution can read objects from the private site bucket.
resource "aws_s3_bucket_policy" "frontend" {
  bucket = aws_s3_bucket.frontend.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowCloudFrontReadOnly"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = ["s3:GetObject"]
      Resource  = "${aws_s3_bucket.frontend.arn}/*"
      Condition = {
        StringEquals = {
          "AWS:SourceArn" = aws_cloudfront_distribution.frontend.arn
        }
      }
    }]
  })
}

resource "aws_ecr_repository" "diagnostic" {
  name                 = "${local.name_prefix}-diagnostic"
  image_tag_mutability = "MUTABLE"
  force_delete         = false

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_cloudwatch_log_group" "batch" {
  name              = "/aws/batch/${local.name_prefix}"
  retention_in_days = 7
}

resource "aws_iam_role" "spot_fleet" {
  name = "${local.name_prefix}-spot-fleet"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "spotfleet.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "spot_fleet" {
  role       = aws_iam_role.spot_fleet.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEC2SpotFleetTaggingRole"
}

resource "aws_iam_role" "ecs_instance" {
  name = "${local.name_prefix}-ecs-instance"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ecs_instance" {
  role       = aws_iam_role.ecs_instance.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEC2ContainerServiceforEC2Role"
}

resource "aws_iam_instance_profile" "ecs_instance" {
  name = "${local.name_prefix}-ecs-instance"
  role = aws_iam_role.ecs_instance.name
}

resource "aws_iam_role_policy" "ecs_logs" {
  name = "${local.name_prefix}-logs"
  role = aws_iam_role.ecs_instance.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${aws_cloudwatch_log_group.batch.arn}:*"
    }]
  })
}

resource "aws_iam_role_policy" "ecs_ecr_pull" {
  name = "${local.name_prefix}-ecr-pull"
  role = aws_iam_role.ecs_instance.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchGetImage"
        ]
        Resource = aws_ecr_repository.diagnostic.arn
      }
    ]
  })
}

resource "aws_iam_role" "job" {
  name = "${local.name_prefix}-job"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "job_s3" {
  name = "${local.name_prefix}-s3-probe"
  role = aws_iam_role.job.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = ["s3:GetObject", "s3:PutObject"]
      Resource = [
        "${aws_s3_bucket.lab.arn}/${local.probe_key}",
        # PROP-003 reads only its marked video and fixed mask from this input prefix.
        "${aws_s3_bucket.lab.arn}/input/prop003/*",
        # Las entradas del vídeo real de PROP-004 quedan separadas de las pruebas sintéticas.
        "${aws_s3_bucket.lab.arn}/input/prop004/fresa/*",
        # Jobs submitted by the website read only their isolated incoming prefix.
        "${aws_s3_bucket.lab.arn}/incoming/web/*",
        # Existing probes and all ProPainter runs write outputs under this prefix.
        "${aws_s3_bucket.lab.arn}/output/*"
      ]
    }]
  })
}

resource "aws_batch_compute_environment" "gpu" {
  name  = "${local.name_prefix}-gpu"
  type  = "MANAGED"
  state = "ENABLED"

  compute_resources {
    type                = "SPOT"
    allocation_strategy = "SPOT_PRICE_CAPACITY_OPTIMIZED"
    min_vcpus           = 0
    max_vcpus           = 4
    instance_type       = ["g6.xlarge"]
    subnets             = aws_subnet.public[*].id
    security_group_ids  = [aws_security_group.batch.id]
    instance_role       = aws_iam_instance_profile.ecs_instance.arn
    spot_iam_fleet_role = aws_iam_role.spot_fleet.arn

    ec2_configuration {
      image_type = "ECS_AL2023_NVIDIA"
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.spot_fleet,
    aws_iam_role_policy_attachment.ecs_instance,
    aws_iam_role_policy.ecs_logs,
    aws_iam_role_policy.ecs_ecr_pull
  ]
}

resource "aws_batch_job_queue" "gpu" {
  name     = "${local.name_prefix}-gpu"
  state    = "ENABLED"
  priority = 1

  compute_environment_order {
    order               = 1
    compute_environment = aws_batch_compute_environment.gpu.arn
  }
}

# Respaldo On-Demand de la misma GPU cuando Spot no consigue capacidad.
resource "aws_batch_compute_environment" "gpu_ondemand" {
  name  = "${local.name_prefix}-gpu-ondemand"
  type  = "MANAGED"
  state = "ENABLED"

  compute_resources {
    type                = "EC2"
    allocation_strategy = "BEST_FIT"
    min_vcpus           = 0
    max_vcpus           = 4
    instance_type       = ["g6.xlarge"]
    subnets             = aws_subnet.public[*].id
    security_group_ids  = [aws_security_group.batch.id]
    instance_role       = aws_iam_instance_profile.ecs_instance.arn

    ec2_configuration {
      image_type = "ECS_AL2023_NVIDIA"
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.ecs_instance,
    aws_iam_role_policy.ecs_logs,
    aws_iam_role_policy.ecs_ecr_pull
  ]
}

resource "aws_batch_job_queue" "gpu_ondemand" {
  name     = "${local.name_prefix}-gpu-ondemand"
  state    = "ENABLED"
  priority = 1

  compute_environment_order {
    order               = 1
    compute_environment = aws_batch_compute_environment.gpu_ondemand.arn
  }
}

resource "aws_batch_job_definition" "probe" {
  name = "${local.name_prefix}-gpu-s3-probe"
  type = "container"

  retry_strategy {
    attempts = 3 # intento inicial + dos reintentos
  }

  timeout {
    attempt_duration_seconds = var.job_timeout_seconds
  }

  container_properties = jsonencode({
    image      = "${aws_ecr_repository.diagnostic.repository_url}:alpha001"
    jobRoleArn = aws_iam_role.job.arn
    command    = ["python3", "/app/diagnostic.py"]
    resourceRequirements = [
      { type = "VCPU", value = "1" },
      { type = "MEMORY", value = "1024" },
      { type = "GPU", value = "1" }
    ]
    environment = [
      { name = "AWS_REGION", value = var.aws_region },
      { name = "INPUT_BUCKET", value = aws_s3_bucket.lab.bucket },
      { name = "INPUT_KEY", value = local.probe_key },
      { name = "OUTPUT_PREFIX", value = "output/" }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.batch.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "probe"
      }
    }
    readonlyRootFilesystem = true
    privileged             = false
  })
}

# PROP-002 añade una plantilla de trabajo independiente para comprobar PyTorch + CUDA.
# Reutiliza la cola, el entorno GPU, el rol IAM, el repositorio ECR y los logs ya creados.
# Esta definición no arranca recursos por sí sola: la GPU Spot se solicita al enviar el job.
resource "aws_batch_job_definition" "torch_probe" {
  name = "prop002-torch-probe"
  type = "container"

  # Una sola ejecución: evita reintentos automáticos que podrían volver a solicitar la GPU.
  retry_strategy {
    attempts = 1
  }

  # Límite de duración por intento: 10 minutos para el diagnóstico pequeño.
  timeout {
    attempt_duration_seconds = 600
  }

  container_properties = jsonencode({
    # Etiqueta distinta de alpha001 para conservar PROP-001 como imagen de referencia.
    image      = "${aws_ecr_repository.diagnostic.repository_url}:prop002-torch"
    jobRoleArn = aws_iam_role.job.arn
    command    = ["python3", "/app/torch_probe.py"]

    # PROP-002 reserva 1 vCPU, 2 GiB de RAM y la GPU L4 completa.
    resourceRequirements = [
      { type = "VCPU", value = "1" },
      { type = "MEMORY", value = "2048" },
      { type = "GPU", value = "1" }
    ]

    # El diagnóstico guarda su informe en el mismo bucket de laboratorio que PROP-001.
    environment = [
      { name = "AWS_REGION", value = var.aws_region },
      { name = "OUTPUT_BUCKET", value = aws_s3_bucket.lab.bucket },
      { name = "OUTPUT_PREFIX", value = "output/prop002/" }
    ]

    # Separar el prefijo hace fácil distinguir los logs de PROP-002 de los de PROP-001.
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.batch.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "prop002-torch"
      }
    }
    readonlyRootFilesystem = true
    privileged             = false
  })
}

# PROP-003 is independent and reuses the tested queue, GPU environment, roles, ECR repository and logs.
resource "aws_batch_job_definition" "propainter" {
  name = "prop003-propainter"
  type = "container"

  # A single attempt avoids an automatic second GPU request after failure or Spot interruption.
  retry_strategy {
    attempts = 1
  }

  # Allow time for startup, S3 transfer and the first short synthetic inference.
  timeout {
    attempt_duration_seconds = 1200
  }

  container_properties = jsonencode({
    # This tag is built and pushed from the local PC; Batch pulls it with the EC2 instance role.
    image      = "${aws_ecr_repository.diagnostic.repository_url}:prop003-propainter"
    jobRoleArn = aws_iam_role.job.arn

    # Reserve 2 vCPU, 8 GiB RAM and one complete GPU for this video inference.
    resourceRequirements = [
      { type = "VCPU", value = "2" },
      { type = "MEMORY", value = "8192" },
      { type = "GPU", value = "1" }
    ]

    # These exact S3 keys keep the inference inputs explicit and exclude the clean reference.
    environment = [
      { name = "AWS_REGION", value = var.aws_region },
      { name = "INPUT_BUCKET", value = aws_s3_bucket.lab.bucket },
      { name = "OUTPUT_BUCKET", value = aws_s3_bucket.lab.bucket },
      { name = "INPUT_VIDEO_KEY", value = "input/prop003/marked_input.mp4" },
      { name = "INPUT_MASK_KEY", value = "input/prop003/mark_mask.png" },
      { name = "OUTPUT_PREFIX", value = "output/prop003/" }
    ]

    # This writable volume holds downloaded inputs and results on temporary EC2 disk.
    volumes = [
      { name = "prop003-scratch" }
    ]
    mountPoints = [
      {
        sourceVolume  = "prop003-scratch"
        containerPath = "/tmp/prop003"
        readOnly      = false
      }
    ]

    # Give PROP-003 its own CloudWatch log stream prefix.
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.batch.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "prop003-propainter"
      }
    }

    # Keep the container filesystem read-only except for the scratch mount above.
    readonlyRootFilesystem = true
    privileged             = false
  })
}

# PROP-004 procesa fresa con etiqueta, entradas y salidas propias.
# La definición PROP-003 anterior se conserva como referencia de la prueba sintética.
resource "aws_batch_job_definition" "propainter_fresa" {
  name = "prop004-fresa-propainter"
  type = "container"

  retry_strategy {
    attempts = 1
  }

  timeout {
    attempt_duration_seconds = 1200
  }

  container_properties = jsonencode({
    # This website-enabled tag will contain the runner's server-side media checks.
    image      = "${aws_ecr_repository.diagnostic.repository_url}:prop004-web-v1"
    jobRoleArn = aws_iam_role.job.arn

    # Se conserva la capacidad GPU ya aprobada para esta primera prueba con vídeo real.
    resourceRequirements = [
      { type = "VCPU", value = "2" },
      { type = "MEMORY", value = "12288" },
      { type = "GPU", value = "1" }
    ]

    # Esta prueba entrega el original 1280x720: el contenedor crea copias de trabajo reducidas.
    environment = [
      { name = "AWS_REGION", value = var.aws_region },
      { name = "INPUT_BUCKET", value = aws_s3_bucket.lab.bucket },
      { name = "OUTPUT_BUCKET", value = aws_s3_bucket.lab.bucket },
      { name = "INPUT_VIDEO_KEY", value = "input/prop004/fresa/fresa.mp4" },
      { name = "INPUT_MASK_KEY", value = "input/prop004/fresa/mark_mask.png" },
      { name = "OUTPUT_PREFIX", value = "output/prop004/fresa/auto_resize/" },
      { name = "EXPERIMENT_NAME", value = "PROP-004-fresa-auto-resize" },
      { name = "SUBVIDEO_LENGTH", value = "30" },
      { name = "MAX_PROCESS_WIDTH", value = "640" },
      { name = "MAX_PROCESS_HEIGHT", value = "360" }
    ]

    volumes = [
      { name = "prop003-scratch" }
    ]
    mountPoints = [
      {
        sourceVolume  = "prop003-scratch"
        containerPath = "/tmp/prop003"
        readOnly      = false
      }
    ]

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.batch.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "prop004-fresa-propainter"
      }
    }

    readonlyRootFilesystem = true
    privileged             = false
  })
}

# One DynamoDB item per upload/job, plus conditional daily-counter and active-job
# items, enforces quotas atomically across concurrent Lambda invocations.
resource "aws_dynamodb_table" "prop004_jobs" {
  name         = "prop004-jobs-${data.aws_caller_identity.current.account_id}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  # Expired upload/job records and daily counters are cleaned up automatically.
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  server_side_encryption {
    enabled = true
  }

  tags = { Name = "prop004-jobs" }
}

# API handler runs outside the GPU VPC and uses only scoped S3, Batch and table permissions.
resource "aws_iam_role" "prop004_api" {
  name = "prop004-api-${data.aws_caller_identity.current.account_id}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "prop004_api_logs" {
  role       = aws_iam_role.prop004_api.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# EventBridge Scheduler stores the one-time Spot and On-Demand deadline checks
# here; the schedules themselves are created per job by the API Lambda.
resource "aws_scheduler_schedule_group" "prop004_capacity" {
  name = "prop004-capacity"
}

# Scheduler assumes this role only for schedules in the PROP-004 group, then
# invokes the same Lambda that serves API requests and Batch terminal events.
resource "aws_iam_role" "prop004_scheduler_invoke" {
  name = "prop004-scheduler-invoke-${data.aws_caller_identity.current.account_id}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { ArnEquals = { "aws:SourceArn" = aws_scheduler_schedule_group.prop004_capacity.arn } }
    }]
  })
}

resource "aws_iam_role_policy" "prop004_scheduler_invoke" {
  name = "prop004-scheduler-invoke-api"
  role = aws_iam_role.prop004_scheduler_invoke.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = [aws_lambda_function.prop004_api.arn]
    }]
  })
}

resource "aws_iam_role_policy" "prop004_api_access" {
  name = "prop004-api-limited-access"
  role = aws_iam_role.prop004_api.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = ["s3:PutObject", "s3:GetObject"]
        Resource = [
          "${aws_s3_bucket.lab.arn}/incoming/web/*",
          "${aws_s3_bucket.lab.arn}/output/web/*"
        ]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [aws_s3_bucket.lab.arn]
        Condition = {
          StringLike = { "s3:prefix" = ["output/web/*"] }
        }
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:TransactWriteItems"]
        Resource = [aws_dynamodb_table.prop004_jobs.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["batch:SubmitJob"]
        Resource = [aws_batch_job_queue.gpu.arn, aws_batch_job_queue.gpu_ondemand.arn, aws_batch_job_definition.propainter_fresa.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["batch:CancelJob"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["batch:DescribeJobs", "batch:ListJobs"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["scheduler:CreateSchedule"]
        Resource = ["arn:aws:scheduler:${var.aws_region}:${data.aws_caller_identity.current.account_id}:schedule/${aws_scheduler_schedule_group.prop004_capacity.name}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = [aws_iam_role.prop004_scheduler_invoke.arn]
        Condition = {
          StringEquals = { "iam:PassedToService" = "scheduler.amazonaws.com" }
        }
      }
    ]
  })
}

resource "aws_cloudwatch_log_group" "prop004_api" {
  name              = "/aws/lambda/prop004-api"
  retention_in_days = 7

  # CD-002.7: cambio autorizado para probar el despliegue desde GitHub Actions.
  tags = {
    AmadisApplyProbe = "verified"
  }
}

# ZIP packaging keeps the Lambda source in the repository and avoids runtime installs.
resource "aws_lambda_function" "prop004_api" {
  function_name    = "prop004-api"
  role             = aws_iam_role.prop004_api.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.prop004_api.output_path
  source_code_hash = data.archive_file.prop004_api.output_base64sha256
  timeout          = 30
  memory_size      = 512

  environment {
    variables = {
      AWS_REGION_NAME             = var.aws_region
      BUCKET_NAME                 = aws_s3_bucket.lab.bucket
      JOBS_TABLE                  = aws_dynamodb_table.prop004_jobs.name
      BATCH_QUEUE                 = aws_batch_job_queue.gpu.arn
      BATCH_ONDEMAND_QUEUE        = aws_batch_job_queue.gpu_ondemand.arn
      BATCH_JOB_DEFINITION        = aws_batch_job_definition.propainter_fresa.arn
      CAPACITY_SCHEDULER_GROUP    = aws_scheduler_schedule_group.prop004_capacity.name
      CAPACITY_SCHEDULER_ROLE_ARN = aws_iam_role.prop004_scheduler_invoke.arn
      CAPACITY_CHECK_LAMBDA_ARN   = "arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:prop004-api"
      EDGE_ORIGIN_SECRET          = random_password.api_origin_secret.result
      DAILY_JOB_LIMIT             = tostring(var.prop004_daily_job_limit)
      MAX_VIDEO_BYTES             = tostring(var.prop004_max_video_bytes)
      MAX_MASK_BYTES              = tostring(var.prop004_max_mask_bytes)
      MAX_UPLOAD_INTENTS_PER_DAY  = "20"
      MAX_VIDEO_SECONDS           = "10"
      MAX_VIDEO_WIDTH             = "640"
      MAX_VIDEO_HEIGHT            = "360"
    }
  }

  depends_on = [aws_cloudwatch_log_group.prop004_api]
}

# HTTP API returns quickly after SubmitJob; the browser later polls the job route.
resource "aws_apigatewayv2_api" "prop004" {
  name          = "prop004-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "prop004_api" {
  api_id                 = aws_apigatewayv2_api.prop004.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.prop004_api.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "prop004_default" {
  api_id    = aws_apigatewayv2_api.prop004.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.prop004_api.id}"
}

resource "aws_apigatewayv2_stage" "prop004_default" {
  api_id      = aws_apigatewayv2_api.prop004.id
  name        = "$default"
  auto_deploy = true

  # Keep incoming bursts small before Lambda; excess traffic is throttled at the API.
  default_route_settings {
    throttling_burst_limit = 2
    throttling_rate_limit  = 2
  }
}

resource "aws_lambda_permission" "prop004_api_gateway" {
  statement_id  = "AllowProp004HttpApiInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.prop004_api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.prop004.execution_arn}/*/*"
}

# WAF is attached to CloudFront (global scope), covering the UI and /api/* path.
resource "aws_wafv2_web_acl" "frontend_api" {
  provider = aws.us_east_1
  name     = "prop004-cloudfront"
  scope    = "CLOUDFRONT"

  default_action {
    allow {}
  }

  rule {
    name     = "limit-api-requests-per-ip"
    priority = 0

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit              = 100
        aggregate_key_type = "IP"

        scope_down_statement {
          byte_match_statement {
            search_string         = "/api/"
            positional_constraint = "STARTS_WITH"
            field_to_match {
              uri_path {}
            }
            text_transformation {
              priority = 0
              type     = "NONE"
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "Prop004ApiRateLimit"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "aws-managed-common-rules"
    priority = 1

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesCommonRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "Prop004CommonRules"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "Prop004CloudFrontWaf"
    sampled_requests_enabled   = true
  }
}

# Batch terminal-state events release the global active-job lock even if the
# visitor closes the page before the next status poll.
resource "aws_cloudwatch_event_rule" "prop004_batch_terminal" {
  name = "prop004-batch-terminal"
  event_pattern = jsonencode({
    source        = ["aws.batch"]
    "detail-type" = ["Batch Job State Change"]
    detail = {
      jobQueue = [aws_batch_job_queue.gpu.arn, aws_batch_job_queue.gpu_ondemand.arn]
      status   = ["SUCCEEDED", "FAILED", "CANCELLED"]
      jobName  = [{ prefix = "web-" }]
    }
  })
}

resource "aws_cloudwatch_event_target" "prop004_batch_terminal" {
  rule      = aws_cloudwatch_event_rule.prop004_batch_terminal.name
  target_id = "prop004-api-terminal-handler"
  arn       = aws_lambda_function.prop004_api.arn
}

resource "aws_lambda_permission" "prop004_batch_events" {
  statement_id  = "AllowProp004BatchEvents"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.prop004_api.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.prop004_batch_terminal.arn
}

resource "aws_budgets_budget" "monthly" {
  name         = "${local.name_prefix}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_email]
  }
}
