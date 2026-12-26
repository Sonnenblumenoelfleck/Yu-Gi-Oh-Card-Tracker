import { expect, type Page } from "@playwright/test";

import { test } from "../quiet";
import { change, expectAccessible, expectNoSidewaysScroll, openSignedIn } from "../app/helpers";
import { CARD, printingsOf } from "./helpers";

declare const process: { pid: number }; // no Node types are installed

// Multi-user (fork): an account's own price of a printing, and its own pricing mode, change its sums only. A user of its
// own, so that the prices of the administrator's pages, which the other tests use, stay as they are.
const PASSWORD = "e2e-password-123";

async function asUser(page: Page, baseURL: string): Promise<{ user: Page; username: string }> {
  const username = `e2e-prices-${process.pid}-${test.info().project.name}`.toLowerCase().replace(/[^a-z0-9-]/g, "-");
  await openSignedIn(page, "/");
  await change(page, "POST", "/users", { username, password: PASSWORD });
  const context = await page.context().browser()!.newContext({ baseURL, ...(test.info().project.use.viewport ? { viewport: test.info().project.use.viewport } : {}) });
  const user = await context.newPage();
  const answer = await user.request.post("/api/v1/session", { data: { username, password: PASSWORD }, headers: { "X-OpenYuGi-Client": "web", Origin: baseURL } });
  expect(answer.status()).toBe(200);
  return { user, username };
}

async function pricesOf(who: Page): Promise<{ cents: (number | null)[]; mode: string }> {
  const version = ((await (await who.request.get("/api/v1/app/manifest")).json()) as { prices: { version: string } }).prices.version;
  return (await (await who.request.get(`/api/v1/app/prices/${version}`)).json()) as { cents: (number | null)[]; mode: string };
}

async function deactivate(admin: Page, username: string) {
  const accounts = (await (await admin.request.get("/api/v1/users", { headers: { "X-OpenYuGi-Client": "web" } })).json()) as { id: string; username: string }[];
  const account = accounts.find((one) => one.username === username);
  if (account) await change(admin, "PATCH", `/users/${account.id}`, { active: false });
}

test("a user's own price of a printing and own pricing mode are the user's only", async ({ page, baseURL }) => {
  const { user, username } = await asUser(page, baseURL!);
  try {
    const [first] = await printingsOf(user, CARD);
    const { card_sets: sets } = (await (await user.request.get(`/api/v1/db/cards/${CARD}`)).json()) as { card_sets: { variant_id: string }[] };
    const item = `card:${CARD}/${sets[0]!.variant_id}`;
    await user.route("**/api/v1/prices/links*", (route) => route.fulfill({ json: { item, method: "exact", confirmed: true, tcgplayer_product: null, recorded: null, candidates: [], cardmarket_url: null, cardmarket_search: "https://www.cardmarket.com/en/YuGiOh/Products/Search?searchString=x" } }));
    await user.route("**/api/v1/prices/certainty*", (route) => route.fulfill({ json: {
      item, certainty: "verified", counted: true, method: "exact", blocked: false, other_language: false, stated_by: "", conflicts: [],
      cardmarket: {}, cardmarket_date: null, tcgplayer_product: null, tcgplayer: {}, tcgplayer_date: null, rate: null, rate_date: null,
    } }));
    await user.goto(`/cards/${CARD}?${new URLSearchParams({ code: first!.set_code, rarity: first!.rarity })}`);
    const sure = user.getByRole("region", { name: "How sure the price is" });
    await sure.getByLabel("Your own price (EUR)").fill("12.50");
    await sure.getByRole("button", { name: "Save your price" }).click();
    await expect(sure.getByRole("button", { name: "Remove your price" })).toBeVisible();
    await expectNoSidewaysScroll(user);
    await expectAccessible(user);
    // The prices of the user's pages carry it; the administrator's do not.
    expect((await pricesOf(user)).cents).toContain(1250);
    expect((await pricesOf(page)).cents).not.toContain(1250);
    // Settings → Prices: the user's own mode; the administrator's stays.
    await user.goto("/settings?tab=prices");
    await user.getByLabel("Pricing mode", { exact: true }).selectOption("strict");
    await expect(user.getByRole("button", { name: "Follow the server's settings again" })).toBeVisible();
    await expect(user.getByRole("list", { name: "Your own prices" })).toContainText("€12.50");
    await expect(user.getByText("For accounts without a choice of their own")).toHaveCount(0); // the server's are for administrators
    await expectAccessible(user);
    expect((await pricesOf(user)).mode).toBe("strict");
    expect((await pricesOf(page)).mode).not.toBe("strict");
    await user.context().close();
  } finally {
    await deactivate(page, username);
  }
});
