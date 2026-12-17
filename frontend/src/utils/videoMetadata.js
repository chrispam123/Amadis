export const VIDEO_LIMITS = {
  durationSeconds: 10,
  width: 640,
  height: 360,
  sizeBytes: 50 * 1024 * 1024,
};

export function validateVideo(file, video) {
  const issues = [];
  const isMp4 = file.name.toLowerCase().endsWith('.mp4') || file.type === 'video/mp4';

  if (!isMp4) issues.push('El archivo debe ser MP4.');
  if (file.size > VIDEO_LIMITS.sizeBytes) issues.push('El vídeo supera el límite de 50 MB.');
  if (!Number.isFinite(video.duration) || video.duration <= 0) {
    issues.push('No se pudo determinar la duración del vídeo.');
  } else if (video.duration > VIDEO_LIMITS.durationSeconds + 0.01) {
    issues.push(`El vídeo supera el límite de ${VIDEO_LIMITS.durationSeconds} segundos.`);
  }
  if (video.videoWidth > VIDEO_LIMITS.width || video.videoHeight > VIDEO_LIMITS.height) {
    issues.push(`La resolución supera el máximo de ${VIDEO_LIMITS.width} × ${VIDEO_LIMITS.height}.`);
  }
  if (!video.videoWidth || !video.videoHeight) {
    issues.push('El navegador no pudo leer las dimensiones del vídeo.');
  }

  return {
    valid: issues.length === 0,
    issues,
    width: video.videoWidth,
    height: video.videoHeight,
    duration: video.duration,
  };
}

export function formatDuration(seconds) {
  return Number.isFinite(seconds) ? `${seconds.toFixed(2)} s` : 'duración desconocida';
}
