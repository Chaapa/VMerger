import { expect, test } from "@playwright/test";

for (const failure of ["access denied", "quota exceeded"]) {
  test(`desktop sign-in and theme switching with storage ${failure}`, async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript((reason) => {
      if (reason === "access denied") {
        for (const key of ["localStorage", "sessionStorage"]) {
          Object.defineProperty(window, key, {
            get() {
              throw new DOMException("Access denied", "SecurityError");
            },
          });
        }
      } else {
        localStorage.setItem("theme", "dark");
        Storage.prototype.setItem = () => {
          throw new DOMException("Storage full", "QuotaExceededError");
        };
      }
    }, failure);
    let exchanges = 0;
    await page.route("**/api/session/desktop", (route) => {
      exchanges++;
      return route.fulfill({ json: { ok: true } });
    });
    await page.route("**/api/config", (route) =>
      route.fulfill({
        json: { edit_mode: "local_edit", cloud_optional: true },
      }),
    );
    await page.route("**/api/projects", (route) => route.fulfill({ json: [] }));
    await page.goto("/#launch=test-ticket");
    const home = page.getByRole("heading", { name: "Your stories" });
    await expect(home).toBeVisible();
    expect(new URL(page.url()).hash).toBe("");
    const html = page.locator("html");
    const dark = failure === "quota exceeded";
    await expect(html).toHaveAttribute("data-theme", dark ? "dark" : "light");
    await page.getByRole("button", { name: "Toggle theme" }).click();
    await expect(html).toHaveAttribute("data-theme", dark ? "light" : "dark");
    await expect(home).toBeVisible();
    expect(exchanges).toBe(1);
    expect(errors).toEqual([]);
  });
}

test("a missing session cookie offers a way out of the app window", async ({
  page,
}) => {
  await page.route("**/api/session/desktop", (route) =>
    route.fulfill({ json: { ok: true } }),
  );
  await page.route("**/api/config", (route) =>
    route.fulfill({ status: 401, json: { detail: "Sign in" } }),
  );
  await page.goto("/#launch=test-ticket");
  await expect(page.getByRole("alert")).toContainText("Open in browser");
  await expect(page.getByLabel("Workspace key")).toHaveCount(0);
});

test("an expired launch link keeps the normal sign-in screen", async ({
  page,
}) => {
  await page.route("**/api/session/desktop", (route) =>
    route.fulfill({ status: 401, json: { detail: "This link expired." } }),
  );
  await page.goto("/#launch=expired-ticket");
  await expect(page.getByRole("alert")).toHaveText("This link expired.");
  await expect(page.getByText("Sign in manually")).toBeVisible();
});
