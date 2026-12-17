import logo from '../assets/amadis-logo.png';
import '../amadis-brand.css';

// La marca es decorativa: el título principal de la página se mantiene independiente.
export default function AmadisBrand() {
  return (
    <div className="amadis-brand-container" aria-label="Amadís">
      <div className="amadis-symbol-wrapper" aria-hidden="true">
        <img className="amadis-symbol-img" src={logo} alt="" />
        <span className="amadis-particle amadis-particle-1" />
        <span className="amadis-particle amadis-particle-2" />
        <span className="amadis-particle amadis-particle-3" />
      </div>
      <span className="amadis-wordmark">Amadís</span>
    </div>
  );
}
