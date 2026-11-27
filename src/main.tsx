import { Component, StrictMode } from 'react'
import type { ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

/** Never leave a blank page: show the error and offer to clear this browser's saved lab state. */
class Crash extends Component<{ children: ReactNode }, { error?: Error }> {
  state: { error?: Error } = {}
  static getDerivedStateFromError(error: Error) {
    return { error }
  }
  componentDidCatch(error: Error) {
    console.error('Flood Simulation failed to render:', error)
  }
  render() {
    const { error } = this.state
    if (!error) return this.props.children
    const reset = () => {
      try {
        for (const key of Object.keys(localStorage)) if (key.startsWith('indus-lab-')) localStorage.removeItem(key)
      } catch {
        /* storage unavailable: reload anyway */
      }
      location.reload()
    }
    return (
      <div style={{ padding: 24, color: '#dcefe9', font: '14px system-ui, sans-serif', background: '#081116', minHeight: '100vh' }}>
        <h1 style={{ fontSize: 18 }}>Flood Simulation could not start</h1>
        <p>Error: <code style={{ color: '#f39a86' }}>{error.message}</code></p>
        <p>This is often caused by a scenario saved in this browser by an older version of the lab.</p>
        <button onClick={reset} style={{ padding: '8px 14px', background: '#7de1bc', color: '#081116', border: 0, borderRadius: 4, fontWeight: 600, cursor: 'pointer' }}>
          Reset saved lab state and reload
        </button>{' '}
        <button onClick={() => location.reload()} style={{ padding: '8px 14px', background: 'transparent', color: '#dcefe9', border: '1px solid #2a4149', borderRadius: 4, cursor: 'pointer' }}>
          Reload
        </button>
      </div>
    )
  }
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Crash>
      <App />
    </Crash>
  </StrictMode>,
)
