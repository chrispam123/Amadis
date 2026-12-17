# ALPHA-002 — estimación temporal del fondo

Primera prueba pequeña del Camino A. Crea un fondo sintético texturizado que se desplaza, le añade una marca blanca fija y trata de reconstruir el fondo de referencia usando solo el video marcado y la máscara de la marca. El fondo limpio y el movimiento verdadero se guardan aparte para evaluar, nunca se pasan al algoritmo.

## Archivos

- `generator.py`: crea los datos sintéticos y separa `observed/` de `evaluation_only/`.
- `estimator.py`: busca desplazamientos enteros entre fotogramas consecutivos y combina por mediana las observaciones no tapadas.
- `evaluator.py`: mide el error de fondo global y bajo la marca, junto con la cobertura recuperable.
- `experiments.py`: ejecuta el flujo y genera el video marcado, la máscara y un MP4 de comparación.
- `tests/`: verifica movimiento, reconstrucción y un caso sin movimiento donde la zona tapada queda sin información.

Ejecuta estos comandos desde `experiments/alpha002/`. Para elegir otra carpeta de resultados usa `--out`.

## En Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python experiments.py
```

En Windows PowerShell, activa el entorno con `.\.venv\Scripts\Activate.ps1` y luego ejecuta los mismos comandos `python`.

Resultados desde la raíz del repositorio en `ALPHA-002/outputs/alpha002/`: `marked_input.mp4` es el video marcado independiente para inspección y como posible entrada a PROP-003; `mark_mask.png` es la máscara; `comparison.mp4` muestra el marcado a la izquierda y el fondo estimado a la derecha. `metrics.json` y los `.npy` contienen evaluación, fondo estimado, cobertura, confianza y desplazamientos. La referencia limpia y el movimiento verdadero permanecen en `data/evaluation_only/` y no se pasan al estimador.

Por defecto se genera un clip de 48 fotogramas a 320×240 (6 segundos a 8 fps). Los MP4 sirven para inspección humana y para preparar el siguiente paso; las métricas se calculan sobre matrices sintéticas sin compresión.

## Qué demuestra y qué no

Este primer prototipo conoce la máscara y supone traslaciones enteras pequeñas entre fotogramas. No conoce el fondo limpio ni el movimiento real. La máscara sirve para descartar píxeles mezclados; la reconstrucción recupera píxeles del fondo de otros fotogramas cuando el movimiento hace visible esa zona. La cobertura indica cuántas observaciones contribuyeron. Zonas nunca visibles se rellenan solo para que la imagen de vista previa sea completa y quedan marcadas con cobertura cero.

El alfa no se estima en esta versión. El reto es temporalmente reunir observaciones limpias; más adelante se puede ampliar a movimiento no rígido, máscara automática y casos de opacidad desconocida. Esto es un experimento sintético, no una promesa para cualquier video real.
