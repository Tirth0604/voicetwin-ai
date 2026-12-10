import { defineConfig } from "@playwright/test"

// Runs against a live stack: API on :8000 (with TTS workers + Groq key) and `npm run start` on :3000.
export default defineConfig({
  testDir: "e2e",
  timeout: 180_000,
  expect: { timeout: 30_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "off",
    permissions: ["microphone"],
    launchOptions: {
      // a synthetic microphone so recording and the live agent work headless
      args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"],
      executablePath: process.env.PW_CHROMIUM ?? undefined,
    },
  },
})
