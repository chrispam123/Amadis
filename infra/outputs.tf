output "aws_account_id" {
  description = "Cuenta AWS detectada por el perfil configurado."
  value       = data.aws_caller_identity.current.account_id
}

output "aws_region" {
  value = var.aws_region
}

output "ecr_repository_url" {
  value = aws_ecr_repository.diagnostic.repository_url
}

output "s3_bucket_name" {
  value = aws_s3_bucket.lab.bucket
}

output "batch_job_queue" {
  value = aws_batch_job_queue.gpu.arn
}

output "batch_job_definition" {
  value = aws_batch_job_definition.probe.arn
}

# ARN de la definición PROP-002, para consultarla o enviarla con AWS CLI.
output "batch_torch_job_definition" {
  value = aws_batch_job_definition.torch_probe.arn
}

# ARN of the PROP-003 definition, for inspection and a single-job submission.
output "batch_propainter_job_definition" {
  value = aws_batch_job_definition.propainter.arn
}

# ARN de PROP-004 para fresa, configurado con fragmentos de 50 fotogramas.
output "batch_propainter_fresa_job_definition" {
  value = aws_batch_job_definition.propainter_fresa.arn
}

output "cloudwatch_log_group" {
  value = aws_cloudwatch_log_group.batch.name
}

# CloudFront serves the static UI; the S3 bucket itself remains private.
output "prop004_frontend_url" {
  description = "HTTPS URL de la interfaz estática PROP-004."
  value       = "https://${aws_cloudfront_distribution.frontend.domain_name}"
}

output "prop004_frontend_bucket" {
  description = "Bucket privado donde se publicará frontend/dist/."
  value       = aws_s3_bucket.frontend.bucket
}

output "prop004_frontend_distribution_id" {
  description = "ID de la distribución CloudFront del frontend PROP-004."
  value       = aws_cloudfront_distribution.frontend.id
}

# Public entry point is CloudFront; API Gateway itself requires the private origin header.
output "prop004_api_url" {
  description = "Same-origin API path served through the protected CloudFront distribution."
  value       = "https://${aws_cloudfront_distribution.frontend.domain_name}/api"
}

output "prop004_daily_job_limit" {
  description = "Maximum accepted web jobs per Europe/Madrid calendar day."
  value       = var.prop004_daily_job_limit
}
