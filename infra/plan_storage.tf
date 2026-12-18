# CD-002.2: el bucket ya existe. S3 admite una configuración de ciclo de vida
# por bucket, por lo que cualquier regla futura deberá integrarse aquí.
locals {
  state_bucket_name = "amadis-tfstate-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  plans_prefix      = "plans/"
}

resource "aws_s3_bucket_lifecycle_configuration" "private_plans" {
  bucket = local.state_bucket_name

  # El estado y su bloqueo se encuentran bajo production/, fuera de este filtro.
  rule {
    id     = "expire-private-plans"
    status = "Enabled"

    filter {
      prefix = local.plans_prefix
    }

    # En un bucket versionado la primera expiración crea un marcador de borrado.
    expiration {
      days = 1
    }

    # La caducidad de la versión antigua cuenta desde que deja de ser la actual.
    noncurrent_version_expiration {
      noncurrent_days = 1
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  # Eliminar el marcador solo cuando ya no queden versiones del objeto.
  rule {
    id     = "remove-expired-plan-markers"
    status = "Enabled"

    filter {
      prefix = local.plans_prefix
    }

    expiration {
      expired_object_delete_marker = true
    }
  }

  lifecycle {
    precondition {
      condition     = local.plans_prefix == "plans/" && !startswith(local.plan_state_object, "${local.plan_state_bucket}/${local.plans_prefix}")
      error_message = "La caducidad debe limitarse a plans/ y excluir el estado de producción."
    }
  }
}
