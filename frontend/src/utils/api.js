// Keep an anonymous browser session stable so API job IDs remain private to it.
export function getSessionId() {
  const storageKey = 'prop004-session-id';
  let sessionId = localStorage.getItem(storageKey);
  if (!sessionId) {
    sessionId = crypto.randomUUID();
    localStorage.setItem(storageKey, sessionId);
  }
  return sessionId;
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      'X-Session-Id': getSessionId(),
      ...options.headers,
    },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `La solicitud falló (${response.status}).`);
  return payload;
}

// S3 validates the signed policy and actual uploaded size independently of UI checks.
async function uploadWithPolicy(presigned, file) {
  const form = new FormData();
  Object.entries(presigned.fields).forEach(([name, value]) => form.append(name, value));
  form.append('file', file);
  const response = await fetch(presigned.url, { method: 'POST', body: form });
  if (!response.ok) throw new Error(`S3 rechazó la subida del archivo (${response.status}).`);
}

export async function processVideo(videoFile, maskBlob) {
  const upload = await request('/api/uploads', {
    method: 'POST',
    body: JSON.stringify({
      videoSize: videoFile.size,
      maskSize: maskBlob.size,
      videoContentType: 'video/mp4',
      maskContentType: 'image/png',
    }),
  });

  // Upload inputs directly to private S3; neither video nor mask passes through Lambda.
  await Promise.all([
    uploadWithPolicy(upload.videoUpload, videoFile),
    uploadWithPolicy(upload.maskUpload, new File([maskBlob], 'mark_mask.png', { type: 'image/png' })),
  ]);

  // Batch accepts this asynchronously; the browser receives an opaque job ID immediately.
  return request('/api/jobs', {
    method: 'POST',
    body: JSON.stringify({ uploadId: upload.uploadId }),
  });
}

export function getJobStatus(jobId) {
  return request(`/api/jobs/${encodeURIComponent(jobId)}`, { method: 'GET' });
}
