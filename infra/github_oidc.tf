# CI-004.1: consultar el proveedor compartido sin gestionar su ciclo de vida.
data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

# STS GetCallerIdentity funciona sin políticas de permisos adjuntas.
# Este rol solo se utilizará para probar la autenticación de Amadís.
resource "aws_iam_role" "amadis_github_oidc_probe" {
  name        = "amadis-github-actions-oidc-probe"
  description = "Amadis GitHub Actions OIDC identity check"

  # Exigir la audiencia de STS y el sujeto exacto de main, sin comodines.
  # Los números son los ID públicos del propietario y del repositorio en GitHub.
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = data.aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:chrispam123@17833389/Amadis@1500713846:ref:refs/heads/main"
        }
      }
    }]
  })

  tags = {
    Project     = "Amadis"
    Environment = "ci"
  }
}
