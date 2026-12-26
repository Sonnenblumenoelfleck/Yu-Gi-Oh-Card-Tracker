import { expect, type Page } from "@playwright/test";

import { expectAccessible, expectNoSidewaysScroll } from "../app/helpers";
import { test } from "../quiet";
import { openDeck, savedDeck, shot } from "./decks";

// The test server has no card relationship index (it needs the real catalog), so the advisor's answers are given here,
// in the shape the server gives them. Adding a card and setting one aside go to the real server.
const NAMES = { 1030: "Frozen Wizard 30", 1002: "Amber Dragon 2", 1003: "Silent Dragon 3" };
const cards = Object.fromEntries(Object.entries(NAMES).map(([id, name]) => [id, { id: Number(id), name, type: "Spell Card", image_id: Number(id), text: `Fictional text of ${name}.` }]));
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
    strategies: null, contributions: { 1002: 12.5 }, context: CONTEXT, cards,
    swaps: [{ remove: 1003, remove_score: 4.0, add: 1030, add_score: 71.4, copies: 1, text: [{ card: 1003 }, " shows little synergy with the rest of the deck (4/100). ", { card: 1030 }, " scores 71/100 for this deck."] }],
  } }));
  await page.route("**/api/v1/advisor/compare", (route) => route.fulfill({ json: {
    before: { main: 40, extra: 0, starters: 4, interruptions: 2, starter_5: 52.4, interruption_5: 30.1, synergy: 3.6 },
    after: { main: 40, extra: 0, starters: 4, interruptions: 2, starter_5: 52.4, interruption_5: 30.1, synergy: 5.4 }, cards,
  } }));
  await page.route("**/api/v1/advisor/archetypes", (route) => route.fulfill({ json: { archetypes: ["Lantern", "Volcanic"] } }));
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
  await expect(page.getByLabel("Card text")).toHaveText("Fictional text of Frozen Wizard 30.");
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
  await expect(page.getByText("1 card is set aside for this deck")).toBeVisible();
  const kept = await page.request.get(`/api/v1/advisor/set-aside?deck=${encodeURIComponent(`${folder}/Set aside`)}`);
  expect(((await kept.json()) as { cards: number[] }).cards).toEqual([1030]);
  await page.getByText("1 card is set aside for this deck").click();
  await expect(page.getByRole("list", { name: "Set aside for this deck" }).getByText("Frozen Wizard 30")).toBeVisible();
  await page.getByRole("list", { name: "Set aside for this deck" }).getByRole("button", { name: "Suggest again" }).click();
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

test("a swap is compared, and Replace changes the deck in one step", async ({ page }) => {
  await answers(page);
  const folder = await openDeck(page, "Swapped");
  await page.getByRole("tab", { name: "Advisor" }).click();
  await page.getByRole("button", { name: "The deck as a whole" }).click();
  const whole = page.getByRole("region", { name: "The deck as a whole" });
  await whole.getByRole("button", { name: "Compare" }).click();
  const table = whole.getByRole("table", { name: "Before and after" });
  await expect(table.getByRole("row", { name: /Synergy/ })).toContainText("3.6");
  await expect(table.getByRole("row", { name: /Synergy/ })).toContainText("5.4");
  await expectAccessible(page);
  await whole.getByRole("button", { name: "Replace 1×" }).click();
  await expect.poll(async () => {
    const { main } = await savedDeck(page, folder, "Swapped");
    return [main.filter((id) => id === 1003).length, main.filter((id) => id === 1030).length, main.length];
  }).toEqual([1, 1, 40]);
});

test("an empty deck starts from an archetype; the weights of the criteria can be changed and set back", async ({ page }) => {
  let asked: { seed_archetype?: string | null; weights?: Record<string, number> } = {};
  await answers(page);
  await page.route("**/api/v1/advisor/recommend", (route) => {
    asked = route.request().postDataJSON() as typeof asked;
    return route.fulfill({ json: { ok: true, recommendations: [RECOMMENDATION], candidates: 25, scored: 20, hidden: {}, weights: {}, profile: {}, context: CONTEXT, cards, elapsed_ms: 3, cached: false } });
  });
  await openDeck(page, "Empty", []);
  await page.getByRole("tab", { name: "Advisor" }).click();
  const start = page.getByRole("region", { name: "Start from an archetype" });
  await start.getByLabel("Archetype").selectOption("Volcanic");
  await expect(page.getByRole("list", { name: "Cards that fit" }).getByText("Frozen Wizard 30")).toBeVisible();
  expect(asked.seed_archetype).toBe("Volcanic");

  await page.getByText("Weight of each criterion").click();
  const direct = page.getByRole("slider", { name: "Direct effect synergy" });
  await direct.fill("2");
  await expect.poll(() => asked.weights?.direct).toBe(2);
  await expect(page.getByText("Weight of each criterion (changed)")).toBeVisible();
  await page.getByRole("button", { name: "All back to 1×" }).click();
  await expect(direct).toHaveValue("1");
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
});

