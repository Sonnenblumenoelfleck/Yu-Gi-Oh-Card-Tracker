import { expect, type Page } from "@playwright/test";

import { change, expectAccessible, expectNoSidewaysScroll, openSignedIn } from "../app/helpers";
import { test } from "../quiet";
import { savedDeck, shot } from "./decks";

declare const process: { pid: number }; // no Node types are installed

// The test server has no card relationship index, so the generator's answers are given here in the shape the server
// gives them. Saving a proposal goes to the real server (POST /api/v1/decks).
const MAIN = Array.from({ length: 40 }, (_, at) => 1001 + (at % 20));
const card = (id: number, name: string) => ({ id, name, type: "Spell Card", image_id: id, text: "" });
const CARDS = Object.fromEntries([[1001, "Azure Dragon 1"], [1002, "Amber Dragon 2"], [1030, "Frozen Wizard 30"]].map(([id, name]) => [String(id), card(id as number, name as string)]));
const quality = { quality: 81.5, synergy: 72.1, consistency: 88.0, cohesion: 90, dead_cards: 0, conflicts: 0, interaction_density: 20, resource_cards: 30, roles: { starter: 12 }, probabilities: { starter_5: 86.4 }, objective: {} };
const proposal = (id: string, name: string) => ({
  id, name, strategy: "Lantern", strategy_key: "arch:Lantern", strategy_kind: "archetype", primary_archetype: "Lantern", secondary: [], goal: "Balanced", goal_key: "balanced",
  main: MAIN, extra: [], side: [], sizes: { main: 40, extra: 0, side: 0 }, mechanics: ["effect"], quality,
  explanation: { cards: [{ card_id: 1002, copies: 2, zone: "main", roles: ["starter"], centrality: 10, reason: "2 copies because it is a starter", evidence: [{ criterion: "search", strength: 0.8, confidence: "parsed", text: [{ card: 1002 }, " searches ", { card: 1001 }, "."], deck_cards: [1001], direction: "card->deck" }], warnings: [] }] },
  strengths: ["High starter access (86.4% to open at least one starter)."], weaknesses: ["Few ways to interrupt."], composition: { core: 30 }, card_relevance: { 1001: "core" },
  engine_graph: {}, static_routes: [{ cards: [1002, 1001], text: "Amber Dragon 2 → Azure Dragon 1", verified: false }], incomplete: [], unmet_requirements: [],
  missing: [{ card_id: 1030, missing: 1, price: 0.4 }], score: 5.2, validation: { ok: true, problems: [] },
});
const DONE = {
  id: "G1", op: "generate", status: "done", stage: "Ranking proposals", fraction: 1, message: "", error: null, elapsed: 2,
  result: { decks: [proposal("gen-1", "Lantern – Azure Dragon"), proposal("gen-2", "Lantern – Amber Dragon")], notes: ["Large pool: optimised over the most connected cards."],
    report: { history: "All editions", history_errors: [], collection_revision: 1, eligibility: "logical", owned_cards: 20, owned_copies: 40 }, timings: {}, candidates_built: 4, collection_revision: 1, engine_validation: false },
  cards: CARDS,
};

async function generator(page: Page, asked: unknown[] = []) {
  let polls = 0;
  await page.route("**/api/v1/generator/jobs", (route) => {
    asked.push(route.request().postDataJSON());
    polls = 0;
    return route.fulfill({ status: 202, json: { ...DONE, status: "queued", fraction: 0, result: null, cards: {} } });
  });
  await page.route("**/api/v1/generator/jobs/G1", (route) => {
    if (route.request().method() === "DELETE") return route.fulfill({ status: 204, body: "" });
    polls++;
    return route.fulfill({ json: polls < 2 ? { ...DONE, status: "running", stage: "Constructing candidate decks", fraction: 0.4, result: null, cards: {} } : DONE });
  });
}

