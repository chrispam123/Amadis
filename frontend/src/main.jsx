import React from 'react';
import { createRoot } from 'react-dom/client';
import InstrumentApp from './InstrumentApp.jsx';
import './instrumento.css';
import './instrumento-app.css';

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <InstrumentApp />
  </React.StrictMode>,
);
