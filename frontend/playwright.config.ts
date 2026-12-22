import { defineConfig, devices } from "@playwright/test"

// Not the dev server's port, so the tests never run against whatever is being worked on
const PORT = Number(process.env.E2E_PORT || 4173)

// The tests load the app about 300 times, which is much faster from a build than from the dev
// server. "production" is what users get. "development" has React's warnings, which fail a test like
// any other console error. CI runs both.
const MODE = process.env.E2E_BUILD === "development" ? "development" : "production"
const OUT = `node_modules/.e2e/${MODE}`

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? "100%" : "50%",
  reporter: [["html", { open: "never" }], ["list"]],
  use: {
    baseURL: `http://localhost:${PORT}`,
    trace: process.env.CI ? "on-first-retry" : "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npx vite build --mode ${MODE} --outDir ${OUT} && npx vite preview --outDir ${OUT} --port ${PORT} --strictPort`,
    env: { NODE_ENV: MODE },
    url: `http://localhost:${PORT}`,
    reuseExistingServer: false,
  },
})