test("a card pool chosen in the advisor goes with its question", async ({ page }) => {
  let asked: { history?: { mode?: string; era?: string } | null } = {};
  await answers(page);
  await page.route("**/api/v1/advisor/recommend", (route) => {
    asked = route.request().postDataJSON() as typeof asked;
    return route.fulfill({ json: { ok: true, recommendations: [RECOMMENDATION], candidates: 25, scored: 20, hidden: {}, weights: {}, profile: {}, context: CONTEXT, cards, elapsed_ms: 3, cached: false } });
  });
  await page.route("**/api/v1/editions/choices", (route) => route.fulfill({ json: {
    modes: [{ key: "all", label: "All editions" }, { key: "era", label: "Card release era" }], eras: [{ key: "gx", label: "GX era" }],
    regions: [{ key: "eu", label: "European TCG" }], eligibility: [{ key: "logical", label: "Original card availability" }], present: true, building: false } }));
  await page.route("**/api/v1/editions/pool", (route) => route.fulfill({ json: { description: "GX era (European TCG)", errors: [], active: true, eligible_cards: null, inferred_dates: null } }));
  await page.route("**/api/v1/settings/deck-tools", (route) => route.fulfill({ status: 200, json: {} }));
  await openDeck(page, "Pool");
  await page.getByRole("tab", { name: "Advisor" }).click();
  await page.locator("summary", { hasText: /^Card pool/ }).click();
  await page.getByLabel("Card pool", { exact: true }).selectOption("era");
  await page.getByLabel("Era", { exact: true }).selectOption("gx");
  await expect(page.getByText(/GX era \(European TCG\) · Current card texts/)).toBeVisible();
  await expect.poll(() => asked.history?.era).toBe("gx");
  expect(asked.history?.mode).toBe("era");
  await expectAccessible(page);
});

const measure = (share: number) => ({ hands: 200, any_legal_play: share, starter_legal_play: 40, no_legal_play: 100 - share, avg_legal_cards: 2.5, never_playable: [], undetermined: 0 });

test("opening hands are measured with the rules engine, against a swap on the same seeds", async ({ page }) => {
  let asked: { main?: number[]; after?: { main: number[] } | null } = {};
  await answers(page);
  await page.route("**/api/v1/advisor/opening-hands", (route) => {
    asked = route.request().postDataJSON() as typeof asked;
    return route.fulfill({ json: { ok: true, error: null, hands: 200, before: measure(81.5), after: asked.after ? measure(88) : null } });
  });
  await openDeck(page, "Measured");
  await page.getByRole("tab", { name: "Advisor" }).click();
  await page.getByRole("button", { name: "The deck as a whole" }).click();
  const whole = page.getByRole("region", { name: "The deck as a whole" });
  await whole.getByLabel("Against").selectOption({ index: 1 });
  await whole.getByRole("button", { name: "Measure 200 opening hands" }).click();
  const table = whole.getByRole("table", { name: "Measured opening hands" });
  await expect(table.getByRole("row", { name: /legal play/ })).toContainText("81.5%");
  await expect(table.getByRole("row", { name: /legal play/ })).toContainText("88%");
  expect(asked.after?.main.length).toBe(asked.main?.length); // the swap keeps the size
  expect(asked.after?.main).not.toEqual(asked.main);
  await expect(whole.getByText(/identical seeds, going first/)).toBeVisible();
  await expectAccessible(page);
});

test("without the duel engine the measurement says how to get it", async ({ page }) => {
  await answers(page);
  await page.route("**/api/v1/advisor/opening-hands", (route) => route.fulfill({ json: { ok: false, error: "The duel engine is not installed (Settings → Duel Engine).", hands: null, before: null, after: null } }));
  await openDeck(page, "Unmeasured");
  await page.getByRole("tab", { name: "Advisor" }).click();
  await page.getByRole("button", { name: "The deck as a whole" }).click();
  await page.getByRole("button", { name: "Measure 200 opening hands" }).click();
  await expect(page.getByText("The duel engine is not installed")).toBeVisible();
});
