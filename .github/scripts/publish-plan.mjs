import { reviewPlan } from "./plan-scope.mjs";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { appendFileSync, existsSync, lstatSync, readFileSync, rmSync } from "node:fs";

const env = process.env;
const run = env.GITHUB_RUN_ID;
const attempt = env.GITHUB_RUN_ATTEMPT;
const account = /^arn:aws:iam::([0-9]{12}):role\/amadis-github-actions-oidc-probe$/.exec(env.PLAN_ROLE_ARN)?.[1];
const files = { zip: "prop004_api.zip", plan: "terraform.tfplan" };
let stage = "contexto de publicación";

// La CLI recibe el checksum en base64. El siguiente job lo recibe en hexadecimal.
function upload(name) {
  const path = "infra/" + name;
  const stat = lstatSync(path);
  if (!stat.isFile() || !stat.size) throw new Error();
  const hash = createHash("sha256").update(readFileSync(path)).digest();
  const checksum = hash.toString("base64");
  const result = spawnSync("aws", [
    "s3api", "put-object", "--region", "eu-south-2",
    "--bucket", "amadis-tfstate-" + account + "-eu-south-2",
    "--expected-bucket-owner", account, "--key", "plans/" + run + "/" + attempt + "/" + name,
    "--body", path, "--if-none-match", "*", "--checksum-sha256", checksum,
    "--server-side-encryption", "AES256", "--output", "json", "--no-cli-pager",
  ], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
  if (result.status !== 0) throw new Error();
  const { VersionId, ChecksumSHA256 } = JSON.parse(result.stdout);
  // Impedir versiones nulas o saltos de línea en GITHUB_OUTPUT.
  if (typeof VersionId !== "string" || VersionId === "null" ||
      !/^[A-Za-z0-9._+/=-]{1,1024}$/.test(VersionId) || ChecksumSHA256 !== checksum) throw new Error();
  return { version: VersionId, sha256: hash.toString("hex") };
}

try {
  if (env.GITHUB_ACTIONS !== "true" || env.GITHUB_EVENT_NAME !== "workflow_dispatch" ||
      env.GITHUB_REPOSITORY !== "chrispam123/Amadis" || env.GITHUB_REF !== "refs/heads/main" ||
      !account || !env.GITHUB_OUTPUT || !/^[a-f0-9]{40}$/.test(env.GITHUB_SHA) ||
      ![run, attempt].every(id => /^[1-9]\d*$/.test(id))) throw new Error();

  // Solo limpiar los artefactos generados por esta ejecución.
  const paths = Object.values(files).map(name => "infra/" + name);
  if (paths.some(path => existsSync(path))) throw new Error();
  process.umask(0o077);
  try {
    stage = "generación del plan";
    const plan = spawnSync(process.execPath, [".github/scripts/terraform-plan.mjs", "--save-private-plan"],
      { stdio: ["ignore", "inherit", "inherit"] });
    if (plan.status !== 0) throw new Error();
    delete env.TF_VAR_budget_email;

    // Si el plan excede el alcance, detener el job antes de cualquier subida.
    stage = "revisión del alcance del plan";
    reviewPlan();

    // Publicar el plan en último lugar. Una subida parcial nunca produce outputs.
    const outputs = { run_attempt: attempt, commit_sha: env.GITHUB_SHA };
    for (const [kind, name] of Object.entries(files)) {
      stage = "subida y verificación de " + name;
      const artifact = upload(name);
      outputs[kind + "_version"] = artifact.version;
      outputs[kind + "_sha256"] = artifact.sha256;
    }
    stage = "registro de versiones";
    appendFileSync(env.GITHUB_OUTPUT, Object.entries(outputs).map(([k, v]) => k + "=" + v + "\n").join(""));
  } finally {
    for (const path of paths) rmSync(path, { force: true });
  }
  console.log("ZIP y plan publicados con versiones y SHA-256 verificados.");
} catch {
  // Nunca reenviar mensajes de AWS, rutas, versiones ni contenido del plan.
  console.error("::error::Falló la fase de " + stage + ".");
  process.exitCode = 1;
}
