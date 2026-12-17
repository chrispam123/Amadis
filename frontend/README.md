# Frontend PROP-004

Interfaz React/Vite para elegir un MP4, dibujar una máscara rectangular fija, subir vídeo y máscara directamente a S3 y procesarlos con ProPainter en AWS Batch. El navegador conserva el identificador opaco del trabajo para reanudar el sondeo tras actualizar la página.

## Requisitos

- Node.js 20.19+ o 22.12+.
- npm.
- Para usar el backend desde Vite local, la infraestructura debe estar desplegada y se configura `VITE_API_PROXY_TARGET` con la URL de CloudFront.

## Arranque en PowerShell

Desde la carpeta del proyecto:

```powershell
Set-Location .\frontend
npm install
npm run dev
```

Para habilitar las llamadas al backend en desarrollo, usa la URL de CloudFront:

```powershell
$env:VITE_API_PROXY_TARGET = 'https://TU_DISTRIBUCION.cloudfront.net'
npm run dev
```

Abre la dirección local que muestre Vite. Para generar los archivos estáticos de publicación en S3/CloudFront:

```powershell
npm run build
```

El resultado se escribe en `frontend/dist/`.

## Flujo

1. Selecciona un MP4 local de hasta 10 segundos, 640 × 360 píxeles y 50 MB.
2. Busca y pausa en un fotograma representativo.
3. Arrastra sobre la marca fija para dibujar un rectángulo. Puedes avanzar por el vídeo para comprobar que la marca no se mueve.
4. Revisa la máscara: blanco indica la zona que se reconstruirá; negro, la que se conservará.
5. Descarga `mark_mask.png` o procesa el vídeo. La web solicita formularios temporales y sube los archivos directamente a S3.
6. El navegador recibe un `jobId` al aceptar Batch y consulta el estado cada cinco segundos. La salida se previsualiza y puede descargarse mediante enlaces temporales.

El editor genera máscaras rectangulares; no admite trazos libres ni marcas en movimiento.

## Límites y protecciones

- Máximo de 10 trabajos aceptados por día natural de `Europe/Madrid`, para todo el sitio.
- Solo un trabajo en cola o ejecución a la vez; el siguiente se rechaza antes de llegar a Batch.
- Máximo de 20 preparaciones de subida al día y enlaces de subida válidos durante 10 minutos.
- S3 impone un máximo de 50 MB para el MP4 y 1 MB para la máscara.
- El contenedor comprueba la duración, resolución y dimensiones reales de la máscara antes de cargar CUDA y ejecutar ProPainter.
- WAF limita `/api/` a 100 peticiones por IP en cinco minutos; API Gateway apunta a 2 solicitudes por segundo y ráfagas de 2. Lambda no tiene un límite de concurrencia reservado porque la cuota de cuenta actual es 10 y AWS exige conservar 10 ejecuciones sin reservar.
- La sesión anónima del navegador no demuestra la identidad de una persona. El máximo global diario sí se aplica atómicamente en DynamoDB.
- AWS Budgets sigue siendo una alerta de gasto, no un interruptor automático.
