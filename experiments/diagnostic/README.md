# Diagnóstico histórico PROP-001

El contenedor comprueba la GPU, lee una entrada de S3 y escribe un informe JSON. Amadís procesa vídeos sin esta entrada.

Solo para repetir el diagnóstico, desde la raíz con Terraform inicializado en el entorno correcto y un perfil AWS autorizado, carga el archivo antes de enviar el trabajo de PROP-001.

```powershell
$bucket = terraform -chdir=infra output -raw s3_bucket_name
if ($LASTEXITCODE -ne 0 -or !$bucket) { throw "Revisa el estado de Terraform" }
aws s3 cp ./experiments/diagnostic/probe.txt "s3://$bucket/input/probe.txt"
```

Comprueba que la subida termine correctamente. La regla de S3 caduca el archivo a los siete días. Terraform conserva la ruta de lectura del trabajo y sus permisos, sin gestionar el archivo.
