import { expect, type Page } from "@playwright/test";

import { expectAccessible, expectNoSidewaysScroll } from "../app/helpers";
import { test } from "../quiet";
import { openDeck, savedDeck, shot } from "./decks";

// The test server has no card relationship index (it needs the real catalog), so the advisor's answers are given here,
// in the shape the server gives them. Adding a card and setting one aside go to the real server.
const NAMES = { 1030: "Frozen Wizard 30", 1002: "Amber Dragon 2", 1003: "Silent Dragon 3" };
const cards = Object.fromEntries(Object.entries(NAMES).map(([id, name]) => [id, { id: Number(id), name, type: "Spell Card", image_id: Number(id) }]));
const CONTEXT = { history: null, history_errors: [], owned_known: false, excluded: [] as number[], genesys: false };
const RECOMMENDATION = {
  card_id: 1030, score: 71.4, criteria: { direct: 0.8 }, category: "engine", placement: "main", quality: "direct", in_deck: 0,
  max_copies: 3, suggested_copies: 2, banlist: "", owned: 0, buy: 2, price: 0.35, price_metric: "price book", price_as_of: "2026-12-22", cost: 0.7,
  evidence: [{ criterion: "direct", strength: 0.8, confidence: "parsed", text: [{ card: 1002 }, " in your deck searches this card."], deck_cards: [1002], direction: "deck->card" }],
  warnings: [{ kind: "enabler", severity: 0.3, text: ["Needs a Ritual Spell; none in your deck can Ritual Summon it."], deck_cards: [], temporal: "" }],
};

async function answers(page: Page, excluded: number[] = []) {
  await page.route("**/api/v1/advisor/status", (route) => route.fulfill({ json: { enabled: true, present: true, building: false, stale: false, cards: 25, last_build: {}, last_error: null, revision: 1 } }));
  await page.route("**/api/v1/advisor/recommend", (route) => route.fulfill({ json: {
    ok: true, recommendations: excluded.includes(1030) ? [] : [RECOMMENDATION], candidates: 25, scored: 20, hidden: {}, weights: {}, profile: {},
    cost: { known_total: 0.7, known_cards: 1, unknown_cards: 0, note: "" }, context: { ...CONTEXT, excluded }, cards, elapsed_ms: 3, cached: false,
  } }));
  await page.route("**/api/v1/advisor/analysis", (route) => route.fulfill({ json: {
    ok: true, sizes: { main: 40, extra: 0, side: 1 }, notes: [], distribution: { monsters: 20 }, archetypes: [{ name: "Lantern", share: 10, cards: 4 }],
    roles: { starter: { label: "Starters", copies: 4, cards: [1002, 1003] } },
    probabilities: { starter_5: 52.4, two_starters_5: 11.2, interruption_5: 30.1, starters: 4, interruptions: 2, note: "" },
    problems: [{ kind: "no_targets", card: 1003, text: [{ card: 1003 }, " has no cards in your deck its search can pick."] }],
    strategies: null, contributions: { 1002: 12.5 }, swaps: [], context: CONTEXT, cards,
  } }));
}

test("the advisor names cards that fit, with its reasons, and adds one to the deck", async ({ page }) => {
  await answers(page);
  const folder = await openDeck(page, "Advised");
  await page.getByRole("tab", { name: "Advisor" }).click();
  const found = page.getByRole("list", { name: "Cards that fit" });
  await expect(found.getByText("Frozen Wizard 30")).toBeVisible();
  await expect(found.getByText(/engine · 2 to 3 copies · €0\.35/)).toBeVisible();
  await found.getByText("Frozen Wizard 30").click();
  await expect(page.getByRole("list", { name: "Why" })).toContainText("Amber Dragon 2 in your deck searches this card.");
  await expect(page.getByRole("link", { name: "Amber Dragon 2" })).toBeVisible();
  await expect(page.getByRole("list", { name: "But" })).toContainText("Needs a Ritual Spell");
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
  await shot(page, "advisor-cards");

  await found.getByRole("button", { name: "Add" }).click();
  await expect.poll(async () => (await savedDeck(page, folder, "Advised")).main.filter((id) => id === 1030).length).toBe(1);
});

test("a card set aside for the deck is kept on the server and shown again on request", async ({ page }) => {
  let excluded: number[] = [];
  await answers(page);
  await page.route("**/api/v1/advisor/set-aside", async (route) => {
    const answer = await route.fetch();
    excluded = ((await answer.json()) as { cards: number[] }).cards;
    await page.unroute("**/api/v1/advisor/recommend");
    await page.route("**/api/v1/advisor/recommend", (again) => again.fulfill({ json: {
      ok: true, recommendations: excluded.includes(1030) ? [] : [RECOMMENDATION], candidates: 25, scored: 20, hidden: {}, weights: {}, profile: {},
      context: { ...CONTEXT, excluded }, cards, elapsed_ms: 3, cached: false,
    } }));
    await route.fulfill({ response: answer });
  });
  const folder = await openDeck(page, "Set aside");
  await page.getByRole("tab", { name: "Advisor" }).click();
  await page.getByRole("list", { name: "Cards that fit" }).getByRole("button", { name: "Not for this deck" }).click();
  await expect(page.getByText("No card fits these choices")).toBeVisible();
  await expect(page.getByText("1 card is set aside for this deck.")).toBeVisible();
  const kept = await page.request.get(`/api/v1/advisor/set-aside?deck=${encodeURIComponent(`${folder}/Set aside`)}`);
  expect(((await kept.json()) as { cards: number[] }).cards).toEqual([1030]);
  await page.getByRole("button", { name: "Show them again" }).click();
  await expect(page.getByRole("list", { name: "Cards that fit" }).getByText("Frozen Wizard 30")).toBeVisible();
});

test("the deck as a whole: chances of the opening hand, roles and problems", async ({ page }) => {
  await answers(page);
  await openDeck(page, "Whole");
  await page.getByRole("tab", { name: "Advisor" }).click();
  await page.getByRole("button", { name: "The deck as a whole" }).click();
  const whole = page.getByRole("region", { name: "The deck as a whole" });
  await expect(whole.getByText("A starter in 5 cards")).toBeVisible();
  await expect(whole.getByText("52.4 %")).toBeVisible();
  await expect(whole.getByText("Amber Dragon 2, Silent Dragon 3")).toBeVisible();
  await expect(whole.getByText("has no cards in your deck its search can pick.")).toBeVisible();
  await expect(whole.getByText(/not a measured game/)).toBeVisible();
  await expectAccessible(page);
  await shot(page, "advisor-whole");
});
