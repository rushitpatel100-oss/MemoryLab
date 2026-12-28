// Record the real native Streamlit UI. All facts are fictional; no model or
// personal database is accessed. Assertions gate publication of the video.
const { test, expect } = require("@playwright/test");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { performance } = require("node:perf_hooks");

const SOURCE = "Orchid Center holds its workshop in Maple Room.";
const COMPATIBLE = "Orchid Center provides a digital projector.";
const UPDATE = "Orchid Center moved its workshop to Cedar Room.";
const TOPIC = "orchid-demo";
const SIZE = { width: 1440, height: 1080 };
const OUTPUT = path.resolve(__dirname, "../assets/demo.webm");
// Facts must appear in a rendered plain-text card, not merely in the input.
const visibleText = (page, text) => page.getByTestId("stText")
  .getByText(text, { exact: true }).filter({ visible: true });

async function idle(page) {
  // Streamlit rebuilds widgets during a rerun, including after st.rerun().
  // The pinned runtime exposes this script state on the real app element.
  await expect(page.getByTestId("stApp")).toHaveAttribute("data-test-script-state", "notRunning");
  await expect(page.getByTestId("stException")).toHaveCount(0);
  await expect(page.getByRole("dialog", { name: "Page not found" })).toHaveCount(0);
}

async function rerun(page, action) {
  await idle(page);
  // Observe the real script-state transition before dispatching an action.
  // A simple idle assertion immediately after a click can race the WebSocket.
  await page.evaluate(() => {
    window.__demoRerunObserver?.disconnect();
    window.__demoRerunComplete = false;
    window.__demoRerunObserver = new MutationObserver((records) => {
      if (records.some((r) => r.oldValue === "running"
          && r.target.getAttribute("data-test-script-state") === "notRunning")) {
        window.__demoRerunComplete = true;
      }
    });
    window.__demoRerunObserver.observe(document.body, {
      subtree: true, attributes: true, attributeOldValue: true,
      attributeFilter: ["data-test-script-state"],
    });
  });
  try {
    await action();
    await page.waitForFunction(() => window.__demoRerunComplete, { }, { timeout: 15000 });
    await idle(page);
  } finally {
    await page.evaluate(() => window.__demoRerunObserver?.disconnect());
  }
}

async function setInput(page, locator, value) {
  if (await locator.inputValue() !== value) {
    await rerun(page, async () => {
      await locator.fill(value);
      await locator.blur();
    });
  }
  await expect(locator).toHaveValue(value);
}

async function openTab(page, name) {
  await idle(page);
  const tab = page.getByRole("tab", { name, exact: true });
  if (await tab.getAttribute("aria-selected") !== "true") {
    await rerun(page, () => tab.click());
  }
  await expect(tab).toHaveAttribute("aria-selected", "true");
}

async function navigate(page, name, route) {
  await page.getByRole("link", { name: new RegExp(name + "$") }).click();
  await expect(page).toHaveURL(new RegExp(route + "$"));
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await idle(page);
}

async function top(page) {
  await page.evaluate(() => {
    document.querySelector('[data-testid="stMain"]')?.scrollTo(0, 0);
    window.scrollTo(0, 0);
  });
}

// A tutorial caption in the sidebar is video-only; it never changes app
// controls or data, and it is labelled as a walkthrough.
async function caption(page, text) {
  await page.evaluate((label) => {
    document.getElementById("memorylab-demo-caption")?.remove();
    const node = document.createElement("div");
    node.id = "memorylab-demo-caption";
    node.setAttribute("aria-hidden", "true");
    Object.assign(node.style, {
      position: "fixed", left: "16px", bottom: "18px", width: "250px",
      padding: "12px 14px", borderRadius: "8px", zIndex: "9999",
      background: "#302449", color: "#FFFFFF",
      font: "600 16px/1.45 system-ui, sans-serif", pointerEvents: "none",
      boxShadow: "0 3px 12px #0002", boxSizing: "border-box",
    });
    node.textContent = label;
    document.body.appendChild(node);
  }, text);
}

