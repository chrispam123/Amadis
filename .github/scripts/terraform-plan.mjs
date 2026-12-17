import { spawnSync } from "node:child_process";

// Los logs de Actions son públicos. No reenviar stdout, stderr ni excepciones.
function fail(message) {
  console.error("::error::" + message);
  process.exit(1);
}

function run(program, args, capture = false) {
  return spawnSync(program, args, {
    encoding: "utf8",
    stdio: ["ignore", capture ? "pipe" : "ignore", "ignore"],
    maxBuffer: 32 * 1024 * 1024,
  });
}

const account = /^arn:aws:iam::([0-9]{12}):role\/amadis-github-actions-oidc-probe$/.exec(process.env.PLAN_ROLE_ARN)?.[1];
if (!account) fail("Revisa AWS_OIDC_PROBE_ROLE_ARN.");
if (!process.env.TF_VAR_budget_email?.trim()) fail("Falta TF_VAR_BUDGET_EMAIL.");

const identity = run("aws", ["sts", "get-caller-identity", "--query", "Arn", "--output", "text"], true);
const session = "amadis-plan-" + process.env.GITHUB_RUN_ID + "-" + process.env.GITHUB_RUN_ATTEMPT;
const expected = "arn:aws:sts::" + account + ":assumed-role/amadis-github-actions-oidc-probe/" + session;
if (identity.status !== 0 || identity.stdout.trim() !== expected) fail("Identidad AWS inesperada.");
console.log("Identidad OIDC verificada.");

// Reproducir la convención del bucket de infra/github_plan.tf sin publicar la cuenta.
const bucket = "amadis-tfstate-" + account + "-eu-south-2";
const init = run("terraform", [
  "-chdir=infra", "init", "-input=false", "-lockfile=readonly",
  "-backend-config=bucket=" + bucket, '-backend-config=allowed_account_ids=["' + account + '"]',
]);
if (init.status !== 0) fail("Falló terraform init. Revisa el backend y los proveedores.");
console.log("Terraform inicializado.");

if (run("terraform", ["-chdir=infra", "validate"]).status !== 0) fail("Falló terraform validate.");
console.log("Configuración válida.");

// Código 2 significa diferencias. No usar -out ni publicar mensajes de diagnóstico.
const plan = run("terraform", [
  "-chdir=infra", "plan", "-input=false", "-lock-timeout=60s", "-detailed-exitcode", "-json",
], true);
if (![0, 2].includes(plan.status)) fail("Falló terraform plan. Revisa permisos, variables y bloqueo.");

let counts;
try {
  for (const line of plan.stdout.split("\n")) {
    if (!line.trim()) continue;
    const event = JSON.parse(line);
    if (event.type !== "change_summary" || event.changes?.operation !== "plan") continue;
    counts = ["add", "change", "remove"].map(key => event.changes[key]);
  }
} catch {
  fail("Respuesta de Terraform ilegible.");
}
// Lista cerrada de valores permitidos, incluso si un diagnóstico contiene secretos.
if (!counts?.every(n => Number.isSafeInteger(n) && n >= 0)) fail("Resumen de Terraform inválido.");
console.log(plan.status === 2 ? "Plan con diferencias." : "Plan sin cambios.");
console.log("Crear: %d | Modificar: %d | Eliminar: %d", ...counts);
