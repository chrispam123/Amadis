export function createMaskBlob(width, height, selection) {
  return new Promise((resolve, reject) => {
    if (!width || !height || !selection) {
      reject(new Error('Faltan las dimensiones del vídeo o la selección.'));
      return;
    }

    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    if (!context) {
      reject(new Error('El navegador no pudo crear la máscara.'));
      return;
    }

    // La máscara usa negro para conservar y blanco para reconstruir.
    context.fillStyle = '#000000';
    context.fillRect(0, 0, width, height);
    context.fillStyle = '#ffffff';
    context.fillRect(selection.x, selection.y, selection.width, selection.height);
    canvas.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error('No se pudo exportar la máscara PNG.'));
    }, 'image/png');
  });
}
