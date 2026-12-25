import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './lib/theme' // before anything is shown
import App from './App.tsx'
import { AuthGate } from './components/AuthGate'
import { startLanguage } from './lib/i18n'

// Even the first text is in the right language
void startLanguage().then(() => createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthGate>
      <App />
    </AuthGate>
  </StrictMode>,
))
