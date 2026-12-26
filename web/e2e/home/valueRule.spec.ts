import { expect } from "@playwright/test";

import { test } from "../quiet";
import { openSignedIn } from "../app/helpers";

// Fork (Settings → Prices): the sums count copies without a price at the fallback price, and leave out what the
// pricing mode does not count. The prices the browser receives are changed here; the server's part has its own tests.
async function prices(page: import("@playwright/test").Page, change: (body: Record<string, unknown>) => void) {
  await page.route("**/api/v1/app/prices/*", async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as Record<string, unknown>;
    change(body);
    await route.fulfill({ response, json: body, headers: { ...response.headers(), "cache-control": "no-store" } });
  });
}

test("copies without a price count at the fallback price, and the home page says so", async ({ page }) => {
  await prices(page, (body) => {
    body.cents = (body.cents as unknown[]).map(() => null);
    body.fallback = 100;
  });
  await openSignedIn(page, "/");
  await expect(page.locator(".home-facts")).toContainText("(fallback price)");
  await expect(page.locator(".home-value")).toContainText("€");
});

test("what the pricing mode does not count stays out of the sum and is named beside it", async ({ page }) => {
  await prices(page, (body) => {
    body.certainty = (body.cents as unknown[]).map(() => 3); // estimated
    body.counted = ["verified", "manual"];
  });
  await openSignedIn(page, "/");
  await expect(page.locator(".home-facts")).toContainText("not counted (pricing mode)");
  await expect(page.locator(".home-value")).toHaveText("No prices"); // unknown is never 0
});
