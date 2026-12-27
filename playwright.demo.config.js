const { defineConfig } = require("@playwright/test");

const baseURL = "http://127.0.0.1:8501";

module.exports = defineConfig({
  testDir: "./tests",
  testMatch: "**/record-demo.spec.js",
  fullyParallel: false,
  workers: 1,
  retries: 0, // Each recording needs a fresh isolated database.
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: "list",
  outputDir: "test-results/demo",
  use: {
    browserName: "chromium",
    baseURL,
    viewport: { width: 1440, height: 1080 },
    colorScheme: "light",
    trace: "retain-on-failure",
  },
  webServer: {
    // Match the documented startup command; never reuse a running user app.
    command: "python -m scripts.launch_v1_demo --port 8501",
    url: baseURL + "/_stcore/health",
    reuseExistingServer: false,
    timeout: 90_000,
    env: {
      MEMORYLAB_RETRIEVAL_MODE: "keyword",
      MEMORYLAB_TOP_K: "3",
      MEMORYLAB_MIN_SCORE: "0.25",
      STREAMLIT_SERVER_HEADLESS: "true",
      STREAMLIT_BROWSER_GATHER_USAGE_STATS: "false",
    },
    stdout: "pipe",
    stderr: "pipe",
    ...(process.platform === "win32" ? {} : {
      gracefulShutdown: { signal: "SIGINT", timeout: 5000 },
    }),
  },
});
