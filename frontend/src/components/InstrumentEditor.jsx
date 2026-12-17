import { useEffect, useRef, useState } from 'react';
import { createTimelineFrames } from '../utils/timelineFrames.js';

// El canvas ocupa solo el rectángulo visible del vídeo: así sus coordenadas
// siguen correspondiendo a los píxeles originales aunque cambie la pantalla.
function pointOnCanvas(event, canvas) {
  const bounds = canvas.getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(canvas.width, Math.round((event.clientX - bounds.left) * canvas.width / bounds.width))),
    y: Math.max(0, Math.min(canvas.height, Math.round((event.clientY - bounds.top) * canvas.height / bounds.height))),
  };
}

function timeLabel(seconds) {
  const value = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
  return `${String(Math.floor(value / 60)).padStart(2, '0')}:${(value % 60).toFixed(1).padStart(4, '0')}`;
}

export default function InstrumentEditor({ videoRef, sourceUrl, metadata, accepted, selection, marking, file, busy, submitting, jobStatus, resultUrl, onMetadataLoaded, onVideoError, onSelectionChange, jobContent }) {
  const canvasRef = useRef(null);
  const thumbnailRef = useRef(null);
  const displayRef = useRef(null);
  const dragStartRef = useRef(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [draftSelection, setDraftSelection] = useState(null);
  const [timelineFrames, setTimelineFrames] = useState([]);

  useEffect(() => {
    setCurrentTime(0);
    setPlaying(false);
    setDraftSelection(null);
  }, [sourceUrl]);

  useEffect(() => {
    setTimelineFrames([]);
    if (!sourceUrl || !accepted || !metadata) return undefined;
    const controller = new AbortController();
    createTimelineFrames(sourceUrl, metadata.duration, controller.signal)
      .then((frames) => { if (!controller.signal.aborted) setTimelineFrames(frames); })
      .catch(() => { if (!controller.signal.aborted) setTimelineFrames([]); });
    return () => controller.abort();
  }, [sourceUrl, accepted, metadata]);

  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || !accepted || !metadata) return undefined;
    canvas.width = metadata.width;
    canvas.height = metadata.height;
    const context = canvas.getContext('2d');
    if (!context) return undefined;
    let animationId = null;
    let lastThumbnailUpdate = 0;
    const draw = () => {
      if (video.readyState < 2) return;
      context.clearRect(0, 0, canvas.width, canvas.height);
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      // La miniatura lateral muestra el fotograma actual, sin dibujar la selección encima.
      const thumbnail = thumbnailRef.current;
      const now = performance.now();
      if (thumbnail && (video.paused || now - lastThumbnailUpdate >= 200)) {
        const thumbnailContext = thumbnail.getContext('2d');
        if (thumbnailContext) {
          thumbnailContext.clearRect(0, 0, thumbnail.width, thumbnail.height);
          const scale = Math.min(thumbnail.width / metadata.width, thumbnail.height / metadata.height);
          const width = metadata.width * scale;
          const height = metadata.height * scale;
          thumbnailContext.drawImage(video, (thumbnail.width - width) / 2, (thumbnail.height - height) / 2, width, height);
          lastThumbnailUpdate = now;
        }
      }
      const visibleSelection = draftSelection || selection;
      if (visibleSelection) {
        context.fillStyle = 'rgba(255, 255, 255, 0.12)';
        context.fillRect(visibleSelection.x, visibleSelection.y, visibleSelection.width, visibleSelection.height);
        context.strokeStyle = '#ffffff';
        context.lineWidth = Math.max(2, canvas.width / 320);
        context.setLineDash([7, 5]);
        context.strokeRect(visibleSelection.x, visibleSelection.y, visibleSelection.width, visibleSelection.height);
        context.setLineDash([]);
      }
      if (!video.paused && !video.ended && animationId === null) {
        animationId = requestAnimationFrame(() => { animationId = null; draw(); });
      }
    };
    const redraw = () => {
      setCurrentTime(video.currentTime);
      setPlaying(!video.paused && !video.ended);
      draw();
    };
    const events = ['loadeddata', 'seeked', 'timeupdate', 'play', 'pause', 'ended'];
    events.forEach((name) => video.addEventListener(name, redraw));
    draw();
    return () => {
      if (animationId !== null) cancelAnimationFrame(animationId);
      events.forEach((name) => video.removeEventListener(name, redraw));
    };
  }, [accepted, metadata, selection, draftSelection, sourceUrl, videoRef, busy, resultUrl]);

  async function togglePlayback() {
    const video = videoRef.current;
    if (!video || !accepted) return;
    if (video.paused) {
      try { await video.play(); } catch { setPlaying(false); }
    } else video.pause();
  }

  function finishSelection(event) {
    const start = dragStartRef.current;
    const canvas = canvasRef.current;
    if (!start || !canvas) return;
    const end = pointOnCanvas(event, canvas);
    dragStartRef.current = null;
    setDraftSelection(null);
    const next = { x: Math.min(start.x, end.x), y: Math.min(start.y, end.y), width: Math.abs(end.x - start.x), height: Math.abs(end.y - start.y) };
    if (next.width >= 2 && next.height >= 2) onSelectionChange(next);
  }

  function onPointerDown(event) {
    if (!accepted || !marking || !canvasRef.current || !videoRef.current?.paused) return;
    canvasRef.current.setPointerCapture(event.pointerId);
    dragStartRef.current = pointOnCanvas(event, canvasRef.current);
    setDraftSelection(null);
  }

  function onPointerMove(event) {
    if (!dragStartRef.current || !canvasRef.current) return;
    const start = dragStartRef.current;
    const point = pointOnCanvas(event, canvasRef.current);
    setDraftSelection({ x: Math.min(start.x, point.x), y: Math.min(start.y, point.y), width: Math.abs(point.x - start.x), height: Math.abs(point.y - start.y) });
  }

  // Alternativa de teclado: Intro crea la zona; flechas la mueven y Mayúsculas la redimensiona.
  function onSelectionKeyDown(event) {
    if (!accepted || !marking || !videoRef.current?.paused || !metadata) return;
    if (event.key === 'Enter' && !selection) {
      event.preventDefault();
      onSelectionChange({ x: Math.floor(metadata.width * 0.4), y: Math.floor(metadata.height * 0.4), width: Math.max(2, Math.floor(metadata.width * 0.2)), height: Math.max(2, Math.floor(metadata.height * 0.2)) });
      return;
    }
    if (!selection || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const dx = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0;
    const dy = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0;
    const next = { ...selection };
    if (event.shiftKey) {
      next.width = Math.max(2, Math.min(metadata.width - next.x, next.width + dx));
      next.height = Math.max(2, Math.min(metadata.height - next.y, next.height + dy));
    } else {
      next.x = Math.max(0, Math.min(metadata.width - next.width, next.x + dx));
      next.y = Math.max(0, Math.min(metadata.height - next.height, next.y + dy));
    }
    onSelectionChange(next);
  }

  function moveTime(delta) {
    if (accepted && videoRef.current) videoRef.current.currentTime = Math.max(0, Math.min(metadata.duration, videoRef.current.currentTime + delta));
  }

  // Se representan solo estados comunicados por la aplicación o AWS Batch.
  const waitingTitle = submitting ? 'Enviando tu vídeo' : jobStatus === 'RECOVERING' ? 'Consultando tu trabajo' : jobStatus === 'SUBMITTING' ? 'Preparando tu trabajo' : jobStatus === 'RUNNING' ? 'Procesando vídeo' : jobStatus === 'STARTING' ? 'Preparando el procesamiento' : 'Tu vídeo está en cola';
  const waitingDetail = submitting ? 'Estamos subiendo los archivos.' : jobStatus === 'RECOVERING' ? 'Estamos recuperando el estado del trabajo.' : jobStatus === 'SUBMITTING' ? 'Estamos enviando el trabajo a la cola.' : jobStatus === 'RUNNING' ? 'Estamos procesando tu vídeo.' : jobStatus === 'STARTING' ? 'Estamos preparando los recursos necesarios.' : 'Estamos esperando recursos para comenzar.';
  const editorAvailable = accepted && !busy && !resultUrl;

  return (
    <div className="screen">
      <div>
        <div className="display instrument-display" ref={displayRef}>
          <video ref={videoRef} src={sourceUrl || undefined} playsInline preload="metadata" className="instrument-hidden-video" onLoadedMetadata={onMetadataLoaded} onError={onVideoError} />
          {/* Al recuperar un trabajo mantenemos el lienzo inicial hasta conocer su estado.
              Los controles siguen bloqueados para evitar enviar otro por accidente. */}
          {busy && jobStatus !== 'RECOVERING' ? (
            <div className="instrument-empty instrument-wait"><strong>{waitingTitle}</strong><span>{waitingDetail}</span></div>
          ) : resultUrl ? (
            <video className="instrument-result-player" src={resultUrl} controls playsInline aria-label="Vídeo procesado" />
          ) : accepted && metadata ? (
            <canvas ref={canvasRef} className={`instrument-canvas ${marking && !playing ? 'can-mark' : ''}`} style={{ '--video-aspect': metadata.width / metadata.height }} tabIndex={0} role="img" aria-label="Fotograma. Pausa el vídeo. Pulsa Intro para crear una selección, usa flechas para moverla y Mayúsculas con flechas para cambiar su tamaño." onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={finishSelection} onPointerCancel={() => { dragStartRef.current = null; setDraftSelection(null); }} onKeyDown={onSelectionKeyDown} />
          ) : (
            <div className="instrument-empty"><strong>{sourceUrl ? (metadata ? 'Vídeo no admitido' : 'Leyendo el vídeo…') : 'Tu vídeo aparecerá aquí'}</strong><span>{sourceUrl ? 'Consulta el mensaje de estado.' : 'Carga un MP4 para empezar.'}</span></div>
          )}
        </div>
        <div className="transport">
          <div className="playwrap"><div className="tiny">REPRODUCIR</div><button className="play" onClick={togglePlayback} disabled={!editorAvailable || Boolean(draftSelection)} aria-label={playing ? 'Pausar' : 'Reproducir'}><svg className="transport-icon" viewBox="0 0 24 24" aria-hidden="true">{playing ? <path d="M7 5h4v14H7zm6 0h4v14h-4z" /> : <path d="M8 4.5 20 12 8 19.5z" />}</svg></button></div>
          <div className="timeline"><div className="time">{editorAvailable ? timeLabel(currentTime) : '00:00.0'} / {editorAvailable ? timeLabel(metadata?.duration) : '00:00.0'}</div><div className="film instrument-film" aria-hidden="true">{editorAvailable && timelineFrames.map((frame, index) => <img key={index} src={frame} alt="" />)}</div><input className="range" type="range" min="0" max={metadata?.duration || 0} step="0.01" value={Math.min(currentTime, metadata?.duration || 0)} onChange={(event) => { if (videoRef.current) videoRef.current.currentTime = Number(event.target.value); }} aria-label="Posición del vídeo" disabled={!editorAvailable} /></div>
        </div>
      </div>
      <aside className="sidebar" aria-label="Información del vídeo">
        <div className="thumb instrument-thumb" aria-hidden="true">{accepted ? <canvas ref={thumbnailRef} width="180" height="105" /> : '▧'}</div>
        <div className="meta"><strong>VÍDEO</strong><div className="file-name" title={file?.name}>{file?.name || (busy ? 'TRABAJO EN CURSO' : resultUrl ? 'VÍDEO PROCESADO' : 'SIN VÍDEO CARGADO')}</div><span>{metadata ? `${metadata.width} × ${metadata.height}` : '—'}</span><br /><span>{metadata ? timeLabel(metadata.duration) : '—'}</span></div>
        <div className="meta"><strong>ÁREA SELECCIONADA</strong><span>{selection ? `X: ${selection.x}  Y: ${selection.y}` : busy || resultUrl ? 'SELECCIÓN ENVIADA' : 'SIN SELECCIÓN'}</span><br />{selection ? `${selection.width} × ${selection.height} px` : 'RECTÁNGULO'}</div>
        {jobContent}
        <div className="side-buttons"><button onClick={() => moveTime(-1)} disabled={!editorAvailable} aria-label="Retroceder un segundo">◀◀</button><button onClick={() => moveTime(1)} disabled={!editorAvailable} aria-label="Avanzar un segundo">▶▶</button><button onClick={() => displayRef.current?.requestFullscreen?.()} disabled={!editorAvailable && !resultUrl} aria-label="Pantalla completa">⛶</button></div>
      </aside>
    </div>
  );
}
