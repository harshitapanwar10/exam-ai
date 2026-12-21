import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'in.examai.app',
  appName: 'EXAMAI',
  webDir: 'dist',
  // The WebView origin is https://localhost. Add it (and capacitor://localhost) to the backend CORS_ALLOWED_ORIGINS.
  // No `server.url` and no cleartext: the app only ever loads its own bundled files and talks to the HTTPS API.
  server: { androidScheme: 'https', cleartext: false },
  android: { allowMixedContent: false },
}
export default config
