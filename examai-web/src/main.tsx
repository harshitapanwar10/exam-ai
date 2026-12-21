import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, HashRouter } from 'react-router-dom'
import { Capacitor } from '@capacitor/core'
import App from './App'
import { nativeConfigProblem } from './lib/api'
import { AuthProvider } from './lib/auth'
import { ToastProvider } from './components/ui'
import './styles.css'

// inside the Android WebView there is no server to fall back to index.html on reload, so use hash routes there
const Router = Capacitor.isNativePlatform() ? HashRouter : BrowserRouter

const ConfigError = () => (
  <div style={{ padding: 24, fontFamily: 'system-ui', maxWidth: 520, margin: '12vh auto' }}>
    <h1 style={{ fontSize: 22 }}>EXAMAI is not configured</h1>
    <p>{nativeConfigProblem}</p>
    <p style={{ color: '#5b6b7f' }}>This build cannot reach the server. Rebuild the app with a valid HTTPS <code>VITE_API_URL</code> (see the Android build instructions).</p>
  </div>)

createRoot(document.getElementById('root')!).render(nativeConfigProblem ? <ConfigError /> :
  <React.StrictMode><Router><ToastProvider><AuthProvider><App /></AuthProvider></ToastProvider></Router></React.StrictMode>)
