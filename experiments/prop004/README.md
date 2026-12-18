# PROP-004 — Preparación de entradas

Ejecuta los comandos de PowerShell desde la raíz del repositorio. El código y el [selector](selector/README.md) están en `experiments/prop004/`. Las rutas cortas `inputs/` y `outputs/` de esta guía se refieren a los datos locales de `prop004/` en la raíz del repositorio. El experimento organiza las entradas para comparar el efecto del tamaño de la máscara. Las tres pruebas usan exactamente el mismo vídeo; solo cambia la máscara.

Las salidas locales de ProPainter se guardarán en `outputs/`, separadas por prueba y por el ID de Batch: `outputs/original/<job-id>/`, `outputs/narrow/<job-id>/` y `outputs/wide/<job-id>/`. Cada carpeta contendrá `inpaint_out.mp4`, `masked_in.mp4`, `run.json` y, después, `metrics.json`.

| Prueba | Vídeo | Máscara |
|---|---|---|
| Original | `inputs/marked_input.mp4` | `inputs/masks/mark_mask_original.png` |
| Estrecha | `inputs/marked_input.mp4` | `inputs/masks/mark_mask_narrow_2px.png` |
| Amplia | `inputs/marked_input.mp4` | `inputs/masks/mark_mask_wide_2px.png` |

Las dos variantes se generaron desde la máscara original de ALPHA-002: la estrecha erosiona aproximadamente 2 píxeles por borde y la amplia expande aproximadamente 2 píxeles por borde. Ambas son imágenes binarias de 320 × 240. La original tiene 3.231 píxeles blancos; la estrecha 2.115 y la amplia 4.379.

La referencia limpia no está en esta carpeta y no se entrega al modelo; se usará después solo para evaluación. Estas entradas aún no se han subido a S3 ni se ha enviado ningún trabajo a AWS Batch.

## Secuencia manual en PowerShell (preparada, no ejecutada)

Para respetar la política S3 que ya tiene el rol del job, los tres PNG se suben bajo el prefijo permitido `input/prop003/`, pero con nombres nuevos de PROP-004. El vídeo se sube una sola vez. Los overrides de Batch cambian la clave de máscara y el prefijo de salida sin modificar Terraform.

Desde la raíz, usa tu propio despliegue y mantén la misma sesión de PowerShell. Comprueba los destinos antes de subir archivos.

~~~powershell
$AwsProfile = Read-Host "Nombre de tu perfil de AWS CLI"
$Bucket = terraform -chdir=infra output -raw s3_bucket_name
$Queue = terraform -chdir=infra output -raw batch_job_queue
$Definition = terraform -chdir=infra output -raw batch_propainter_job_definition
if (!$Bucket -or !$Queue -or !$Definition) { throw "Faltan salidas de Terraform" }
~~~

### 1. Subir las cuatro entradas

```powershell
aws s3 cp .\prop004\inputs\marked_input.mp4 "s3://$Bucket/input/prop003/prop004_marked_input.mp4" --profile $AwsProfile --region eu-south-2
aws s3 cp .\prop004\inputs\masks\mark_mask_original.png "s3://$Bucket/input/prop003/prop004_mask_original.png" --profile $AwsProfile --region eu-south-2
aws s3 cp .\prop004\inputs\masks\mark_mask_narrow_2px.png "s3://$Bucket/input/prop003/prop004_mask_narrow_2px.png" --profile $AwsProfile --region eu-south-2
aws s3 cp .\prop004\inputs\masks\mark_mask_wide_2px.png "s3://$Bucket/input/prop003/prop004_mask_wide_2px.png" --profile $AwsProfile --region eu-south-2
```

### 2. Enviar cada trabajo

Enviar una sola vez cada comando. Cada respuesta incluye el `jobId`; guárdalo para consultar el estado y descargar los archivos. El job definition existente usa 2 vCPU, 8 GiB y una GPU L4. Cada job puede encender una EC2 Spot si Batch no tiene una disponible.

```powershell
aws batch submit-job --job-name prop004-original --job-queue $Queue --job-definition $Definition --container-overrides '{"environment":[{"name":"INPUT_VIDEO_KEY","value":"input/prop003/prop004_marked_input.mp4"},{"name":"INPUT_MASK_KEY","value":"input/prop003/prop004_mask_original.png"},{"name":"OUTPUT_PREFIX","value":"output/prop004/original"}]}' --profile $AwsProfile --region eu-south-2
aws batch submit-job --job-name prop004-narrow --job-queue $Queue --job-definition $Definition --container-overrides '{"environment":[{"name":"INPUT_VIDEO_KEY","value":"input/prop003/prop004_marked_input.mp4"},{"name":"INPUT_MASK_KEY","value":"input/prop003/prop004_mask_narrow_2px.png"},{"name":"OUTPUT_PREFIX","value":"output/prop004/narrow"}]}' --profile $AwsProfile --region eu-south-2
aws batch submit-job --job-name prop004-wide --job-queue $Queue --job-definition $Definition --container-overrides '{"environment":[{"name":"INPUT_VIDEO_KEY","value":"input/prop003/prop004_marked_input.mp4"},{"name":"INPUT_MASK_KEY","value":"input/prop003/prop004_mask_wide_2px.png"},{"name":"OUTPUT_PREFIX","value":"output/prop004/wide"}]}' --profile $AwsProfile --region eu-south-2
```

### 3. Consultar y descargar cada salida

Sustituye `JOB_ID` por el ID devuelto en el paso anterior para cada prueba. Espera a que el estado sea `SUCCEEDED` antes de descargar.

```powershell
aws batch describe-jobs --jobs JOB_ID --query "jobs[0].[jobName,status,statusReason]" --output table --profile $AwsProfile --region eu-south-2
New-Item -ItemType Directory -Force -Path .\prop004\outputs\original\JOB_ID | Out-Null
aws s3 cp "s3://$Bucket/output/prop004/original/JOB_ID" .\prop004\outputs\original\JOB_ID --recursive --profile $AwsProfile --region eu-south-2
```

Para las otras dos pruebas, usa `narrow` o `wide` en ambas rutas locales y S3. Aún no se ejecutó ninguno de estos comandos: falta revisar este flujo y decidir cuándo enviar los tres jobs.