async function review(page, fact) {
  await openTab(page, "Add or update");
  const topic = page.getByRole("textbox", { name: "New memory topic", exact: true });
  const input = page.getByRole("textbox", { name: "New memory fact", exact: true });
  await setInput(page, topic, TOPIC);
  await setInput(page, input, fact);
  await rerun(page, () => page.getByRole("button", { name: "Review before saving", exact: true }).click());
  await expect(visibleText(page, fact)).toBeVisible();
  await expect(page.getByRole("button", { name: "Save memory", exact: true })).toBeVisible();
  await idle(page);
}

async function save(page, id, fact) {
  await rerun(page, () => page.getByRole("button", { name: "Save memory", exact: true }).click());
  await expect(page.getByText(new RegExp("Memory M" + id + " saved\\."))).toBeVisible();
  // The explicit rerun after a save removes the old review widgets. Wait for
  // them to disappear (even if hidden in another tab) and the new library.
  await expect(page.getByTestId("stButton").filter({ hasText: "Save memory" })).toHaveCount(0);
  await idle(page);
  await openTab(page, "Library");
  await expect(visibleText(page, fact)).toBeVisible();
  await idle(page);
}

function verifyVideo(filename) {
  const result = JSON.parse(execFileSync("ffprobe", [
    "-v", "error", "-select_streams", "v:0", "-show_entries",
    "stream=codec_name,width,height:format=duration,size", "-of", "json", filename,
  ], { encoding: "utf8" }));
  const stream = result.streams?.[0];
  const duration = Number(result.format?.duration);
  const bytes = Number(result.format?.size);
  expect(stream?.codec_name).toMatch(/^vp[89]$/);
  expect(stream?.width).toBe(SIZE.width);
  expect(stream?.height).toBe(SIZE.height);
  expect(duration).toBeGreaterThanOrEqual(30);
  expect(duration).toBeLessThanOrEqual(45);
  expect(bytes).toBeGreaterThan(20_000);
  expect(bytes).toBeLessThan(10_000_000);
  console.log(`Verified video: ${duration.toFixed(2)} seconds, ${stream.width}×${stream.height}, ${bytes} bytes`);
}

