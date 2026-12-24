import { expect } from "@playwright/test";

import { test } from "../quiet";
import { expectAccessible, expectNoSidewaysScroll, openSignedIn } from "../app/helpers";
import { CARD, printingsOf } from "./helpers";

// Fork (docs/Prices.md): how sure a printing's price is, under upstream's "Prices today". The API has its own tests.
test("a printing says how sure its price is, how the product was found, and every figure", async ({ page }) => {
  await openSignedIn(page, "/");
  const [first] = await printingsOf(page, CARD);
  await page.route("**/api/v1/prices/links*", (route) => route.fulfill({ json: { item: "card:1014/v", method: "price order", confirmed: false, tcgplayer_product: 77, recorded: null, candidates: [], cardmarket_url: null, cardmarket_search: "https://www.cardmarket.com/en/YuGiOh/Products/Search?searchString=x" } }));
  await page.route("**/api/v1/prices/certainty*", (route) => route.fulfill({ json: {
    item: "card:1014/v", certainty: "inferred", counted: false, method: "price order", blocked: false, other_language: false, stated_by: "",
    conflicts: [4242], cardmarket: { "1001": { trend: 3.5, low: 2.1, avg: 3.0, avg1: null, avg7: 3.2, avg30: 3.3 } }, cardmarket_date: "2026-12-20",
    tcgplayer_product: 77, tcgplayer: { "1st Edition": { market: 4.5, low: 3.9 } }, tcgplayer_date: "2026-12-20", rate: 1.05, rate_date: "2026-12-20",
  } }));
  await page.goto(`/cards/${CARD}?${new URLSearchParams({ code: first!.set_code, rarity: first!.rarity })}`);
  const sure = page.getByRole("region", { name: "How sure the price is" });
  await expect(sure).toContainText("Inferred");
  await expect(sure).toContainText("order of the prices");
  await expect(sure).toContainText("The sums leave it out in the pricing mode");
  await expect(sure).toContainText("CardTrader names product 4242");
  await sure.getByText("Every figure of the sources").click();
  await expect(sure.getByLabel("Cardmarket product 1001")).toContainText("€3.50");
  await expect(sure).toContainText("TCGplayer, 1st Edition");
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
});
