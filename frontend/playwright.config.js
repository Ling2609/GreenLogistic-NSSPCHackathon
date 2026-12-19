// End-to-end tests: a real API (fresh SQLite database, sample data, demo accounts) and the built dashboard.
// Run with `npm run e2e`. Set PYTHON to the Python that has requirements.txt installed.
import { defineConfig, devices } from '@playwright/test'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const API_PORT = 8765
const WEB_PORT = 4173
const db = join(tmpdir(), `gl-e2e-${process.pid}.db`)
const python = process.env.PYTHON || 'python3'

export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false, // the tests share one database and walk through a day in order
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: 'off',
    ...(process.env.PW_CHROMIUM ? { launchOptions: { executablePath: process.env.PW_CHROMIUM } } : {}),
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 900 } } },
  ],
  webServer: [
    {
      command: `${python} -m uvicorn main:app --port ${API_PORT}`,
      cwd: '..',
      url: `http://127.0.0.1:${API_PORT}/api/status`,
      env: {
        DATABASE_URL: `sqlite:///${db}`,
        GREENLOGISTICS_DATASET: join(tmpdir(), 'no-workbook.xlsx'),
        GREENLOGISTICS_ORIGINS: `http://127.0.0.1:${WEB_PORT},http://localhost:${WEB_PORT}`,
        GREENLOGISTICS_SOLVER: 'greedy',
      },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npx vite build && npx vite preview --port ${WEB_PORT} --strictPort --host 127.0.0.1`,
      url: `http://127.0.0.1:${WEB_PORT}`,
      env: { VITE_API_URL: `http://127.0.0.1:${API_PORT}` },
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
})