test("decks are generated with progress, their proposals explained and compared, and one is saved as a deck", async ({ page }) => {
  const asked: { count?: number; ownership?: string }[] = [];
  await generator(page, asked);
  await openSignedIn(page, "/generator");
  await expect(page.getByRole("heading", { name: "Deck Generator" })).toBeVisible();
  await page.getByLabel("How many proposals").selectOption("2");
  await page.getByRole("button", { name: "Generate decks" }).click();
  await expect(page.getByRole("region", { name: "Generating" })).toContainText("Constructing candidate decks");
  const found = page.getByRole("list", { name: "Proposals" });
  await expect(found.getByText("Lantern – Azure Dragon")).toBeVisible();
  expect(asked[0]).toMatchObject({ count: 2, ownership: "owned" });
  await expect(page.getByText("2 copies because it is a starter")).toBeVisible();
  await expect(page.getByText("Amber Dragon 2 searches Azure Dragon 1.")).toBeVisible();
  await expect(page.getByText("High starter access")).toBeVisible();
  await expect(page.getByText("1× Frozen Wizard 30 · €0.40")).toBeVisible();
  await expect(page.getByText(/not win rates/).first()).toBeVisible();
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
  await shot(page, "generator-result");

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "YDK file" }).first().click();
  const file = await downloading;
  expect(file.suggestedFilename().replaceAll("_", " ")).toBe("Lantern – Azure Dragon.ydk"); // WebKit puts _ for spaces, as in cards/whole.spec.ts

  await page.getByRole("button", { name: "Compare the proposals" }).click();
  const table = page.getByRole("dialog", { name: "Compare the proposals" }).getByRole("table");
  await expect(table.getByRole("row", { name: /Quality/ })).toContainText("81.5");
  await page.getByRole("dialog", { name: "Compare the proposals" }).getByRole("button", { name: "Close" }).last().click();

  // A folder of its own: all tests share one server, and nothing may be left where another test looks.
  const folder = `T${process.pid} ${test.info().project.name} proposals`;
  await change(page, "POST", "/deck-folders", { path: folder, color: "#5e86dc", description: "" });
  await page.reload();
  await page.getByRole("button", { name: "Generate decks" }).click();
  await expect(found.getByText("Lantern – Azure Dragon")).toBeVisible();
  const name = `Proposal ${process.pid}`;
  await page.getByRole("button", { name: "Save as a deck" }).first().click();
  const save = page.getByRole("dialog", { name: "Save as a deck" });
  await save.getByLabel("Name").fill(name);
  await save.getByLabel("Folder").selectOption(folder);
  await save.getByRole("button", { name: "Save" }).click();
  await expect(save.getByRole("link", { name: "Open the deck" })).toBeVisible();
  expect((await savedDeck(page, folder, name)).main).toEqual(MAIN);
  await save.getByRole("link", { name: "Open the deck" }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
});

test("a running generation stops; Optimise further and Something different ask again with their settings", async ({ page }) => {
  const asked: { effort?: string; diversity?: string; avoid?: number[]; archetype?: string | null }[] = [];
  let stopped = false;
  await generator(page, asked);
  await page.route("**/api/v1/generator/jobs/G1", (route) => {
    if (route.request().method() === "DELETE") {
      stopped = true;
      return route.fulfill({ status: 204, body: "" });
    }
    return route.fulfill({ json: stopped ? { ...DONE, status: "cancelled", result: null, cards: {} } : { ...DONE, status: "running", stage: "Optimizing card selections", fraction: 0.6, result: null, cards: {} } });
  });
  await openSignedIn(page, "/generator");
  await page.getByRole("button", { name: "Generate decks" }).click();
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText("The generation was stopped.")).toBeVisible();

  await page.unroute("**/api/v1/generator/jobs/G1");
  stopped = false;
  await generator(page, asked);
  await page.getByRole("button", { name: "Generate decks" }).click();
  await expect(page.getByRole("list", { name: "Proposals" }).getByText("Lantern – Azure Dragon")).toBeVisible();
  await page.getByRole("button", { name: "Optimise further" }).first().click();
  await expect.poll(() => asked.length).toBe(3);
  expect(asked[2]).toMatchObject({ effort: "advanced", diversity: "variants", archetype: "Lantern" });
  await expect(page.getByRole("list", { name: "Proposals" }).getByText("Lantern – Azure Dragon")).toBeVisible();
  await page.getByRole("button", { name: "Something different" }).first().click();
  await expect.poll(() => asked.length).toBe(4);
  expect(asked[3]).toMatchObject({ diversity: "max", avoid: [1002] });
});

