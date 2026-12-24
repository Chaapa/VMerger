import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  timeout: 30000,
  use: {
    baseURL:
      process.env.TEST_VM_PORT && /^\d{4,5}$/.test(process.env.TEST_VM_PORT)
        ? `http://127.0.0.1:${process.env.TEST_VM_PORT}`
        : "http://127.0.0.1:8000",
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    headless: true,
  },
  reporter: "list",
});