test("record the MemoryLab portfolio walkthrough", async ({ browser, baseURL }, testInfo) => {
  // Seed two facts through the same manual-review UI before filming, not SQL.
  // Both contexts share only this launcher's disposable database.
  const prep = await browser.newContext({ viewport: SIZE, colorScheme: "light" });
  try {
    const page = await prep.newPage();
    // Start at Home on a fresh server; Streamlit initializes its page registry
    // during the first script run. Then use the same navigation as a visitor.
    await page.goto(baseURL);
    await expect(page.getByRole("heading", { name: "Remember what matters", exact: true })).toBeVisible();
    await idle(page);
    await navigate(page, "Memories", "/memories");
    await expect(page.getByText(/ISOLATED DEMO MODE/)).toBeVisible();
    await expect(page.getByText("No active memories yet", { exact: true })).toBeVisible();
    await review(page, SOURCE);
    await save(page, 1, SOURCE);
    await review(page, COMPATIBLE);
    await save(page, 2, COMPATIBLE);
  } finally {
    await prep.close();
  }

  const context = await browser.newContext({
    viewport: SIZE,
    colorScheme: "light",
    recordVideo: { dir: testInfo.outputPath("recordings"), size: SIZE },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const video = page.video();
  const started = performance.now();
  // Intentional holds are for a human-readable video, not app synchronization.
  // All interactions still use Playwright's condition-based assertions.
  async function holdUntil(ms, minimum = 800) {
    await new Promise((resolve) => setTimeout(resolve, Math.max(minimum, ms - (performance.now() - started))));
  }
  try {
    await page.goto(baseURL);
    await expect(page.getByRole("heading", { name: "Remember what matters", exact: true })).toBeVisible();
    await idle(page);
    await holdUntil(3000, 1600);
    await navigate(page, "Memories", "/memories");
    await expect(page.getByText(/ISOLATED DEMO MODE/)).toBeVisible();
    await expect(visibleText(page, SOURCE)).toBeVisible();
    await expect(visibleText(page, COMPATIBLE)).toBeVisible();
    await caption(page, "Walkthrough · Two active facts under one topic");
    await holdUntil(5500);

    await caption(page, "Review an update without deleting unrelated facts");
    await review(page, UPDATE);
    const oldReview = page.getByTestId("stRadio").filter({ hasText: "What should happen to M1?" });
    await rerun(page, () => oldReview.getByText("Replace old memory", { exact: true }).click());
    await expect(page.getByRole("button", { name: "Save memory", exact: true })).toBeDisabled();
    await idle(page);
    for (const label of [
      "Both statements refer to the same person or object.",
      "Both describe the same specific attribute.",
      "The new fact makes this exact older fact outdated.",
    ]) {
      await rerun(page, () => page.getByText(label, { exact: true }).click());
      await expect(page.getByRole("checkbox", { name: label, exact: true })).toBeChecked();
      await idle(page);
    }
    await expect(page.getByRole("button", { name: "Save memory", exact: true })).toBeEnabled();
    await holdUntil(15000, 1000);
    await save(page, 3, UPDATE);
    await openTab(page, "History");
    await expect(visibleText(page, UPDATE)).toBeVisible();
    await expect(visibleText(page, COMPATIBLE)).toBeVisible();
    await expect(visibleText(page, SOURCE)).toBeVisible();
    await expect(page.getByText(/^Superseded ·/).filter({ visible: true })).toBeVisible();
    await top(page);
    await caption(page, "History · 2 active, 1 superseded; original fact retained");
    await holdUntil(22000, 2200);

    await navigate(page, "Ask", "/ask");
    await caption(page, "Keyword retrieval · current evidence, no model required");
    await setInput(page, page.getByRole("textbox", { name: "Ask a question", exact: true }),
                   "Where does Orchid Center hold its workshop now?");
    await rerun(page, () => page.getByRole("button", { name: "Find related memories", exact: true }).click());
    await expect(visibleText(page, UPDATE)).toBeVisible();
    await expect(visibleText(page, SOURCE)).toHaveCount(0);
    await top(page);
    await holdUntil(29500, 2200);

    await navigate(page, "Evaluation Studio", "/Evaluation_Studio");
    await caption(page, "Evaluation Studio · run labelled regression cases");
    await rerun(page, () => page.getByRole("button", { name: "Run evaluation", exact: true }).click());
    await expect(page.getByText(/Evaluation finished\. Open Results/)).toBeVisible();
    await openTab(page, "Results & review");
    await expect(page.getByText("Most recent completed run", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "JSON report", exact: true })).toBeVisible();
    const metric = page.getByTestId("stMetric").filter({ hasText: "Execution errors" });
    await expect(metric.getByTestId("stMetricValue")).toHaveText("0");
    await top(page);
    await caption(page, "12 fictional cases · inspect recall, errors and exports");
    await holdUntil(38500, 3500);
    await expect(page.getByTestId("stException")).toHaveCount(0);
    expect(errors).toEqual([]);
  } finally {
    await context.close(); // Flush the WebM before saving it.
  }

  // Never replace a previously good demo with a failed/incomplete recording.
  const candidate = testInfo.outputPath("demo.webm");
  await video.saveAs(candidate);
  verifyVideo(candidate);
  fs.mkdirSync(path.dirname(OUTPUT), { recursive: true });
  fs.renameSync(candidate, OUTPUT);
  console.log("Recorded assets/demo.webm");
});