test("missing-card suggestions and the check against the collection as it is now", async ({ page }) => {
  await generator(page);
  await page.route("**/api/v1/generator/upgrades", (route) => route.fulfill({ status: 202, json: { ...DONE, id: "U1", op: "upgrade", status: "queued", result: null, cards: {} } }));
  await page.route("**/api/v1/generator/jobs/U1", (route) => route.fulfill({ json: { ...DONE, id: "U1", op: "upgrade", result: { add: [{ card_id: 1030, copies: 2, buy: 1, price: 0.4 }], remove: [{ card_id: 1001, copies: 2 }] }, cards: CARDS } }));
  await page.route("**/api/v1/generator/check", (route) => route.fulfill({ json: { collection_revision: 2, fully_owned: false, short: { 1030: 1 }, ineligible: [], checked: "" } }));
  await openSignedIn(page, "/generator");
  await page.getByRole("button", { name: "Generate decks" }).click();
  await expect(page.getByRole("list", { name: "Proposals" }).getByText("Lantern – Azure Dragon")).toBeVisible();
  await page.getByRole("button", { name: "Check what I own now" }).first().click();
  await expect(page.getByText("1 copies are not owned now.")).toBeVisible();
  await page.getByRole("button", { name: "Missing-card suggestions" }).first().click();
  const suggested = page.getByRole("region", { name: "Missing-card suggestions" });
  await expect(suggested).toContainText("+2 Frozen Wizard 30 (buy 1, €0.40)");
  await expect(suggested).toContainText("−2 Azure Dragon 1");
  await expectAccessible(page);
});

test("the generator is in the menu and on the list of decks", async ({ page }) => {
  await openSignedIn(page, "/decks");
  await page.getByRole("link", { name: "Generate", exact: true }).click();
  await expect(page).toHaveURL(/\/generator$/);
  await expect(page.getByRole("heading", { name: "Deck Generator" })).toBeVisible();
});

test("a card pool: the editions of a region are chosen, the pool is described and sent with the request", async ({ page }) => {
  const asked: { history?: { mode?: string; edition_a?: string; region?: string } }[] = [];
  await generator(page, asked);
  await page.route("**/api/v1/editions/choices", (route) => route.fulfill({ json: {
    modes: [{ key: "all", label: "All editions" }, { key: "upto", label: "Released up to and including an edition" }],
    eras: [{ key: "gx", label: "GX era" }], regions: [{ key: "eu", label: "European TCG" }, { key: "na", label: "North American TCG" }],
    eligibility: [{ key: "logical", label: "Original card availability" }, { key: "strict", label: "Strict historical printings" }], present: true, building: false } }));
  await page.route("**/api/v1/editions?*", (route) => route.fulfill({ json: { editions: [
    { id: "lob", label: "LOB – Legend of Blue Eyes White Dragon – 2002", code: "LOB", date: "2002-03-08", confidence: "verified", type: "booster" },
    { id: "mrd", label: "MRD – Metal Raiders – 2002 ≈", code: "MRD", date: "2002-06-26", confidence: "inferred", type: "booster" }] } }));
  await page.route("**/api/v1/editions/pool", (route) => {
    const pool = route.request().postDataJSON() as { mode: string };
    return route.fulfill({ json: pool.mode === "upto" ? { description: "Released up to and including LOB (European TCG)", errors: [], active: true, eligible_cards: 126, inferred_dates: 0 }
      : { description: "All editions", errors: [], active: false, eligible_cards: null, inferred_dates: null } });
  });
  await page.route("**/api/v1/settings/deck-tools", (route) => route.fulfill({ status: 200, json: {} }));
  await openSignedIn(page, "/generator");
  await page.locator("summary", { hasText: /^Card pool/ }).click();
  await page.getByLabel("Card pool", { exact: true }).selectOption("upto");
  await page.getByRole("combobox", { name: "Up to and including" }).click();
  await page.getByRole("option", { name: /LOB – Legend/ }).click();
  await expect(page.getByText(/Released up to and including LOB \(European TCG\) · 126 cards · Current card texts/)).toBeVisible();
  await expect(page.getByText("Card pool (limited)")).toBeVisible();
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
  await page.getByRole("button", { name: "Generate decks" }).click();
  await expect.poll(() => asked.length).toBe(1);
  expect(asked[0]!.history).toMatchObject({ mode: "upto", edition_a: "lob", region: "eu" });
});

