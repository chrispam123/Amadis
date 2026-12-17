# Selector local de máscara PROP-004

Herramienta local para dibujar una región rectangular fija sobre un vídeo y descargar la máscara binaria que utilizará ProPainter.

## Uso

1. Abre `index.html` en un navegador moderno.
2. Selecciona un vídeo MP4 de hasta 10 segundos y como máximo 640 × 360 píxeles.
3. Mueve el control temporal para elegir un fotograma representativo.
4. Arrastra el ratón o el dedo sobre la marca para dibujar el rectángulo.
5. Comprueba la selección y usa **Previsualizar máscara**. La zona blanca se reconstruirá; el resto, negro, se conserva.
6. Descarga `mark_mask.png` y colócala junto a las entradas del experimento que vayas a ejecutar.

El archivo de vídeo se abre localmente mediante el navegador y no se envía a un servidor. Esta primera versión no envía trabajos a AWS Batch. La máscara es un rectángulo fijo; no admite marcas que se desplazan ni selecciones poligonales. La página no valida la tasa de fotogramas.

## Archivos

- `index.html`: interfaz, validación básica, dibujo y exportación del PNG.
- `mark_mask.png`: archivo que descarga el usuario; no se genera automáticamente dentro del repositorio.
