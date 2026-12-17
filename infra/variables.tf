variable "aws_profile" {
  description = "Nombre del perfil local de AWS CLI. No se guardan credenciales en Terraform."
  type        = string
  default     = "gpu"
}

variable "aws_region" {
  description = "Región acordada para PROP-001."
  type        = string
  default     = "eu-south-2"
}

variable "monthly_budget_usd" {
  description = "Umbral mensual de aviso de gasto; el aviso no detiene recursos."
  type        = number
  default     = 10

  validation {
    condition     = var.monthly_budget_usd >= 1
    error_message = "El presupuesto mensual debe ser al menos 1 USD."
  }
}

variable "budget_email" {
  description = "Correo que recibirá el aviso mensual de AWS Budgets. Obligatorio antes de desplegar."
  type        = string

  validation {
    condition     = can(regex("^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$", var.budget_email))
    error_message = "Indica una dirección de correo válida para recibir el aviso presupuestario."
  }
}

variable "job_timeout_seconds" {
  description = "Tiempo máximo del trabajo de diagnóstico."
  type        = number
  default     = 600

  validation {
    condition     = var.job_timeout_seconds >= 60 && var.job_timeout_seconds <= 3600
    error_message = "El timeout debe estar entre 60 y 3600 segundos."
  }
}

# Keep the application-wide daily cap in Terraform so it is visible in plans.
variable "prop004_daily_job_limit" {
  description = "Maximum PROP-004 jobs accepted across all visitors per Madrid calendar day."
  type        = number
  default     = 10

  validation {
    condition     = var.prop004_daily_job_limit >= 1 && var.prop004_daily_job_limit <= 100
    error_message = "The daily job limit must be between 1 and 100."
  }
}

# Presigned S3 POST policies enforce these byte limits even if the browser UI is bypassed.
variable "prop004_max_video_bytes" {
  description = "Maximum uploaded MP4 size in bytes for PROP-004."
  type        = number
  default     = 52428800
}

variable "prop004_max_mask_bytes" {
  description = "Maximum uploaded PNG mask size in bytes for PROP-004."
  type        = number
  default     = 1048576
}
