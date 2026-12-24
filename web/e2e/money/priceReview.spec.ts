import { expect } from "@playwright/test";

import { test } from "../quiet";
import { expectAccessible, expectNoSidewaysScroll, openSignedIn } from "../app/helpers";

// Fork (docs/Prices.md): the review of owned printings whose product is not verified. The API has its own tests.
const ROW = { card_id: 1014, name: "Fictional Dragon", set_code: "TST-EN001", rarity: "Super Rare", variant_id: "v1", image_id: null, copies: 4,
  method: "unconfirmed", value: 2, high: 50, collections: ["Main.json"] };
const ROWS = [
  { ...ROW, item: "card:1014/v1", certainty: "estimated", candidates: [{ product: 2005, value: 2 }, { product: 3005, value: 50 }], conflicts: [] },
  { ...ROW, item: "card:1015/v2", card_id: 1015, name: "Fictional Elf", set_code: "TST-EN002", variant_id: "v2", certainty: "inferred", method: "elimination", value: 1, high: 1, copies: 1, candidates: [{ product: 2006, value: 1 }], conflicts: [4242] },
];

test("the price review lists what is not verified, confirms a product, and several at once", async ({ page }) => {
  const sent: { url: string; body: unknown }[] = [];
  await page.route("**/api/v1/prices/review?*", (route) => route.fulfill({ json: { collections: ["Main.json"], rows: ROWS, total: 2, at_stake: 201 } }));
  await page.route("**/api/v1/prices/review/*", (route) => {
    sent.push({ url: route.request().url(), body: route.request().postDataJSON() });
    return route.fulfill({ json: { done: 1, skipped: route.request().url().endsWith("confirm-many") ? 1 : 0 } });
  });
  await openSignedIn(page, "/money/prices");
  const rows = page.getByRole("list", { name: "Printings to review" }).getByRole("listitem");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("Estimate");
  await expect(rows.first()).toContainText("up to €50.00");
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
  await rows.first().getByRole("button", { name: "Product 3005: €50.00" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]!.url).toMatch(/\/review\/confirm$/);
  expect(sent[0]!.body).toMatchObject({ card_id: 1014, set_code: "TST-EN001", product: 3005 });
  await expect(rows.nth(1).getByRole("button", { name: "CardTrader says 4242" })).toBeVisible();
  for (const row of await rows.all()) await row.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Confirm the chosen (2)" }).click();
  await expect.poll(() => sent.length).toBe(2);
  expect(sent[1]!.url).toMatch(/confirm-many$/);
  await expect(page.locator(".toast-text").filter({ hasText: "Confirmed 1; 1 with several possible products need a choice" })).toBeVisible();
  await page.getByRole("searchbox", { name: "Find a card or set code" }).fill("Elf");
  await expect(rows).toHaveCount(1);
});

test("the price review is in the menu under Money", async ({ page }) => {
  await openSignedIn(page, "/money");
  await page.getByRole("link", { name: "Price review" }).first().click();
  await expect(page.getByRole("heading", { name: "Price review" })).toBeVisible();
});
