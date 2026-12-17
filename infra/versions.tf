terraform {
  required_version = ">= 1.10.0"

  # El bucket y el perfil se configuran durante init, fuera de Git.
  backend "s3" {
    key          = "production/terraform.tfstate"
    region       = "eu-south-2"
    encrypt      = true
    use_lockfile = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.68"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

# En CI el perfil vacío permite usar las credenciales temporales de OIDC.
# En local se mantiene el perfil definido en aws_profile.
locals {
  provider_profile = var.aws_profile == "" ? null : var.aws_profile
}

provider "aws" {
  profile = local.provider_profile
  region  = var.aws_region

  default_tags {
    tags = {
      Project     = "PROP-001"
      Environment = "tracer"
      ManagedBy   = "Terraform"
    }
  }
}

# CloudFront-scoped WAF resources must be managed from us-east-1, regardless
# of the region used by the API, S3 bucket, Lambda and Batch environment.
provider "aws" {
  alias   = "us_east_1"
  profile = local.provider_profile
  region  = "us-east-1"
}
