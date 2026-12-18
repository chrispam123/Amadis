# El backend S3 existe fuera de este módulo. Derivar su ARN sin publicar la cuenta.
locals {
  plan_state_bucket = "arn:aws:s3:::${local.state_bucket_name}"
  plan_state_object = "${local.plan_state_bucket}/production/terraform.tfstate"
}

# El rol puede consultar la configuración, pero no desplegar ni escribir el estado.
resource "aws_iam_role_policy" "amadis_terraform_plan" {
  name = "amadis-terraform-plan"
  role = aws_iam_role.amadis_terraform_plan.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadBackendMetadata"
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetLifecycleConfiguration"]
        Resource = local.plan_state_bucket
      },
      {
        Sid      = "ReadProductionState"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = local.plan_state_object
      },
      # El bloqueo nativo de Terraform es el único objeto que puede borrar.
      {
        Sid      = "LockProductionState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${local.plan_state_object}.tflock"
      },
      # Publicar el plan y el ZIP por ejecución e intento, sin permiso de borrado.
      {
        Sid    = "PublishPrivatePlanInputs"
        Effect = "Allow"
        Action = "s3:PutObject"
        Resource = [
          "${local.plan_state_bucket}/${local.plans_prefix}*/*/terraform.tfplan",
          "${local.plan_state_bucket}/${local.plans_prefix}*/*/prop004_api.zip"
        ]
      },
      # Consultar propiedades de los buckets, sin leer vídeos ni archivos del sitio.
      {
        Sid    = "BucketConfiguration"
        Effect = "Allow"
        Action = [
          "s3:ListBucket", "s3:GetBucketLocation", "s3:GetBucketAcl", "s3:GetBucketCORS",
          "s3:GetBucketLogging", "s3:GetBucketObjectLockConfiguration", "s3:GetBucketPolicy",
          "s3:GetBucketPublicAccessBlock", "s3:GetBucketRequestPayment", "s3:GetBucketTagging",
          "s3:GetBucketVersioning", "s3:GetBucketWebsite", "s3:GetEncryptionConfiguration",
          "s3:GetLifecycleConfiguration", "s3:GetReplicationConfiguration", "s3:GetAccelerateConfiguration"
        ]
        Resource = [aws_s3_bucket.lab.arn, aws_s3_bucket.frontend.arn]
      },
      {
        Sid    = "ProjectRoles"
        Effect = "Allow"
        Action = ["iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListRoleTags"]
        Resource = [
          aws_iam_role.amadis_terraform_plan.arn, aws_iam_role.spot_fleet.arn,
          aws_iam_role.amadis_frontend_deploy.arn,
          # El ARN se conoce antes del alta y permite revisar el diff completo de IAM.
          "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/${aws_iam_role.amadis_terraform_apply.name}",
          aws_iam_role.ecs_instance.arn, aws_iam_role.job.arn, aws_iam_role.prop004_api.arn,
          aws_iam_role.prop004_scheduler_invoke.arn
        ]
      },
      {
        Sid      = "ProjectIdentity"
        Effect   = "Allow"
        Action   = ["iam:GetInstanceProfile", "iam:GetOpenIDConnectProvider", "iam:ListOpenIDConnectProviderTags"]
        Resource = [aws_iam_instance_profile.ecs_instance.arn, data.aws_iam_openid_connect_provider.github.arn]
      },
      # Estas consultas enumeran recursos y no necesitan acceso al contenido de los logs.
      {
        Sid      = "DiscoverIdentityAndLogs"
        Effect   = "Allow"
        Action   = ["iam:ListOpenIDConnectProviders", "logs:DescribeLogGroups"]
        Resource = "*"
      },
      {
        Sid    = "RegionalInventory"
        Effect = "Allow"
        Action = [
          "ec2:DescribeAvailabilityZones", "ec2:DescribeVpcs", "ec2:DescribeVpcAttribute",
          "ec2:DescribeInternetGateways", "ec2:DescribeRouteTables", "ec2:DescribeSubnets",
          "ec2:DescribeSecurityGroups", "ec2:DescribeSecurityGroupRules", "ec2:DescribeNetworkAcls",
          "batch:DescribeComputeEnvironments", "batch:DescribeJobQueues", "batch:DescribeJobDefinitions"
        ]
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
      },
      {
        Sid    = "ApplicationConfiguration"
        Effect = "Allow"
        Action = [
          "ecr:DescribeRepositories", "ecr:ListTagsForResource", "logs:ListTagsForResource", "logs:ListTagsLogGroup",
          "lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:GetPolicy", "lambda:ListVersionsByFunction",
          "lambda:GetFunctionCodeSigningConfig", "lambda:ListTags", "dynamodb:DescribeTable",
          "dynamodb:DescribeTimeToLive", "dynamodb:DescribeContinuousBackups", "dynamodb:ListTagsOfResource",
          "events:DescribeRule", "events:ListTargetsByRule", "events:ListTagsForResource",
          "scheduler:GetScheduleGroup", "scheduler:ListTagsForResource", "batch:ListTagsForResource"
        ]
        Resource = [
          aws_ecr_repository.diagnostic.arn, aws_lambda_function.prop004_api.arn,
          aws_cloudwatch_log_group.batch.arn, aws_cloudwatch_log_group.prop004_api.arn,
          aws_dynamodb_table.prop004_jobs.arn, aws_cloudwatch_event_rule.prop004_batch_terminal.arn,
          aws_scheduler_schedule_group.prop004_capacity.arn, aws_batch_compute_environment.gpu.arn,
          aws_batch_compute_environment.gpu_ondemand.arn, aws_batch_job_queue.gpu.arn,
          aws_batch_job_queue.gpu_ondemand.arn, aws_batch_job_definition.probe.arn,
          aws_batch_job_definition.torch_probe.arn, aws_batch_job_definition.propainter.arn,
          aws_batch_job_definition.propainter_fresa.arn
        ]
      },
      {
        Sid      = "HttpApi"
        Effect   = "Allow"
        Action   = ["apigateway:GET"]
        Resource = [aws_apigatewayv2_api.prop004.arn, "${aws_apigatewayv2_api.prop004.arn}/*"]
      },
      {
        Sid    = "EdgeConfiguration"
        Effect = "Allow"
        Action = [
          "cloudfront:GetDistribution", "cloudfront:GetDistributionConfig", "cloudfront:ListTagsForResource",
          "cloudfront:GetCachePolicy", "cloudfront:GetOriginAccessControl", "wafv2:GetWebACL", "wafv2:ListTagsForResource"
        ]
        Resource = [
          aws_cloudfront_distribution.frontend.arn, aws_wafv2_web_acl.frontend_api.arn,
          "arn:aws:cloudfront::${data.aws_caller_identity.current.account_id}:cache-policy/${aws_cloudfront_cache_policy.frontend.id}",
          "arn:aws:cloudfront::${data.aws_caller_identity.current.account_id}:origin-access-control/${aws_cloudfront_origin_access_control.frontend.id}"
        ]
      },
      {
        Sid      = "ProjectBudget"
        Effect   = "Allow"
        Action   = ["budgets:ViewBudget", "budgets:ListTagsForResource"]
        Resource = aws_budgets_budget.monthly.arn
      }
    ]
  })
}
