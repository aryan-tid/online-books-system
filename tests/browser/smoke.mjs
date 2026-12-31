import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const BASE_URL = process.env.OBS_BASE_URL || "http://127.0.0.1:8000";
const ENFORCE_TT = process.env.OBS_ENFORCE_TT === "1";
const VIEWPORTS = [
  [350, 780],
  [375, 812],
  [390, 844],
  [480, 800],
  [481, 800],
  [600, 900],
  [768, 1024],
  [899, 900],
  [900, 900],
  [1023, 900],
  [1024, 900],
  [1280, 800],
  [1920, 1080],
];

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function checkOverflowAndAxe(page, label) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  assert(!overflow, `Horizontal overflow detected on ${label}`);
  const results = await new AxeBuilder({ page }).analyze();
  assert(
    results.violations.length === 0,
    `Axe violations on ${label}: ${results.violations.map((v) => `${v.id}(${v.nodes.length})`).join(", ")}`,
  );
}

async function run() {
  const browser = await chromium.launch({ headless: true });
  const ttViolations = [];
  const consoleErrors = [];

  try {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
      reducedMotion: "no-preference",
    });
    const page = await context.newPage();
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    if (ENFORCE_TT) {
      await page.route("**/*", async (route) => {
        const res = await route.fetch();
        const headers = { ...res.headers() };
        if ((headers["content-type"] || "").includes("text/html")) {
          const base = headers["content-security-policy"] || "";
          headers["content-security-policy"] = `${base}; require-trusted-types-for 'script'; trusted-types obs-html`;
        }
        await route.fulfill({ response: res, headers });
      });
    }
    await page.addInitScript(() => {
      window.__obsTTViolations = [];
      document.addEventListener("securitypolicyviolation", (event) => {
        if ((event.effectiveDirective || "").includes("trusted-types")) {
          window.__obsTTViolations.push({
            directive: event.effectiveDirective,
            sample: event.sample,
          });
        }
      });
    });

    // Public discovery across light/dark and responsive matrix
    await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
    await checkOverflowAndAxe(page, "home-light-1280");
    await page.locator('[data-action="toggle-theme"]').first().click();
    await checkOverflowAndAxe(page, "home-dark-1280");

    for (const [width, height] of VIEWPORTS) {
      await page.setViewportSize({ width, height });
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
      assert(!overflow, `Overflow at ${width}x${height}`);
    }

    // Coarse-pointer target check at 350px
    const coarse = await browser.newContext({ viewport: { width: 350, height: 780 }, hasTouch: true });
    const mobile = await coarse.newPage();
    await mobile.goto(`${BASE_URL}/books/`, { waitUntil: "networkidle" });
    await checkOverflowAndAxe(mobile, "books-350-coarse");
    await mobile.locator('[data-action="toggle-mobile-nav"]').click();
    await mobile.keyboard.press("Escape");
    await coarse.close();

    // Sign in as synthetic demo reader if credentials are supplied via env
    const user = process.env.OBS_TEST_USER;
    const pass = process.env.OBS_TEST_PASSWORD;
    if (user && pass) {
      await page.setViewportSize({ width: 1280, height: 800 });
      await page.goto(`${BASE_URL}/accounts/login/`, { waitUntil: "networkidle" });
      await page.fill('input[name="username"]', user);
      await page.fill('input[name="password"]', pass);
      await page.click('button[type="submit"]');
      await page.waitForLoadState("networkidle");
      for (const route of ["/books/", "/library/", "/orders/", "/orders/cart/", "/accounts/profile/"]) {
        await page.goto(`${BASE_URL}${route}`, { waitUntil: "networkidle" });
        await checkOverflowAndAxe(page, route);
      }
      ttViolations.push(...(await page.evaluate(() => window.__obsTTViolations || [])));
    }

    assert(consoleErrors.length === 0, `Console errors: ${consoleErrors.join(" | ")}`);
    if (ENFORCE_TT) {
      assert(ttViolations.length === 0, `Trusted Types violations: ${JSON.stringify(ttViolations)}`);
    }
    console.log("Browser smoke suite passed.");
  } finally {
    await browser.close();
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
