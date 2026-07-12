import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Talking to the FastAPI backend directly via API_BASE (src/config.js) instead
// of a dev-server proxy — the backend already sends permissive CORS headers
// (allow_origins=["*"]), so a proxy would just add an unnecessary layer.
export default defineConfig({
  plugins: [react()],
})
