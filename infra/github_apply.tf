# CD-002.3: el entorno de infraestructura debe exigir aprobación en GitHub.
# El sujeto identifica el entorno y la condición ref exige la rama main.
resource "aws_iam_role" "amadis_terraform_apply" {
  name        = "amadis-github-actions-terraform-apply"
  description = "Amadis production Terraform apply via GitHub OIDC"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = data.aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:chrispam123@17833389/Amadis@1500713846:environment:infrastructure-production"
          "token.actions.githubusercontent.com:ref" = "refs/heads/main"
        }
      }
    }]
  })

  tags = {
    Project     = "Amadis"
    Environment = "infrastructure-production"
  }
}

# El primer Apply utilizará un plan guardado. Ampliar por operación y recurso.
resource "aws_iam_role_policy" "amadis_terraform_apply" {
  name = "amadis-terraform-apply"
  role = aws_iam_role.amadis_terraform_apply.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "DiscoverWorkspaces"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = local.plan_state_bucket
      },
      # Puede actualizar el estado de producción. Solo el bloqueo admite borrado.
      {
        Sid      = "UpdateProductionState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = local.plan_state_object
      },
      {
        Sid      = "LockProductionState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${local.plan_state_object}.tflock"
      },
      # Descargar por VersionId los dos archivos del intento aprobado.
      # El workflow deberá verificar su SHA-256 antes de ejecutar Terraform.
      {
        Sid    = "ReadVersionedPlanInputs"
        Effect = "Allow"
        Action = "s3:GetObjectVersion"
        Resource = [
          "${local.plan_state_bucket}/${local.plans_prefix}*/*/terraform.tfplan",
          "${local.plan_state_bucket}/${local.plans_prefix}*/*/prop004_api.zip"
        ]
      },
      # El proveedor consulta los grupos por región al refrescar el recurso.
      {
        Sid       = "DiscoverRegionalLogGroups"
        Effect    = "Allow"
        Action    = "logs:DescribeLogGroups"
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
      },
      {
        Sid      = "ReadApiLogTags"
        Effect   = "Allow"
        Action   = ["logs:ListTagsForResource", "logs:ListTagsLogGroup"]
        Resource = aws_cloudwatch_log_group.prop004_api.arn
      },
      # Primera prueba: permitir exclusivamente la etiqueta AmadisApplyProbe=verified.
      {
        Sid      = "TagApiLogGroupForProbe"
        Effect   = "Allow"
        Action   = "logs:TagResource"
        Resource = aws_cloudwatch_log_group.prop004_api.arn
        Condition = {
          StringEquals                = { "aws:RequestTag/AmadisApplyProbe" = "verified" }
          "ForAllValues:StringEquals" = { "aws:TagKeys" = ["AmadisApplyProbe"] }
          Null                        = { "aws:TagKeys" = "false" }
        }
      }
    ]
  })
}
