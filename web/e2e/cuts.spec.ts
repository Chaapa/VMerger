import { test, expect, type Page } from "@playwright/test";
import { readFileSync, mkdirSync, writeFileSync, statSync } from "node:fs";
import { resolve } from "node:path";
import { execFileSync } from "node:child_process";

const root = resolve("..");
const folder = resolve(
  process.env.TEST_MEDIA_DIR || resolve(root, ".local", "browser-edits"),
);
const env = Object.fromEntries(
  readFileSync(process.env.TEST_ENV || resolve(root, ".env"), "utf8")
    .split(/\r?\n/)
    .map((line) => [line.split("=")[0], line.slice(line.indexOf("=") + 1)]),
);
const token = process.env.APP_TOKEN || env.APP_TOKEN;
const ffmpeg = process.env.FFMPEG_BIN || env.FFMPEG_BIN;
test.setTimeout(150000);
test.beforeEach(async ({ page, baseURL }) => {
  mkdirSync(folder, { recursive: true });
  const result = await page.request.post("/api/session", {
    data: { token },
    headers: { Origin: baseURL!, "X-VMerger-Request": "1" },
  });
  expect(result.ok()).toBeTruthy();
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Your stories" }),
  ).toBeVisible();
});
async function preview(page: Page, revision: number) {
  const button = page.getByRole("button", {
    name: "V" + revision,
    exact: true,
  });
  await expect(button).toBeVisible({ timeout: 90000 });
  await button.click();
  const video = page.getByLabel("Preview", { exact: true });
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState))
    .toBeGreaterThan(0);
  await video.evaluate(async (v: HTMLVideoElement) => {
    v.muted = true;
    v.currentTime = v.duration - 1.6;
    await v.play();
  });
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.ended))
    .toBe(true);
  const event = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download V" + revision }).click();
  const download = await event;
  const path = resolve(
    folder,
    (test.info().title.startsWith("scripted") ? "" : "uploads-") +
      download.suggestedFilename(),
  );
  await download.saveAs(path);
  expect(statSync(path).size).toBeGreaterThan(1000);
}
test.use({
  viewport: { width: 1440, height: 1080 },
  video: process.env.RECORD_SAMPLE
    ? { mode: "on", size: { width: 1440, height: 1080 } }
    : "off",
});
test("music discovery keeps rights and import separate", async ({ page }) => {
  await page
    .getByRole("button", { name: "New project", exact: true })
    .last()
    .click();
  await page.getByLabel("Project title").fill("Soundtrack test");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.getByRole("button", { name: /^Sources/ }).click();
  await page.getByRole("button", { name: "Add music", exact: true }).click();
  await page.getByLabel("Music style").fill("корейский рэп");
  await page.getByRole("button", { name: "Local picks" }).click();
  await expect(page.getByRole("link", { name: /Sunshine/ })).toHaveAttribute(
    "href",
    "https://www.jamendo.com/track/1406178",
  );
  const choose = page.getByRole("button", { name: "Choose audio" });
  await expect(choose).toBeDisabled();
  await page
    .getByRole("button", { name: /I checked the rights/ })
    .first()
    .click();
  await expect(page.getByLabel("Source and usage rights")).toHaveValue(
    /CC BY 3.0/,
  );
  await expect(choose).toBeEnabled();
  await page.getByRole("button", { name: "Add music", exact: true }).click();
  await page.getByRole("button", { name: "Add music", exact: true }).click();
  await expect(choose).toBeDisabled();
});

