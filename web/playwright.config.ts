import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  reporter: [["list"]],
  use: { baseURL: "https://localhost:5173", ignoreHTTPSErrors: true, headless: true, screenshot: "only-on-failure" },
  outputDir: "../.e2e-results",
});
