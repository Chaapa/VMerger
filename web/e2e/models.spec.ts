import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const env = readFileSync(process.env.TEST_ENV || resolve("..", ".env"), "utf8");
const token =
  process.env.APP_TOKEN || env.match(/^APP_TOKEN=([^\r\n]+)/m)?.[1]?.trim();
test.beforeEach(async ({ page, baseURL }) => {
  const result = await page.request.post("/api/session", {
    data: { token },
    headers: { Origin: baseURL!, "X-VMerger-Request": "1" },
  });
  expect(result.ok()).toBeTruthy();
});
test.afterEach(async ({ page, baseURL }) => {
  await page.request.delete("/api/session", {
    headers: { Origin: baseURL!, "X-VMerger-Request": "1" },
  });
});
test("local and provider keys stay separate", async ({
  page,
  context,
  baseURL,
}) => {
  await context.route("**/*", (route) =>
    new URL(route.request().url()).origin === baseURL
      ? route.continue()
      : route.abort(),
  );
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("AI models").click();
  await button("Claude").click();
  await button("API key").click();
  await page.getByLabel("Anthropic API key").fill("demo-browser-fixture");
  await button("Use for cloud drafts").click();
  await expect(button("AI models")).toHaveText(/Claude/);
  expect(
    await page.evaluate(() =>
      JSON.stringify([localStorage, sessionStorage]).includes(
        "demo-browser-fixture",
      ),
    ),
  ).toBeFalsy();
  await page.reload();
  await button("AI models").click();
  await expect(button("Remove key")).toBeVisible();
  await button("Gemini").click();
  await button("API key").click();
  await expect(page.getByLabel("Google API key")).toHaveValue("");
  await button("Claude Connected").click();
  await button("Remove key").click();
  await expect(page.getByLabel("Anthropic API key")).toHaveValue("");
  await page.setViewportSize({ width: 390, height: 844 });
  const dialog = page.getByRole("dialog");
  expect(
    await dialog.evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(1);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});

test("optional local setup can be cancelled, retried and switched without leaving a project", async ({
  page,
}) => {
  const state = {
    running: false,
    cancelling: false,
    installed: false,
    enabled: false,
    error: "",
    percent: 0,
  };
  const actions: string[] = [];
  await page.route("**/api/config", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      json: {
        ...(await response.json()),
        desktop_models: true,
        cloud_optional: true,
        edit_mode: state.enabled ? "on_device" : "local_edit",
        ai_available: state.enabled,
      },
    });
  });
  await page.route("**/api/local-models", async (route) => {
    if (route.request().method() === "POST") {
      const { action } = route.request().postDataJSON();
      actions.push(action);
      if (action === "install") {
        state.running = true;
        state.percent = 35;
        state.error = "";
      } else if (action === "cancel") {
        state.running = false;
      } else state.enabled = action === "enable";
    }
    await route.fulfill({ json: state });
  });
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto("/");
  await page
    .getByRole("button", { name: "New project", exact: true })
    .last()
    .click();
  await page.getByLabel("Project title").fill("Optional setup");
  await button("Create project").click();
  await expect(
    page.getByRole("heading", { name: "Optional setup" }),
  ).toBeVisible();
  await button("AI models").click();
  await button("On this PC").click();
  const download = button("Download models · 3.27 GB");
  await expect(download).toBeVisible();
  expect(actions).toEqual([]);
  await download.click();
  await expect(
    page.getByRole("progressbar", { name: "Model setup" }),
  ).toHaveAttribute("value", "35");
  await button("Close AI models").click();
  await button("AI models").click();
  await button("Cancel download").click();
  await download.click();
  await expect(button("Cancel download")).toBeVisible();
  state.running = false;
  state.error = "Download interrupted.";
  await button("Retry download").click();
  await expect(button("Cancel download")).toBeVisible();
  state.running = false;
  state.installed = true;
  await button("Use for auto montage").click();
  await expect(button("Turn off on-device AI")).toBeEnabled();
  await button("Turn off on-device AI").click();
  await expect(button("Use for auto montage")).toBeEnabled();
  await button("Close AI models").click();
  await expect(
    page.getByRole("heading", { name: "Optional setup" }),
  ).toBeVisible();
  expect(actions).toEqual([
    "install",
    "cancel",
    "install",
    "install",
    "enable",
    "disable",
  ]);
});

for (const kind of ["chatgpt", "openrouter"]) {
  test(
    "browser sign-in and return · " + kind,
    async ({ page, context, baseURL }) => {
      let connected = false;
      let started = 0;
      const gpt = kind === "chatgpt";
      await context.route("**/*", async (route) => {
        const req = route.request(),
          url = new URL(req.url());
        if (url.origin !== baseURL) {
          const expected = gpt
            ? "https://auth.openai.com"
            : "https://openrouter.ai";
          if (url.origin !== expected) return route.abort();
          const dest = url.searchParams.get(
            gpt ? "redirect_uri" : "callback_url",
          )!;
          expect(dest).toBe(baseURL + (gpt ? "/auth/callback" : "/"));
          expect(url.searchParams.get("code_challenge_method")).toBe("S256");
          const state = url.searchParams.get("state");
          started++;
          return route.fulfill({
            status: 302,
            headers: {
              location:
                dest + "?code=test-code&client_id=client-test&state=" + state,
            },
          });
        }
        if (url.pathname === "/api/cloud/complete") {
          const data = req.postDataJSON();
          expect(data.code).toBe("test-code");
          expect(data.client_id).toBe("client-test");
          expect(data.state).toBeTruthy();
          connected = true;
          return route.fulfill({ json: { connected: true } });
        }
        if (url.pathname === "/api/cloud/account" && req.method() === "GET") {
          return route.fulfill({
            json: {
              connected: !gpt && connected,
              chatgpt: gpt && connected,
              keys: [],
              profiles: [],
              can_sign_in: true,
              enabled: false,
              client: gpt && connected ? "client-test" : "",
            },
          });
        }
        if (url.pathname === "/api/cloud/models") {
          expect(gpt && connected).toBeTruthy();
          return route.fulfill({
            json: [{ id: "fixture", name: "Test model" }],
          });
        }
        return route.continue();
      });
      await page.goto("/");
      const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
      await button("AI models").click();
      await button(gpt ? "GPT" : "Gemini").click();
      const popup = page.waitForEvent("popup");
      await button(
        gpt ? "Continue with ChatGPT" : "Sign in with OpenRouter",
      ).click();
      const tab = await popup;
      await expect(tab.getByRole("status")).toContainText("Connected.");
      expect(tab.url()).toBe(baseURL + "/");
      expect(started).toBe(1);
      await expect(button("Disconnect")).toBeVisible({ timeout: 8000 });
      if (gpt) {
        await expect(page.getByLabel("ChatGPT model")).toHaveValue("fixture");
        await button("Got it").click();
      } else
        await expect(page.getByLabel("Model ID")).toHaveValue(/google\/gemini/);
      await button("Use for cloud drafts").click();
      await expect(button("AI models")).toHaveText(
        gpt ? "ChatGPT" : "Gemini via OpenRouter",
      );
    },
  );
}