test("Whisper + Qwen selects on-device montage for new uploads", async ({
  page,
}) => {
  test.setTimeout(360000);
  test.skip(
    !process.env.TEST_ON_DEVICE,
    "Requires the optional local model installation",
  );
  const config = await (await page.request.get("/api/config")).json();
  if (config.desktop_models && config.edit_mode === "local_edit") {
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    await button("AI models").click();
    await button("On this PC").click();
    await button("Use for auto montage").click();
    await expect(button("Turn off on-device AI")).toBeEnabled();
    await button("Close AI models").click();
    await expect(
      page.getByText("Whisper + Qwen", { exact: true }).first(),
    ).toBeVisible();
  }
  await page
    .getByRole("button", { name: "New project", exact: true })
    .last()
    .click();
  await page.getByLabel("Project title").fill("On-device fixture");
  await page.getByRole("button", { name: "Create project" }).click();
  const file = resolve(folder, "offline.mp4");
  execFileSync(ffmpeg, [
    "-v",
    "error",
    "-nostdin",
    "-y",
    "-f",
    "lavfi",
    "-i",
    "testsrc2=s=320x240:d=5:r=30",
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    file,
  ]);
  await page.locator('input[accept^="video/*"]').setInputFiles(file);
  const panel = page.locator(".auto-cut");
  const toggle = panel.getByLabel(/Whisper \+ Qwen/);
  await expect(toggle).toBeChecked();
  await expect(toggle).toBeVisible();
  await expect(panel.getByLabel("Director and critic")).toBeChecked();
  await expect(panel.getByLabel("Reuse analysis in memory")).not.toBeChecked();
  await panel.getByLabel("Reuse analysis in memory").check();
  const rhythm = panel.getByLabel("Editing rhythm");
  await expect(rhythm).toHaveValue("auto");
  await rhythm.selectOption("observe");
  await expect(rhythm).toHaveValue("observe");
  await rhythm.selectOption("auto");
  const model = panel.getByLabel("Local model");
  const has4b = await model.locator('option[value="4b"]').isEnabled();
  await expect(model).toHaveValue(has4b ? "4b" : "2b");
  if (process.env.TEST_XL_MODEL) {
    await model.selectOption("8b");
    await expect(model).toHaveValue("8b");
  }
  await expect(panel.getByLabel(/Check every dialogue/)).toBeChecked();
  await expect(panel.getByLabel(/Make a separate outtakes reel/)).toBeChecked();
  await expect(panel.getByLabel("Story structure")).toHaveValue("story");
  await panel.getByLabel("Story structure").selectOption("linear");
  await panel.getByLabel("On-screen titles").selectOption("quiet");
  await panel.getByLabel("Story structure").selectOption("classic");
  await expect(panel.getByLabel("On-screen titles")).toHaveCount(0);
  await panel.getByLabel("Story structure").selectOption("story");
  await panel.getByLabel("On-screen titles").selectOption("atlas");
  await panel.getByLabel(/Make a separate outtakes reel/).uncheck();
  await panel.getByLabel(/Make a separate outtakes reel/).check();
  for (const [style, duration] of [
    ["Vlog", "600"],
    ["Party", "180"],
    ["Memories", "480"],
    ["Director’s cut", "900"],
    ["Friends on tour", "900"],
  ]) {
    await panel.getByRole("button", { name: new RegExp(style) }).click();
    await expect(panel.getByLabel("Target seconds")).toHaveValue(duration);
  }
  if (process.env.TEST_LARGE_MODEL) {
    await model.selectOption("4b");
  } else {
    await model.selectOption("2b");
  }
  await panel.getByLabel("Reduce dialogue noise").check();
  await panel.getByLabel("Stabilise video").check();
  await toggle.uncheck();
  await expect(panel.getByLabel("Local model")).toHaveCount(0);
  await expect(
    panel.getByRole("textbox", { name: "Director’s notes" }),
  ).toHaveCount(0);
  await toggle.check();
  await panel
    .getByRole("textbox", { name: "Director’s notes" })
    .fill("Покажи движение");
  await panel.getByLabel("Export").selectOption("small");
  await expect(panel.getByLabel("Soundtrack")).toHaveValue("auto");
  if (process.env.TEST_MUSIC_COLLECTION) {
    const collection = panel.getByLabel(/Local collection/);
    await expect(collection).toBeChecked();
    await collection.uncheck();
    await collection.check();
    await panel.getByLabel("Music style").selectOption("city-pop");
  }
  await panel.getByLabel("Music style").selectOption("korean");
  await panel.getByLabel("Soundtrack").selectOption("none");
  await expect(panel.getByLabel("Music style")).toHaveCount(0);
  await panel.getByLabel("Soundtrack").selectOption("auto");
  if (process.env.TEST_MUSIC_SHELF) {
    await panel.getByText(/Saved mix ·/).click();
    await panel.getByRole("button", { name: /I checked the rights/ }).click();
    await expect(
      panel.getByRole("button", { name: "Find more music" }),
    ).toBeVisible({ timeout: 30000 });
    await expect(panel.getByLabel("Soundtrack")).toHaveValue("auto");
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() =>
      page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    )
    .toBe(true);
  await page.setViewportSize({ width: 1440, height: 1080 });
  const submission = page.waitForRequest(
    (r) => r.url().endsWith("/messages") && r.method() === "POST",
  );
  await panel.getByRole("button", { name: "Make montage" }).click();
  expect((await submission).postDataJSON()).toMatchObject({
    text: "Покажи движение",
    on_device: true,
    local_montage: false,
    montage: {
      tracks: null,
      music_style: "korean",
      model: process.env.TEST_LARGE_MODEL ? "4b" : "2b",
      review: true,
      reuse_analysis: true,
      full_review: true,
      story_mode: "story",
      cut_style: "auto",
      ...(process.env.TEST_MUSIC_COLLECTION ? { use_collection: true } : {}),
      title_style: "atlas",
      outtakes: true,
      clean_voice: true,
      stabilize: true,
    },
  });
  await expect(page.getByRole("link", { name: /Phone · 480p/ })).toBeVisible({
    timeout: 300000,
  });
  await expect(
    page.getByText(/Whisper \+ Qwen · Friends · 1 source · 1 cut/).first(),
  ).toBeVisible();
  await page.getByText(/Chapters and music/).click();
  const chapter = page.locator(".chapter-list button").first();
  await expect(chapter).toBeVisible();
  if (process.env.TEST_MUSIC_SHELF || process.env.TEST_MUSIC_COLLECTION)
    await expect(chapter).toContainText("♫");
  await chapter.click();
});

