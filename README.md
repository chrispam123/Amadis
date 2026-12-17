# Amadís

[**Abrir Amadís**](https://d3l1j0qlbyug52.cloudfront.net/) · [Frontend](frontend/src/InstrumentApp.jsx) · [API](infra/lambda/handler.py) · [Motor de vídeo](prop003/runner.py) · [Infraestructura](infra/main.tf)

Amadís permite marcar una zona fija de un vídeo y reconstruirla con ProPainter. El navegador genera una máscara rectangular que se aplica a todos los fotogramas. El modelo estima el contenido oculto a partir del resto del vídeo. El resultado puede contener artefactos, especialmente si la zona cambia de posición.

## Procesar un vídeo

1. Pulsa **Cargar** y selecciona un MP4 que el navegador pueda reproducir.
2. Pausa el vídeo y arrastra sobre la zona que quieres reconstruir. Con el teclado, enfoca el fotograma y pulsa Intro. Usa las flechas para mover la selección y Mayús + flechas para cambiar su tamaño.
3. Pulsa **Procesar**. El navegador sube el vídeo y la máscara PNG. Puedes actualizar la página para recuperar el trabajo desde el mismo navegador y origen mientras conserves sus datos locales.
4. Revisa el resultado y pulsa **Descargar vídeo**. La interfaz se reinicia al iniciar la descarga.

| Límite de la aplicación web | Valor |
| --- | --- |
| Duración | 10 segundos |
| Resolución máxima | 640 × 360 píxeles |
| Tamaño del vídeo | 50 MiB |
| Máscara | PNG de hasta 1 MiB, en las dimensiones del vídeo |
| Audio | El motor reincorpora la primera pista del original si existe |

Consulta la [validación del navegador](frontend/src/utils/videoMetadata.js) y los [límites configurables de la API](infra/variables.tf). La web rechaza los vídeos que superan la resolución admitida antes de subirlos.

## Desarrollo local

Ejecuta los bloques de PowerShell desde la raíz del repositorio. Para el frontend usa Node.js 24 y pnpm 11 como referencia de desarrollo. Las versiones de las dependencias están en [pnpm-lock.yaml](frontend/pnpm-lock.yaml).

```powershell
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run dev
```

Abre la dirección que indique Vite. La carga local, la reproducción y la selección se pueden probar sin AWS. Para conectar el servidor de desarrollo al backend publicado, configura esta línea en `frontend/.env.local` y reinicia Vite.

```dotenv
VITE_API_PROXY_TARGET=https://TU_DISTRIBUCION.cloudfront.net
```

El [proxy de Vite](frontend/vite.config.js) reenvía las rutas `/api`. **Pulsar Procesar con este destino utiliza producción**, consume cuota y puede iniciar una GPU de pago. Las variables `VITE_*` pueden ser públicas. Nunca incluyas credenciales ni el secreto de origen.

Para generar los archivos estáticos en `frontend/dist/` ejecuta lo siguiente.

```powershell
pnpm --dir frontend run build
```

## Cómo se procesa un trabajo

```mermaid
flowchart TD
    Web[Navegador] --> CF[CloudFront y WAF]
    CF --> Static[S3 privado del frontend]
    CF -->|/api| API[API Gateway]
    API --> L[Lambda]
    L --> DB[DynamoDB]
    Web -->|Subida firmada de MP4 y PNG| Data[S3 privado de vídeos]
    L --> Batch[AWS Batch]
    L --> Scheduler[EventBridge Scheduler]
    Scheduler -->|Revisar capacidad| L
    Batch --> GPU[EC2 con GPU]
    ECR[ECR] -->|Imagen de ProPainter| GPU
    Data -->|Entradas| GPU
    GPU -->|Resultado| Data
    Data -->|Descarga firmada| Web
```

El [cliente de la API](frontend/src/utils/api.js) solicita autorizaciones de subida, envía los archivos directamente a S3 y registra el trabajo. Lambda pasa al contenedor las claves de los objetos. DynamoDB guarda la sesión, el estado y los contadores. El frontend consulta el estado de forma periódica. EventBridge comunica los estados terminales a Lambda.

### Capacidad y costes

La configuración del repositorio usa España (`eu-south-2`) y dos colas Batch con instancias `g6.xlarge`. Cada trabajo web solicita 2 vCPU, 12 GiB de RAM y una GPU. El límite de ejecución es de 20 minutos por intento. La espera en cola se gestiona por separado.

- Primero se solicita Spot. Tras unos **6 minutos**, si el trabajo sigue en `RUNNABLE`, Lambda solicita su cancelación e intenta usar On-Demand si queda cuota.
- Tras unos **2 minutos** de espera On-Demand, si sigue en `RUNNABLE`, Lambda solicita la cancelación e informa de falta de capacidad. Si se agota la cuota de respaldo, también se cancela la espera Spot.
- Scheduler programa las comprobaciones aunque el navegador esté cerrado. Los estados intermedios pueden requerir nuevas consultas. Los tiempos son umbrales de revisión y no garantizan la entrega en ocho minutos.

Los valores predeterminados son **10 trabajos web y 2 intentos de respaldo On-Demand por día** según el calendario de Madrid. El presupuesto mensual de 10 USD genera avisos y no detiene los recursos. Ambos entornos pueden bajar a cero. La terminación de EC2 puede tardar después de finalizar un trabajo.

El bucket de datos tiene una regla de caducidad de siete días. Los grupos de logs de la API y Batch conservan los registros durante siete días. Guarda localmente los resultados que necesites conservar.

## Operación y despliegue

El despliegue es manual. El estado de Terraform se conserva por separado.

| Cambio | Procedimiento |
| --- | --- |
| Interfaz | Compilar el frontend, subir primero los assets a S3 y después el HTML. Invalidar la caché de CloudFront. |
| API o infraestructura | Revisar el plan de Terraform. El proveedor de archivo empaqueta `infra/lambda/` para desplegar la función. |
| Motor de vídeo | Construir para Linux AMD64 desde [prop003/](prop003/Dockerfile), publicar en ECR y comprobar la imagen referenciada por la definición web de Batch. |

La definición web se llama `prop004-fresa-propainter` y usa la etiqueta mutable `prop004-web-v1`. Publicar sobre esa etiqueta puede cambiar lo que ejecuten los trabajos posteriores. Las imágenes de diagnóstico son independientes.

### Revisar el entorno existente

Usa AWS CLI con el perfil local `gpu` y Terraform 1.10 o superior. El proveedor adicional de `us-east-1` gestiona WAF para CloudFront. Desde una copia inicializada con el backend S3 de producción puedes consultar la cuenta y los destinos.

```powershell
aws sts get-caller-identity --profile gpu --query Account --output text
terraform -chdir=infra output -raw aws_account_id
terraform -chdir=infra output -raw prop004_frontend_url
terraform -chdir=infra output -raw prop004_frontend_bucket
terraform -chdir=infra output -raw prop004_frontend_distribution_id
```

Comprueba que las cuentas coinciden. El estado se guarda en S3 con cifrado, versionado y bloqueo nativo. El bucket se administra por separado. En una copia nueva prepara primero el archivo privado `infra/backend.hcl` con `bucket`, `profile` y `allowed_account_ids` del entorno autorizado. Ejecuta el init indicado abajo antes de consultar los outputs. Si falta el estado o el plan propone recrear la infraestructura, detente y verifica el destino. No reutilices planes guardados antes de la migración.

Para preparar la revisión de infraestructura usa [terraform.tfvars.example](infra/terraform.tfvars.example) como guía para el correo de avisos. Conserva el archivo local existente si ya está configurado.

```powershell
terraform -chdir=infra init "-backend-config=backend.hcl"
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra validate
terraform -chdir=infra plan
```

Revisa los posibles reemplazos, eliminaciones y cambios de permisos antes de aprobar un despliegue. Los estados, planes y copias de seguridad pueden contener secretos. Guárdalos fuera de Git y protege sus copias. Mantén versionados [el bloqueo de proveedores](infra/.terraform.lock.hcl) y las plantillas sin datos privados.

## Mapa del repositorio

| Ruta | Responsabilidad |
| --- | --- |
| [frontend/](frontend/) | React, Vite, edición con Canvas 2D, marca y gotas de Three.js |
| [infra/](infra/) | Terraform, red, IAM, almacenamiento, API, Lambda, colas, alertas y registros |
| [prop003/](prop003/) | Dockerfile y ejecución de ProPainter y FFmpeg para la web |
| [experiments/](experiments/) | Investigación, diagnósticos y evaluaciones locales |

### Experimentos históricos

- [ALPHA-002](experiments/alpha002/README.md) genera datos sintéticos y evalúa la reconstrucción temporal.
- [Diagnóstico GPU](experiments/diagnostic/) y [diagnóstico PyTorch](experiments/diagnostic_torch/) permiten comprobar el entorno de ejecución.
- [Evaluación PROP-003](experiments/prop003/evaluate_local.py) y [comparación PROP-004](experiments/prop004/README.md) utilizan datos locales. Sus dependencias están en [experiments/requirements.txt](experiments/requirements.txt).
- El [selector original](experiments/prop004/selector/README.md) permite experimentar con máscaras fuera de la aplicación.

Para evaluar descargas propias, sustituye los identificadores por los UUID de tus trabajos de Batch.

~~~powershell
python experiments/prop003/evaluate_local.py ID_TRABAJO
python experiments/prop004/evaluate_prop004.py --narrow ID_ESTRECHA --original ID_ORIGINAL --wide ID_AMPLIA
~~~

Los contextos Docker de diagnóstico se construyen desde la raíz con estos comandos locales.

```powershell
docker build --platform linux/amd64 -t alpha001 ./experiments/diagnostic
docker build --platform linux/amd64 -t prop002-torch ./experiments/diagnostic_torch
```

Los vídeos, máscaras y resultados locales permanecen en `ALPHA-002/outputs/`, `prop003/outputs/`, `prop004/inputs/` y `prop004/outputs/`. Los scripts de inspección también pueden necesitar `fresa.mp4` en la raíz. Estas entradas no se incluyen en Git.
