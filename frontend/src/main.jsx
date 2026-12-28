import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App.jsx';
import ErrorBoundary from './components/ErrorBoundary.jsx';
import { installGlobalErrorHandlers } from './crashReporter.js';

async function bootstrap() {
  if (import.meta.env.MODE === 'demo') {
    const { installDemoBackend } = await import('./demo/mockBackend.js');
    installDemoBackend();
  }

  installGlobalErrorHandlers();

  createRoot(document.getElementById('root')).render(
    <StrictMode>
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </StrictMode>
  );
}

bootstrap();