test("automatic montage · presets and phone copy", async ({ page }) => {
  await page.getByRole("button", { name: "Try sample" }).click();
  await page.locator("summary").filter({ hasText: "Auto montage" }).click();
  const panel = page.locator(".auto-cut");
  await expect(panel.getByLabel("Target seconds")).toHaveValue("900");
  await panel.getByRole("button", { name: /Cinematic/ }).click();
  await expect(panel.getByLabel("Target seconds")).toHaveValue("480");
  await panel.getByRole("button", { name: /Highlights/ }).click();
  await expect(panel.getByLabel("Target seconds")).toHaveValue("180");
  await panel.getByRole("button", { name: /Friends on tour/ }).click();
  await panel.getByLabel("Target seconds").fill("9");
  await panel.getByLabel("Export").selectOption("small");
  if (process.env.TEST_MUSIC_SHELF) {
    await panel.getByRole("button", { name: /Saved mix/ }).click();
    await panel.getByRole("button", { name: /I checked the rights/ }).click();
    await expect(panel.getByPlaceholder(/Artist, track/)).toHaveValue(
      /Sunshine/,
      { timeout: 35000 },
    );
  } else {
    await panel.getByLabel("Soundtrack").selectOption("none");
  }
  await page.screenshot({ path: resolve(folder, "auto.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() =>
      page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    )
    .toBe(true);
  await page.setViewportSize({ width: 1440, height: 1080 });
  await panel.getByRole("button", { name: "Make montage" }).click();
  await preview(page, 1);
  const event = page.waitForEvent("download");
  await page.getByRole("link", { name: /Phone · 480p/ }).click();
  const file = await event;
  const path = resolve(folder, file.suggestedFilename());
  await file.saveAs(path);
  expect(statSync(path).size).toBeGreaterThan(1000);
  await expect(
    page.getByText(/Friends · .*cuts · 9.0 s/).first(),
  ).toBeVisible();
  await page.getByRole("button", { name: "Create cut" }).click();
  await preview(page, 2);
  await expect(
    page.getByRole("link", { name: /Phone · 480p/ }),
  ).toHaveAttribute("download", /V2-Phone.mp4/);
});

test.describe("Sample", () => {
  test("scripted sample · V1 to V2", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const created = page.waitForResponse((r) =>
      r.url().endsWith("/api/sample"),
    );
    await page.getByRole("button", { name: "Try sample" }).click();
    const project = await (await created).json();
    writeFileSync(
      resolve(folder, "sample.json"),
      JSON.stringify({ id: project.id }),
    );
    await expect(
      page
        .locator(".page-heading")
        .getByText("Scripted sample · no AI", { exact: true }),
    ).toBeVisible();
    await expect(page.getByLabel("Clip 3 source")).toHaveValue(
      project.settings.sample[2],
    );
    await page.getByRole("button", { name: "Create cut" }).click();
    await preview(page, 1);
    await page.getByLabel("Lock first 5 seconds").check();
    await expect(page.getByLabel("Clip 2 source")).toBeDisabled();
    await expect(page.getByLabel("Shot to change")).toHaveValue("2");
    await page
      .getByLabel("Unused footage")
      .selectOption(project.settings.sample[3]);
    await page.getByRole("button", { name: "Swap shot" }).click();
    await expect(page.getByLabel("Clip 3 source")).toHaveValue(
      project.settings.sample[3],
    );
    await page.getByRole("button", { name: "Undo swap" }).click();
    await expect(page.getByLabel("Clip 3 source")).toHaveValue(
      project.settings.sample[2],
    );
    await page
      .getByLabel("Clip 3 source")
      .selectOption({ label: "D - yellow.mp4" });
    await page.getByRole("button", { name: "Preview clip 3" }).click();
    const join = page.getByLabel("Cut preview", { exact: true });
    await expect
      .poll(() => join.evaluate((el: HTMLVideoElement) => el.duration), {
        timeout: 30000,
      })
      .toBeCloseTo(6, 0);
    await page.getByRole("button", { name: "Close preview" }).click();
    await page.screenshot({
      path: resolve(folder, "timeline.png"),
      fullPage: true,
    });
    await page.getByRole("button", { name: "Create cut" }).click();
    await preview(page, 2);
    await expect(page.getByText(/Clip 3 · replaced/)).toBeVisible();
    await page.screenshot({
      path: resolve(folder, "export.png"),
      fullPage: true,
    });
    await page.getByRole("button", { name: "V1", exact: true }).click();
    await expect(page.getByRole("link", { name: "Download V1" })).toBeVisible();
    await expect(page.getByLabel("Clip 3 source")).toHaveValue(
      project.settings.sample[2],
    );
    await expect(page.getByLabel("Clip 3 source")).toBeDisabled();
    await expect(page.getByLabel("Shot to change")).toHaveCount(0);
    await page.getByRole("button", { name: "V2", exact: true }).click();
    await expect(page.getByLabel("Cut points")).toHaveCount(1);
    await expect(page.getByLabel("Shot to change")).toHaveCount(1);
    await expect(page.getByLabel("Clip 3 source")).toHaveValue(
      project.settings.sample[3],
    );
    await expect(page.getByRole("link", { name: "Download V2" })).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await expect
      .poll(() =>
        page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      )
      .toBe(true);
    expect(errors).toEqual([]);
  });
});
test("new project imports a fresh selection after clearing the file picker", async ({
  page,
}) => {
  await page
    .getByRole("button", { name: "New project", exact: true })
    .last()
    .click();
  test.skip(
    !(await page.getByLabel("Project videos").count()),
    "Local editing only",
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel("Project title").fill("First import");
  const file = resolve(folder, "new-project.mp4");
  execFileSync(ffmpeg, [
    "-v",
    "error",
    "-nostdin",
    "-y",
    "-f",
    "lavfi",
    "-i",
    "testsrc2=s=320x240:d=2:r=30",
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    file,
  ]);
  const choose = page.getByRole("button", {
    name: "Choose videos",
    exact: true,
  });
  for (const clear of [true, false]) {
    const selecting = page.waitForEvent("filechooser");
    await choose.click();
    await (await selecting).setFiles(file);
    await expect(
      page.getByRole("button", { name: "1 selected" }),
    ).toBeVisible();
    if (clear)
      await page.getByRole("button", { name: "Clear", exact: true }).click();
  }
  await expect
    .poll(() =>
      page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    )
    .toBe(true);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(
    page.getByLabel("Clip 1 source").locator("option:checked"),
  ).toHaveText("new-project.mp4", {
    timeout: 30000,
  });
  await expect(page.getByLabel("Clip 2 source")).toHaveCount(0);
});

test("three uploads, trim, reorder, effect, export and revise", async ({
  page,
}) => {
  await page
    .getByRole("button", { name: "New project", exact: true })
    .last()
    .click();
  await page.getByLabel("Project title").fill("Three orientations");
  await page.getByRole("button", { name: "Create project" }).click();
  const paths = ["320x240", "240x360", "320x320"].map((size, i) => {
    const file = resolve(folder, "clip" + i + ".mp4");
    const inputs = ["-f", "lavfi", "-i", "testsrc2=s=" + size + ":d=4:r=30"];
    if (i !== 1)
      inputs.push(
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=550:duration=4",
        "-c:a",
        "aac",
      );
    execFileSync(ffmpeg, [
      "-y",
      "-v",
      "error",
      ...inputs,
      "-c:v",
      "libx264",
      "-pix_fmt",
      "yuv420p",
      file,
    ]);
    return file;
  });
  const input = page.locator('input[accept^="video/*"]');
  await input.setInputFiles(paths);
  await expect(page.getByLabel("Clip 3 source")).toBeVisible({
    timeout: 30000,
  });
  await page.getByRole("button", { name: "Move clip 2 up" }).click();
  await expect(
    page.getByLabel("Clip 1 source").locator("option:checked"),
  ).toHaveText("clip1.mp4");
  await page.getByLabel("Clip 1 end").fill("2");
  await page.getByLabel("Clip 2 start").fill("1");
  await page.getByLabel("Clip 3 effect").selectOption("monochrome");
  await page.getByRole("button", { name: "Create cut" }).click();
  await preview(page, 1);
  await page.getByLabel("Lock first 5 seconds").check();
  await page.getByLabel("Clip 3 effect").selectOption("none");
  await page.getByRole("button", { name: "Create cut" }).click();
  await preview(page, 2);
});
