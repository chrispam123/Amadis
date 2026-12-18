# CD-001.1: el job de publicación usa el proveedor GitHub OIDC ya existente.
# Al usar un entorno, el sujeto identifica production y ref restringe la rama.
resource "aws_iam_role" "amadis_frontend_deploy" {
  name        = "amadis-github-actions-frontend-deploy"
  description = "Publish the Amadis frontend from GitHub Actions production"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = data.aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:chrispam123@17833389/Amadis@1500713846:environment:production"
          "token.actions.githubusercontent.com:ref" = "refs/heads/main"
        }
      }
    }]
  })

  tags = {
    Project     = "Amadis"
    Environment = "production"
  }
}

resource "aws_iam_role_policy" "amadis_frontend_deploy" {
  name = "amadis-frontend-publish"
  role = aws_iam_role.amadis_frontend_deploy.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # Publicar con aws s3 cp y verificar los objetos conocidos con HeadObject.
      # Subir assets primero e index.html al final, sin listar ni borrar versiones.
      {
        Sid    = "PublishAndVerifyFrontend"
        Effect = "Allow"
        Action = ["s3:PutObject", "s3:GetObject"]
        Resource = [
          "${aws_s3_bucket.frontend.arn}/assets/*",
          "${aws_s3_bucket.frontend.arn}/index.html"
        ]
      },
      # Permitir crear la invalidación y esperar a que termine en esta distribución.
      {
        Sid      = "InvalidateFrontendCache"
        Effect   = "Allow"
        Action   = ["cloudfront:CreateInvalidation", "cloudfront:GetInvalidation"]
        Resource = aws_cloudfront_distribution.frontend.arn
      }
    ]
  })
}
