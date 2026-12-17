import { useEffect, useRef, useState } from 'react';
import InstrumentEditor from './components/InstrumentEditor.jsx';
import DropletBackground from './components/DropletBackground.jsx';
import AmadisBrand from './components/AmadisBrand.jsx';
import { createMaskBlob } from './utils/createMask.js';
import { formatDuration, validateVideo } from './utils/videoMetadata.js';
import { getJobStatus, processVideo } from './utils/api.js';

export default function InstrumentApp() {
  const videoRef = useRef(null);
  const fileInputRef = useRef(null);
  const [file, setFile] = useState(null);
  const [sourceUrl, setSourceUrl] = useState('');
  const [metadata, setMetadata] = useState(null);
  const [accepted, setAccepted] = useState(false);
  const [selection, setSelection] = useState(null);
  const [marking, setMarking] = useState(true);
  const [message, setMessage] = useState('Selecciona un vídeo MP4 para empezar.');
  const [messageKind, setMessageKind] = useState('neutral');
  const [submitting, setSubmitting] = useState(false);
  // El identificador permite recuperar el estado del trabajo tras recargar la página.
  const [job, setJob] = useState(() => {
    const jobId = localStorage.getItem('prop004-current-job');
    return jobId ? { jobId, status: 'RECOVERING' } : null;
  });
  const jobFinished = job && ['SUCCEEDED', 'FAILED', 'CAPACITY_EXHAUSTED'].includes(job.status);
  const busy = submitting || Boolean(job && !jobFinished);
  const visibleJobStatus = {
    RECOVERING: 'Consultando estado', SUBMITTING: 'Enviando a la cola', SUBMITTED: job?.capacityPhase === 'ONDEMAND' ? 'Buscando capacidad On-Demand' : 'En cola', PENDING: job?.capacityPhase === 'ONDEMAND' ? 'Buscando capacidad On-Demand' : 'En cola', RUNNABLE: job?.capacityPhase === 'ONDEMAND' ? 'Buscando capacidad On-Demand' : 'En cola',
    STARTING: 'Preparando el procesamiento', RUNNING: 'Procesando vídeo', SUCCEEDED: 'Completado', FAILED: 'Error',
    CAPACITY_EXHAUSTED: 'Cancelado por falta de capacidad',
  }[job?.status] || job?.status;

  useEffect(() => () => { if (sourceUrl) URL.revokeObjectURL(sourceUrl); }, [sourceUrl]);

  // El proceso de GPU es asíncrono; se consulta sin mantener una petición abierta.
  useEffect(() => {
    if (!job?.jobId || jobFinished) return undefined;
    let cancelled = false;
    let timer;
    const poll = async () => {
      try {
        const current = await getJobStatus(job.jobId);
        if (cancelled) return;
        setJob(current);
        if (current.status === 'SUCCEEDED') { setMessage('El vídeo procesado está listo para descargar.'); setMessageKind('success'); return; }
        if (current.status === 'CAPACITY_EXHAUSTED') {
          localStorage.removeItem('prop004-current-job');
          setMessage(current.message || 'Trabajo cancelado por falta de capacidad. Puedes volver a intentarlo más tarde.');
          setMessageKind('error');
          return;
        }
        if (current.status === 'FAILED') { setMessage(current.message || 'El procesamiento terminó con un error.'); setMessageKind('error'); return; }
        // Si la consulta se recupera tras un error, volvemos a mostrar el estado real.
        setMessageKind('neutral');
      } catch (error) {
        if (!cancelled) { setMessage(error.message || 'No se pudo consultar el estado. Se volverá a intentar.'); setMessageKind('error'); }
      }
      if (!cancelled) timer = setTimeout(poll, 5000);
    };
    timer = setTimeout(poll, 3000);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [job?.jobId, job?.status === 'SUCCEEDED', job?.status === 'FAILED', job?.status === 'CAPACITY_EXHAUSTED']);

  function selectVideo(event) {
    const nextFile = event.target.files?.[0];
    if (jobFinished) { localStorage.removeItem('prop004-current-job'); setJob(null); }
    setAccepted(false); setMetadata(null); setSelection(null); setMarking(true); setFile(nextFile || null);
    setMessage(nextFile ? 'Leyendo las propiedades del vídeo…' : 'Selecciona un vídeo MP4 para empezar.');
    setMessageKind('neutral');
    setSourceUrl(nextFile ? URL.createObjectURL(nextFile) : '');
  }

  function handleMetadataLoaded() {
    const video = videoRef.current;
    if (!video || !file) return;
    const result = validateVideo(file, video);
    setMetadata({ width: result.width, height: result.height, duration: result.duration, durationLabel: formatDuration(result.duration) });
    setAccepted(result.valid);
    setMessage(result.valid ? 'Vídeo admitido. Pausa el vídeo y selecciona la zona fija de la marca.' : result.issues.join(' '));
    setMessageKind(result.valid ? 'success' : 'error');
    if (result.valid) video.currentTime = 0;
  }

  function handleVideoError() {
    setAccepted(false); setMetadata(null);
    setMessage('No se pudo abrir el vídeo. Comprueba que sea un MP4 reproducible por este navegador.');
    setMessageKind('error');
  }

  async function startProcessing() {
    if (!file || !metadata || !selection || !accepted || busy) return;
    videoRef.current?.pause();
    setSubmitting(true); setJob(null); localStorage.removeItem('prop004-current-job');
    setMessage('Preparando la subida…'); setMessageKind('neutral');
    try {
      // El PNG se crea automáticamente con las dimensiones originales del vídeo.
      const mask = await createMaskBlob(metadata.width, metadata.height, selection);
      const result = await processVideo(file, mask);
      setJob(result); localStorage.setItem('prop004-current-job', result.jobId);
      setMessage('Trabajo aceptado. El vídeo se procesará en segundo plano.'); setMessageKind('success');
    } catch (error) {
      setMessage(error.message || 'No se pudo iniciar el procesamiento.'); setMessageKind('error');
    } finally { setSubmitting(false); }
  }

  function resetAfterDownloadStarts() {
    // El navegador no informa del final de una descarga de otro origen.
    window.setTimeout(() => {
      localStorage.removeItem('prop004-current-job'); setJob(null); setFile(null); setSourceUrl('');
      setMetadata(null); setAccepted(false); setSelection(null); setMarking(true);
      setMessage('Selecciona un vídeo MP4 para empezar.'); setMessageKind('neutral');
      if (fileInputRef.current) fileInputRef.current.value = '';
    }, 1000);
  }

  const jobContent = (
    <div className="meta instrument-job">
      <strong>ESTADO</strong><span>{submitting ? 'Subiendo archivos' : visibleJobStatus || (accepted ? 'Vídeo preparado' : 'Listo para cargar')}</span>
      {job?.downloadUrl && <a className="instrument-download" href={job.downloadUrl} target="_blank" rel="noopener noreferrer" onClick={resetAfterDownloadStarts}>↓ &nbsp; DESCARGAR VÍDEO</a>}
    </div>
  );

  return (
    <><DropletBackground /><main className="wrap">
      <AmadisBrand />
      <header className="page-header"><div className="eyebrow">Instrumento de eliminación de marcas de agua</div><h1>Tu vídeo, en el centro<span>.</span></h1><p>Un espacio para seleccionar, restaurar y devolverle protagonismo a lo que quieres mostrar.</p></header>
      <div className="instrument-scale"><div className="machine">
        <InstrumentEditor videoRef={videoRef} sourceUrl={sourceUrl} metadata={metadata} accepted={accepted} selection={selection} marking={marking && !busy} file={file} busy={busy} submitting={submitting} jobStatus={job?.status} resultUrl={job?.status === 'SUCCEEDED' ? job.videoUrl : undefined} onMetadataLoaded={handleMetadataLoaded} onVideoError={handleVideoError} onSelectionChange={(next) => { setSelection(next); setMessage('Zona seleccionada. Comprueba que cubre toda la marca.'); setMessageKind('success'); }} jobContent={jobContent} />
        <div className="controls">
          <div className="bay"><label className={`upload ${busy ? 'is-disabled' : ''}`}>⇧ &nbsp; CARGAR<input ref={fileInputRef} type="file" accept="video/mp4,.mp4" onChange={selectVideo} disabled={busy} aria-label="Cargar vídeo MP4" /></label></div>
          <div className="bay"><button className={`mark ${marking ? 'active' : ''}`} onClick={() => setMarking((value) => !value)} aria-pressed={marking} disabled={!accepted || busy || Boolean(job?.videoUrl)}><span>▱</span>MARCAR</button><button className="tool" aria-label="Selección rectangular" onClick={() => setMarking(true)} disabled={!accepted || busy || Boolean(job?.videoUrl)}>⬚</button><button className="tool future-tool" aria-label="Círculo no disponible" disabled>◌</button><button className="tool future-tool" aria-label="Pincel no disponible" disabled>✎</button></div>
          <div className="bay"><button className="process" onClick={startProcessing} disabled={!accepted || !selection || busy || Boolean(job?.videoUrl)}>{submitting ? 'SUBIENDO…' : busy ? 'EN CURSO…' : '✦  PROCESAR'}</button></div>
        </div>
      </div></div>
      <p className={`status instrument-status ${messageKind}`} role="status">{busy && job?.jobId && messageKind !== 'error' ? 'Puedes actualizar esta página para consultar el estado.' : message}</p>
      {accepted && !busy && !job?.videoUrl && <p className="instrument-help">Pausa el vídeo y arrastra para marcar. Con teclado: enfoca el vídeo y pulsa Intro; usa flechas para mover y Mayúsculas con flechas para cambiar el tamaño.</p>}
    </main></>
  );
}
