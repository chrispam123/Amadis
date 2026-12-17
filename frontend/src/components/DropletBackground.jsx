import { useEffect, useRef } from 'react';
import '../droplet-background.css';

export default function DropletBackground() {
  const canvasRef = useRef(null);
  const cursorRef = useRef(null);
  useEffect(() => {
    const canvas = canvasRef.current;
    const cursor = cursorRef.current;
    const instrument = document.querySelector('.machine');
    const desktop = matchMedia('(min-width: 769px) and (hover: hover) and (pointer: fine)');
    const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    let cleanupScene = null;
    let currentRun = 0;
function restoreCursor() {
  document.body.classList.remove('gota-activa');
  cursor.classList.remove('visible');
}

// El entorno se dibuja una vez: su figura violeta sugiere el aparato sin capturar la página.
function createEnvironment(THREE) {
  const textureCanvas = document.createElement('canvas');
  textureCanvas.width = 1024;
  textureCanvas.height = 512;
  const context = textureCanvas.getContext('2d');
  const gradient = context.createLinearGradient(0, 0, 0, 512);
  gradient.addColorStop(0, '#dfc1d5');
  gradient.addColorStop(.32, '#bc8eae');
  gradient.addColorStop(.62, '#77537e');
  gradient.addColorStop(1, '#291b38');
  context.fillStyle = gradient;
  context.fillRect(0, 0, 1024, 512);
  // Franjas oscuras y fuentes de luz pequeñas dan contraste al vidrio.
  context.fillStyle = 'rgba(45, 29, 55, .38)';
  context.fillRect(35, 75, 78, 305);
  context.fillRect(890, 62, 65, 300);
  context.fillStyle = '#fff5f1';
  context.fillRect(150, 60, 38, 105);
  context.fillRect(780, 52, 58, 64);

  // Silueta artística del instrumento: carcasa, pantalla y tres botones.
  context.fillStyle = '#321a43';
  context.beginPath(); context.roundRect(290, 188, 444, 204, 32); context.fill();
  context.fillStyle = '#65416f';
  context.beginPath(); context.roundRect(300, 196, 424, 184, 26); context.fill();
  context.fillStyle = '#21142d';
  context.beginPath(); context.roundRect(319, 210, 386, 106, 15); context.fill();
  context.fillStyle = '#e0b7cf';
  context.beginPath(); context.roundRect(320, 330, 108, 28, 7); context.fill();
  context.fillStyle = '#91b8dd';
  context.beginPath(); context.roundRect(457, 330, 108, 28, 7); context.fill();
  context.fillStyle = '#f17f76';
  context.beginPath(); context.roundRect(594, 330, 108, 28, 7); context.fill();
  const texture = new THREE.CanvasTexture(textureCanvas);
  texture.mapping = THREE.EquirectangularReflectionMapping;
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

async function startScene() {
  if (!desktop.matches || cleanupScene) return;
  const run = ++currentRun;

  try {
    // Se carga solo en escritorio; la carpeta vendor contiene Three.js para la maqueta.
    const THREE = await import('three');
    if (run !== currentRun || !desktop.matches) return;
    const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setClearColor(0x000000, 0);
    renderer.transmissionResolutionScale = 0.5;
    const scene = new THREE.Scene();
    const environment = createEnvironment(THREE);
    scene.environment = environment;
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 3000);
    camera.position.z = 1000;
    const geometry = new THREE.SphereGeometry(1, 32, 24);
    // El mapa es único; al asignarlo al material, cada copia puede orientar su reflejo.
    const material = new THREE.MeshPhysicalMaterial({ color: 0xe6c7dc, metalness: 0, roughness: 0.06, transmission: 0.78, thickness: 1.15, ior: 1.33, clearcoat: 1, clearcoatRoughness: 0.06, envMap: environment, envMapIntensity: 1.35 });
    // Una luz ambiental suave conserva el vidrio legible sin igualar todos los brillos.
    scene.add(new THREE.HemisphereLight(0xfff9f4, 0x754a8c, 0.75));
    const light = new THREE.DirectionalLight(0xffffff, 0.65);
    light.position.set(-200, 400, 800);
    scene.add(light);

    // Dos luces compartidas iluminan de forma distinta según la posición de cada gota.
    const whiteLight = new THREE.PointLight(0xffffff, 42000, 0, 2);
    const coralLight = new THREE.PointLight(0xffb9aa, 39000, 0, 2);
    scene.add(whiteLight, coralLight);

    // Las gotas comparten geometría y textura; las copias de material permiten orientar el reflejo.
    const definitions = [
      { x: .08, y: .24, r: 94, speed: .22, phase: 1.4 },
      { x: .90, y: .19, r: 57, speed: .29, phase: 2.8 },
      { x: .07, y: .69, r: 50, speed: .21, phase: 4.1 },
      { x: .94, y: .61, r: 37, speed: .33, phase: .4 },
      { x: .22, y: .09, r: 30, speed: .26, phase: 5.2 },
      { x: .77, y: .10, r: 28, speed: .31, phase: 3.4 },
    ];
    const meshes = definitions.map((definition) => {
      const mesh = new THREE.Mesh(geometry, material.clone());
      scene.add(mesh);
      return mesh;
    });
    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let width = 0;
    let height = 0;
    let animationId = 0;
    let lastFrame = 0;
    let cursorActive = false;

    function resize() {
      width = window.innerWidth;
      height = window.innerHeight;
      renderer.setSize(width, height, false);
      // Las luces permanecen ligadas a la composición, también al cambiar el tamaño de ventana.
      whiteLight.position.set(-width * .34, height * .26, 220);
      coralLight.position.set(width * .34, -height * .14, 220);
      // Las unidades de la cámara equivalen a píxeles CSS para situar las gotas.
      camera.left = -width / 2; camera.right = width / 2;
      camera.top = height / 2; camera.bottom = -height / 2;
      camera.updateProjectionMatrix();
    }
    function render(time) {
      animationId = 0;
      if (document.hidden) { animationId = 0; return; }
      if (time - lastFrame >= 1000 / 30 || !lastFrame) {
        lastFrame = time;
        const seconds = reducedMotion.matches ? 0 : time / 1000;
        // La posición del aparato se mide en pantalla, incluso después de desplazar la página.
        const bounds = instrument.getBoundingClientRect();
        const centerX = bounds.left + bounds.width / 2;
        const centerY = bounds.top + bounds.height / 2;
        definitions.forEach((item, index) => {
          const drop = meshes[index];
          const swayX = reducedMotion.matches ? 0 : Math.sin(seconds * item.speed + item.phase) * 15;
          const swayY = reducedMotion.matches ? 0 : Math.cos(seconds * item.speed * .8 + item.phase) * 20;
          drop.position.set((item.x - .5) * width + swayX, (.5 - item.y) * height + swayY, 0);
          drop.scale.setScalar(item.r);
          drop.rotation.z = reducedMotion.matches ? 0 : Math.sin(seconds * .17 + item.phase) * .12;
          // Orientamos el entorno hacia el aparato con una regla común a todas las gotas.
          // Es una aproximación artística: el mapa no captura la página real.
          const dx = centerX - (drop.position.x + width / 2);
          const dy = centerY - (height / 2 - drop.position.y);
          const distance = Math.hypot(dx, dy) || 1;
          drop.material.envMapRotation.set(dy / distance * .45, -Math.PI / 2 - dx / distance * .8, 0);
        });
        renderer.render(scene, camera);
      }
      if (!reducedMotion.matches) animationId = requestAnimationFrame(render);
    }
    function redraw() {
      if (document.hidden || animationId) return;
      lastFrame = 0;
      animationId = requestAnimationFrame(render);
    }
    function onPointer(event) {
      if (event.pointerType !== 'mouse') return;
      const target = document.elementFromPoint(event.clientX, event.clientY);
      if (target && instrument.contains(target)) {
        cursorActive = false; restoreCursor(); return;
      }
      if (!cursorActive) {
        pointer.set((event.clientX / width) * 2 - 1, -(event.clientY / height) * 2 + 1);
        raycaster.setFromCamera(pointer, camera);
        if (raycaster.intersectObjects(meshes, false).length) cursorActive = true;
      }
      if (cursorActive) {
        document.body.classList.add('gota-activa');
        cursor.classList.add('visible');
        cursor.style.left = `${event.clientX}px`;
        cursor.style.top = `${event.clientY}px`;
      }
    }
    function resetPointer() { cursorActive = false; restoreCursor(); }
    function onResize() { resize(); redraw(); }
    function onVisibility() {
      if (!document.hidden) redraw();
      else { cancelAnimationFrame(animationId); animationId = 0; resetPointer(); }
    }
    resize(); redraw();
    window.addEventListener('resize', onResize);
    window.addEventListener('pointermove', onPointer);
    window.addEventListener('blur', resetPointer);
    document.addEventListener('pointerleave', resetPointer);
    document.addEventListener('visibilitychange', onVisibility);
    reducedMotion.addEventListener('change', redraw);

    cleanupScene = () => {
      cancelAnimationFrame(animationId);
      window.removeEventListener('resize', onResize);
      window.removeEventListener('pointermove', onPointer);
      window.removeEventListener('blur', resetPointer);
      document.removeEventListener('pointerleave', resetPointer);
      document.removeEventListener('visibilitychange', onVisibility);
      reducedMotion.removeEventListener('change', redraw);
      meshes.forEach((mesh) => mesh.material.dispose());
      geometry.dispose(); material.dispose(); environment.dispose(); renderer.dispose();
      restoreCursor();
    };
  } catch (error) {
    restoreCursor();
    console.error('No se pudo iniciar la escena de gotas:', error);

  }
}

function updateDesktop() {
  if (desktop.matches) startScene();
  else {
    currentRun += 1;
    cleanupScene?.(); cleanupScene = null;

  }
}
desktop.addEventListener('change', updateDesktop);
updateDesktop();
return () => {
  currentRun += 1;
  desktop.removeEventListener('change', updateDesktop);
  cleanupScene?.();
  restoreCursor();
};
  }, []);
  return <><canvas ref={canvasRef} className="gotas-lienzo" aria-hidden="true" /><div ref={cursorRef} className="gota-cursor" aria-hidden="true" /></>;
}
