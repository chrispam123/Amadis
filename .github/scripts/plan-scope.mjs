import { spawnSync } from "node:child_process";
import { appendFileSync } from "node:fs";
import { isDeepStrictEqual as equal } from "node:util";

const target = "aws_cloudwatch_log_group.prop004_api";
const noop = change => equal(change.actions, ["no-op"]);
const record = value => value !== null && typeof value === "object" && !Array.isArray(value);

// Comparar el recurso completo, incluidos los tags heredados del proveedor.
function onlyProbe({ address, mode, provider_name, change }) {
  const { before, after, after_unknown } = change;
  if (address !== target || mode !== "managed" || provider_name !== "registry.terraform.io/hashicorp/aws" ||
      !equal(change.actions, ["update"]) || before?.name !== "/aws/lambda/prop004-api" ||
      !record(after) || JSON.stringify(after_unknown ?? {}).includes("true")) return false;
  const expected = { ...before };
  for (const key of ["tags", "tags_all"]) {
    const tags = before[key] ?? {};
    if (!record(tags) || Object.hasOwn(tags, "AmadisApplyProbe")) return false;
    expected[key] = { ...tags, AmadisApplyProbe: "verified" };
  }
  return equal(expected, after);
}

export function classify(plan) {
  if (!plan.format_version?.startsWith("1.") || plan.complete !== true || plan.errored !== false ||
      !Array.isArray(plan.resource_changes) || !record(plan.output_changes) ||
      plan.deferred_changes?.length || plan.action_invocations?.length ||
      !Object.values(plan.output_changes).every(noop) ||
      plan.resource_changes.some(r => r.previous_address || r.deposed || r.change.importing)) return "blocked";
  const changes = plan.resource_changes.filter(r => !noop(r.change));
  if (!changes.length && plan.applyable === false) return "empty";
  if (plan.applyable === true && changes.length === 1 && onlyProbe(changes[0])) return "probe";
  return "blocked";
}

// El JSON incluye valores privados. Solo salen textos predefinidos y contadores.
export function reviewPlan(path = "terraform.tfplan") {
  const result = spawnSync("terraform", ["-chdir=infra", "show", "-json", path], {
    encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: 64 * 1024 * 1024,
  });
  if (result.status !== 0) throw new Error();
  const plan = JSON.parse(result.stdout);
  const scope = classify(plan);
  const actions = plan.resource_changes.flatMap(r => r.change.actions);
  const count = op => actions.filter(a => a === op).length;
  const summary = [
    "## Amadís · Revisión del plan",
    "Crear: " + count("create") + " | Modificar: " + count("update") + " | Eliminar: " + count("delete"),
    scope === "probe" ? "Alcance permitido. Añadir AmadisApplyProbe=verified en " + target + "." :
      scope === "empty" ? "Sin cambios previstos." : "Bloqueado. El plan excede el alcance de la prueba o está incompleto.",
  ];
  // Las diferencias observadas durante el refresco se distinguen de las acciones propuestas.
  if (plan.resource_drift?.length) summary.push("Terraform detectó diferencias externas al actualizar la lectura del estado.");
  appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary.join("\n\n") + "\n");
  console.log(summary[2]);
  if (scope === "blocked") throw new Error();
  return scope;
}