test("the cards of chosen decks are kept back", async ({ page }) => {
  const asked: { reserve_decks?: string[] }[] = [];
  await generator(page, asked);
  const folder = `T${process.pid} ${test.info().project.name} kept`;
  await openSignedIn(page, "/generator");
  await change(page, "POST", "/deck-folders", { path: folder, color: "#5e86dc", description: "" });
  await change(page, "POST", "/decks", { name: "Kept", folder, main: MAIN, extra: [], side: [] });
  await page.reload();
  await page.locator("summary", { hasText: /^Keep the cards of decks/ }).click();
  await page.getByLabel(`${folder} / Kept`).check();
  await expect(page.locator("summary", { hasText: "Keep the cards of 1 deck" })).toBeVisible();
  await page.getByRole("button", { name: "Generate decks" }).click();
  await expect.poll(() => asked.length).toBe(1);
  expect(asked[0]!.reserve_decks).toEqual([`${folder}/Kept.ydk`]);
});

test("a proposal is tested with the rules engine: opening hands and the first turns it found", async ({ page }) => {
  await generator(page);
  await page.route("**/api/v1/generator/opening-hands", (route) => route.fulfill({ json: {
    ok: true, error: null, lines_error: null,
    hands: { hands: 200, any_legal_play: 92.5, starter_legal_play: 71, no_legal_play: 7.5, avg_legal_cards: 3.1, never_playable: [1030], undetermined: 0 },
    lines: { measured: true, hands: 20, beam: 3, depth: 6, scope: "first turn, going first, bounded beam search", goal: "balanced", engine_score: 1.2,
      passive: { hands: 20, undetermined: 0, boss_rate: 0.65, extra_avg: 1.4, monsters_avg: 2.1, interaction_avg: 0.8, resources_avg: 1.5, searched_avg: 0.9, search_rate: 0.6, starter_executed_rate: 0.75, alt_endings_avg: 1.2, damage_avg: 0 },
      recovery_boss_rate: 0.4, routes_seen: ["Azure Dragon 1 → Frozen Wizard 30"], card_usage: {}, hand_scores: {}, verified_routes: 1 },
  } }));
  await openSignedIn(page, "/generator");
  await page.getByRole("button", { name: "Generate decks" }).click();
  await expect(page.getByRole("list", { name: "Proposals" }).getByText("Lantern – Azure Dragon")).toBeVisible();
  await page.getByRole("button", { name: "Test opening hands" }).first().click();
  const tested = page.getByRole("region", { name: "Tested with the rules engine" }).first();
  await expect(tested).toContainText("92.5 %");
  await expect(tested).toContainText("65 %");
  await expect(tested).toContainText("Azure Dragon 1 → Frozen Wizard 30");
  await expect(tested).toContainText("Drawn often but never playable: Frozen Wizard 30");
  await expectAccessible(page);
});
