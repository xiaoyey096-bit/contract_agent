import { defineConfig } from '@playwright/test'
const baseURL = 'http://127.0.0.1:5173'
export default defineConfig({
  use: { baseURL, channel: 'chrome' },
  webServer: { command: 'npm run dev -- --strictPort', url: baseURL, reuseExistingServer: true },
})
