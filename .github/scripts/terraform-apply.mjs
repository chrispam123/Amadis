import { spawnSync } from "node:child_process";
import { constants, copyFileSync, readFileSync, unlinkSync } from "node:fs";
import { join } from "node:path";
import { createHash } from "node:crypto";
import { withVerifiedPlan, verificationStage } from "./verify-plan.mjs";
import { reviewPlan } from "./plan-scope.mjs";

let stage;
function sha256(path) {
  return createHash("sha256").update(readFileSync(path)).digest("hex");
}

try {
  withVerifiedPlan((dir, account) => {
    // Mismo backend, cuenta, workspace y versiones bloqueadas que en Plan.
    stage = "inicialización del backend";
    if (process.env.TF_WORKSPACE !== "default") throw new Error();
    const init = spawnSync("terraform", [
      "-chdir=infra", "init", "-input=false", "-lockfile=readonly",
      "-backend-config=bucket=amadis-tfstate-" + account + "-eu-south-2",
      '-backend-config=allowed_account_ids=["' + account + '"]',
    ], { stdio: "ignore" });
    if (init.status !== 0) throw new Error();

    stage = "revisión del alcance";
    const path = join(dir, "terraform.tfplan");
    const scope = reviewPlan(path);
    if (scope === "empty") {
      console.log("Plan sin cambios. Se omite Terraform Apply.");
      return;
    }
    if (scope !== "probe") throw new Error();

    // Lambda usa una ruta relativa a infra. Nunca sobrescribir un ZIP preexistente.
    stage = "comprobación final de los archivos";
    const zip = "infra/prop004_api.zip";
    copyFileSync(join(dir, "prop004_api.zip"), zip, constants.COPYFILE_EXCL);
    try {
      if (sha256(path) !== process.env.PLAN_SHA256 || sha256(zip) !== process.env.ZIP_SHA256) throw new Error();
      // Usar solo el plan aprobado. Terraform comprueba el estado bajo bloqueo.
      stage = "aplicación del plan aprobado";
      const result = spawnSync("terraform", [
        "-chdir=infra", "apply", "-input=false", "-lock-timeout=60s", "-no-color", path,
      ], { stdio: ["ignore", "ignore", "pipe"], encoding: "utf8" });
      if (result.status !== 0) {
        // Clasificar errores sin exponer texto del proveedor ni datos del estado.
        if (/saved plan is stale|saved plan does not match/i.test(result.stderr))
          stage = "validación del estado. Genera y aprueba un plan nuevo";
        else if (/error acquiring the state lock/i.test(result.stderr))
          stage = "adquisición del bloqueo del estado";
        else if (/AccessDenied|not authorized/i.test(result.stderr))
          stage = "autorización de AWS";
        throw new Error();
      }
      console.log("Terraform confirmó la aplicación del plan de prueba.");
    } finally {
      unlinkSync(zip);
    }
  });
} catch {
  console.error("::error::Falló la fase de " + (stage ?? verificationStage()) + ".");
  process.exitCode = 1;
}
