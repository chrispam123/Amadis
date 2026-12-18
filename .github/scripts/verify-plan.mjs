import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";

const env = process.env;
const run = env.GITHUB_RUN_ID;
const attempt = env.PLAN_ATTEMPT;
const role = "amadis-github-actions-terraform-apply";
const account = /^arn:aws:iam::([0-9]{12}):role\/amadis-github-actions-terraform-apply$/.exec(env.APPLY_ROLE_ARN)?.[1];
const files = [
  ["terraform.tfplan", env.PLAN_VERSION, env.PLAN_SHA256],
  ["prop004_api.zip", env.ZIP_VERSION, env.ZIP_SHA256],
];
let stage = "validación de los metadatos";

// Los errores y las respuestas de AWS pueden contener datos privados.
function aws(args) {
  const result = spawnSync("aws", [...args, "--output", "json", "--no-cli-pager"], {
    encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 90000,
  });
  if (result.status !== 0) throw new Error();
  return JSON.parse(result.stdout);
}

// La devolución de control mantiene vivos los archivos hasta terminar el despliegue.
export function withVerifiedPlan(consume) {
  if (env.GITHUB_ACTIONS !== "true" || !account || env.GITHUB_REPOSITORY !== "chrispam123/Amadis" ||
      env.GITHUB_REF !== "refs/heads/main" || env.GITHUB_EVENT_NAME !== "workflow_dispatch" ||
      !/^[a-f0-9]{40}$/.test(env.GITHUB_SHA) || env.PLAN_COMMIT !== env.GITHUB_SHA ||
      ![run, attempt, env.GITHUB_RUN_ATTEMPT].every(id => /^[1-9]\d*$/.test(id)) ||
      Number(attempt) > Number(env.GITHUB_RUN_ATTEMPT)) throw new Error();

  for (const [, version, hash] of files) {
    if (!version || version === "null" || !/^[A-Za-z0-9._+/=-]{1,1024}$/.test(version) ||
        !/^[a-f0-9]{64}$/.test(hash)) throw new Error();
  }

  stage = "comprobación de identidad OIDC";
  const session = "amadis-apply-" + run + "-" + env.GITHUB_RUN_ATTEMPT;
  const expected = "arn:aws:sts::" + account + ":assumed-role/" + role + "/" + session;
  if (aws(["sts", "get-caller-identity"]).Arn !== expected) throw new Error();

  // El directorio privado se elimina incluso si falla Terraform.
  process.umask(0o077);
  stage = "preparación del directorio temporal";
  const dir = mkdtempSync(join(tmpdir(), "amadis-apply-"));
  try {
    for (const [name, version, hash] of files) {
      stage = "descarga de la versión de " + name;
      const path = join(dir, name);
      const response = aws([
        "s3api", "get-object", "--region", "eu-south-2",
        "--bucket", "amadis-tfstate-" + account + "-eu-south-2",
        "--expected-bucket-owner", account, "--key", "plans/" + run + "/" + attempt + "/" + name,
        "--version-id=" + version, "--checksum-mode", "ENABLED", path,
      ]);
      stage = "verificación de " + name;
      // Comparar los bytes recibidos con el hash de Plan y el registrado en S3.
      const digest = createHash("sha256").update(readFileSync(path)).digest();
      if (response.VersionId !== version || digest.toString("hex") !== hash ||
          digest.toString("base64") !== response.ChecksumSHA256) throw new Error();
      console.log(name + " verificado por versión y SHA-256.");
    }
    consume(dir, account);
    stage = "limpieza temporal";
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

export function verificationStage() { return stage; }
