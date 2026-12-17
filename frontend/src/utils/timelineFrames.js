// Se usa un vídeo auxiliar para buscar fotogramas sin mover la reproducción del usuario.
function waitForMedia(video, eventName, signal) {
  return new Promise((resolve, reject) => {
    let timer;
    const cleanup = () => {
      video.removeEventListener(eventName, onReady);
      video.removeEventListener('error', onError);
      signal.removeEventListener('abort', onAbort);
      clearTimeout(timer);
    };
    const onReady = () => { cleanup(); resolve(); };
    const onError = () => { cleanup(); reject(new Error('No se pudieron leer los fotogramas.')); };
    const onAbort = () => { cleanup(); reject(new DOMException('Extracción cancelada', 'AbortError')); };
    if (signal.aborted) { onAbort(); return; }
    video.addEventListener(eventName, onReady, { once: true });
    video.addEventListener('error', onError, { once: true });
    signal.addEventListener('abort', onAbort, { once: true });
    // Evita dejar una tarea pendiente si el navegador no logra decodificar el vídeo.
    timer = setTimeout(onError, 15000);
  });
}

export async function createTimelineFrames(sourceUrl, duration, signal, count = 8) {
  const video = document.createElement('video');
  const canvas = document.createElement('canvas');
  video.muted = true;
  video.playsInline = true;
  video.preload = 'auto';
  canvas.width = 120;
  canvas.height = 68;
  const context = canvas.getContext('2d');
  if (!context) throw new Error('El navegador no pudo crear las miniaturas.');
  try {
    const loaded = waitForMedia(video, 'loadeddata', signal);
    video.src = sourceUrl;
    video.load();
    await loaded;
    const frames = [];
    for (let index = 0; index < count; index += 1) {
      if (signal.aborted) throw new DOMException('Extracción cancelada', 'AbortError');
      // Evitamos buscar exactamente el final, donde algunos navegadores no muestran un fotograma.
      const position = Math.max(0, duration - 0.05) * index / Math.max(1, count - 1);
      if (Math.abs(video.currentTime - position) > 0.001) {
        const seeked = waitForMedia(video, 'seeked', signal);
        video.currentTime = position;
        await seeked;
      }
      context.clearRect(0, 0, canvas.width, canvas.height);
      // La imagen se ajusta sin deformar el vídeo; el espacio sobrante queda oscuro.
      context.fillStyle = '#20142c';
      context.fillRect(0, 0, canvas.width, canvas.height);
      const scale = Math.min(canvas.width / video.videoWidth, canvas.height / video.videoHeight);
      const width = video.videoWidth * scale;
      const height = video.videoHeight * scale;
      context.drawImage(video, (canvas.width - width) / 2, (canvas.height - height) / 2, width, height);
      frames.push(canvas.toDataURL('image/jpeg', 0.7));
    }
    return frames;
  } finally {
    video.pause();
    video.removeAttribute('src');
    video.load();
  }
}
