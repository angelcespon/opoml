import { fileURLToPath } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

import { secretVariables } from './src/lib/secret-guard.ts'

/** Stops a build that would publish a secret key. */
function refuseSecretKeys(): Plugin {
  return {
    name: 'refuse-secret-keys',
    apply: 'build',
    // config.env is what Vite will write, from .env files and the environment.
    configResolved(config) {
      const names = secretVariables(config.env)
      if (names.length === 0) return

      // Names only: build logs are kept and shared.
      throw new Error(
        `${names.join(', ')}: secret key. Every VITE_* value is published with the web. Use the public key and rotate the secret one.`,
      )
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [refuseSecretKeys(), react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  // The API only allows this origin (FRONTEND_ORIGINS in the backend .env).
  server: { port: 5173, strictPort: true },
})
