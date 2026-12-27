import { expect, type Page } from "@playwright/test";

import { change, expectAccessible, expectNoSidewaysScroll, openSignedIn } from "../app/helpers";
import { test } from "../quiet";

declare const process: { pid: number; env: Record<string, string | undefined> }; // no Node types are installed

// The rules engine is installed only when the server is started with E2E_DUEL_DIR (web/e2e/server.py); without it the
// page explains how to install it, and the duel itself cannot be tested.
const POT_OF_GREED = 55144522;
const ELF = 15025844; // Mystical Elf

async function installed(page: Page): Promise<boolean> {
  const answer = await page.request.get("/api/v1/engine-duels/setup", { headers: { "X-OpenYuGi-Client": "web" } });
  return ((await answer.json()) as { installed: boolean }).installed;
}

test("the engine duel page: set up a duel, or how to install the engine", async ({ page }) => {
  await openSignedIn(page, "/playtest/engine");
  await expect(page.getByRole("heading", { name: "Engine duel" })).toBeVisible();
  if (await installed(page)) {
    await expect(page.getByRole("region", { name: "A new duel" }).getByLabel("Mode")).toBeVisible();
  } else {
    await expect(page.getByText("The duel engine is not installed")).toBeVisible();
    await expect(page.getByRole("link", { name: "Open the settings" })).toBeVisible();
  }
  await expect(page.getByRole("link", { name: /source code and licences/ })).toHaveAttribute("href", "/duel/licenses");
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
});

test("a solo duel with the rules engine: Pot of Greed draws two, surrender, history", async ({ page }) => {
  await openSignedIn(page, "/playtest/engine");
  test.skip(!(await installed(page)), "no duel engine on this test server (start it with E2E_DUEL_DIR)");
  const folder = `T${process.pid} ${test.info().project.name} engine`;
  await change(page, "POST", "/deck-folders", { path: folder, color: "#5e86dc", description: "" });
  await change(page, "POST", "/decks", { name: "Pots", folder, main: Array(40).fill(POT_OF_GREED), extra: [], side: [] });
  await change(page, "POST", "/decks", { name: "Elves", folder, main: Array(40).fill(ELF), extra: [], side: [] });
  await page.reload();
  const setup = page.getByRole("region", { name: "A new duel" });
  await setup.getByLabel("Mode").selectOption("solo");
  await setup.getByLabel("Format").selectOption("unrestricted");
  await setup.getByLabel("Your deck").selectOption({ label: `${folder} / Pots` });
  await setup.getByLabel("Opponent deck").selectOption({ label: `${folder} / Elves` });
  await setup.getByLabel("Seed").fill("7");
  await setup.getByRole("button", { name: "Start the duel" }).click();

  const decision = page.getByRole("region", { name: "Your decision" });
  await expect(decision.getByRole("button", { name: "End Turn" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("region", { name: "State of the duel" })).toContainText("LP 8000 : 8000");
  const hand = page.getByRole("group", { name: "Your hand" }).getByRole("button");
  await expect(hand).toHaveCount(5);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/engine-duel-${test.info().project.name}.png` });
  await expectAccessible(page);
  await decision.getByRole("button", { name: /^Activate: Pot of Greed/ }).first().click();
  // A chain window or a zone may come first: take what the engine offers until the hand has grown.
  for (let step = 0; step < 10 && (await hand.count()) !== 6; step++) {
    const pass = decision.getByRole("button", { name: /Pass|Spell & Trap Zone|S\/T Zone/ }).first();
    if (await pass.isVisible().catch(() => false)) await pass.click();
    await page.waitForTimeout(300);
  }
  await expect(hand).toHaveCount(6);
  await expect(page.getByRole("region", { name: "What happened" })).toContainText("Pot of Greed");

  await page.getByRole("button", { name: "Surrender" }).click();
  await expect(page.getByRole("region", { name: "A new duel" })).toBeVisible();
  await expect.poll(async () => JSON.stringify(await (await page.request.get("/api/v1/engine-duels/history", { headers: { "X-OpenYuGi-Client": "web" } })).json())).toContain("Pots");
  await openSignedIn(page, "/playtest/engine/history");
  await expect(page.getByRole("table")).toContainText("Pots");
});

// Legal in TCG: three of each, no card of a ban list (as tests/test_api_duel_guests.py).
const LEGAL = [89631139, 15025844, 13039848, 70781052, 5405694, 5318639, 10045474, 41420027, 83555666, 44095762, 24094653, 14558127, 33365932, 26889158]
  .flatMap((code) => [code, code, code]).slice(0, 40);

test("the licence page and a wrong invitation need no account, and show nothing else", async ({ browser, baseURL }) => {
  const stranger = await browser.newContext();
  const page = await stranger.newPage();
  await page.goto(`${baseURL}/duel/licenses`);
  await expect(page.getByRole("heading", { name: "Duel engine: source code and licences" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Sonnenblumenoelfleck/ })).toBeVisible();
  await expect(page.getByRole("navigation")).toHaveCount(0);
  await expectAccessible(page);
  await page.goto(`${baseURL}/duel/join/NOROOM00?t=nothing-at-all`);
  await expect(page.getByText(/not valid on this device|does not exist or has closed|Not a player/)).toBeVisible();
  expect(page.url()).not.toContain("nothing-at-all"); // the token leaves the address bar
  await page.goto(`${baseURL}/decks`);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible(); // the rest of the app stays closed
  await stranger.close();
});

test("a multiplayer room: the guest joins by the invitation, without an account", async ({ page, browser }) => {
  await openSignedIn(page, "/playtest/engine");
  test.skip(!(await installed(page)), "no duel engine on this test server (start it with E2E_DUEL_DIR)");
  const folder = `T${process.pid} ${test.info().project.name} room`;
  await change(page, "POST", "/deck-folders", { path: folder, color: "#5e86dc", description: "" });
  await change(page, "POST", "/decks", { name: "Legal", folder, main: LEGAL, extra: [], side: [] });
  await page.reload();
  await page.getByRole("radio", { name: /Multiplayer room/ }).check();
  const setup = page.getByRole("region", { name: "A new room" });
  await setup.getByLabel("Who starts").selectOption("host");
  await setup.getByRole("button", { name: "Open the room" }).click();
  const lobby = page.getByRole("region", { name: "Room" });
  const invite = await lobby.getByLabel("Invitation").inputValue();
  expect(invite).toMatch(/\/duel\/join\/[A-Z0-9]{8}\?t=/);
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);

  const guestContext = await browser.newContext({ viewport: page.viewportSize() });
  const guest = await guestContext.newPage();
  try {
    await guest.goto(invite);
    const guestLobby = guest.getByRole("region", { name: "Room" });
    await expect(guestLobby).toBeVisible();
    expect(guest.url()).not.toContain("?t=");
    await expect(guest.getByRole("navigation")).toHaveCount(0); // a page with this duel only
    if (process.env.SHOTS) await guest.screenshot({ path: `${process.env.SHOTS}/engine-guest-lobby-${test.info().project.name}.png` });
    await expectAccessible(guest);
    await guestLobby.getByLabel("Your name").fill("Alex");
    await guestLobby.getByLabel("Your deck (YDK)").fill(`#main\n${LEGAL.join("\n")}\n#extra\n!side\n`);
    await guestLobby.getByRole("button", { name: "Use this deck" }).click();
    await expect(guestLobby.getByText(/ready$/)).toBeVisible({ timeout: 20_000 }); // the first check of a format loads its card index
    await expect(lobby.getByRole("list", { name: "Who is ready" })).toContainText("Alex: deck chosen");

    await lobby.getByLabel("Your deck").selectOption({ label: `${folder} / Legal` });
    await lobby.getByRole("button", { name: "Use this deck" }).click();
    await lobby.getByRole("button", { name: "Ready" }).click();
    await guestLobby.getByRole("button", { name: "Ready" }).click();

    await expect(page.getByRole("region", { name: "Your decision" }).getByRole("button", { name: "End Turn" })).toBeVisible({ timeout: 20_000 });
    await expect(guest.getByRole("complementary", { name: "The duel" })).toContainText(/Waiting for|working/);
    await expect(guest.getByRole("group", { name: "Your hand" }).getByRole("button")).toHaveCount(5);
    if (process.env.SHOTS) {
      await guest.screenshot({ path: `${process.env.SHOTS}/engine-guest-${test.info().project.name}.png` });
      await page.screenshot({ path: `${process.env.SHOTS}/engine-host-${test.info().project.name}.png` });
    }
    await expectAccessible(guest);
    await guest.getByRole("button", { name: "Surrender" }).click();
    await expect(page.getByRole("complementary", { name: "The duel" })).toContainText("You won!");
    await page.getByRole("button", { name: "Back to the room" }).click();
    await expect(lobby).toContainText("Last duel: Host won");
  } finally {
    await guestContext.close();
    await page.getByRole("button", { name: "Close the room" }).click().catch(() => undefined);
  }
});

test("Engine duel in a deck's menu opens the duel with this deck chosen", async ({ page }) => {
  await openSignedIn(page, "/playtest/engine");
  const engine = await installed(page);
  const folder = `T${process.pid} ${test.info().project.name} from deck`;
  await change(page, "POST", "/deck-folders", { path: folder, color: "#5e86dc", description: "" });
  await change(page, "POST", "/decks", { name: "Chosen", folder, main: LEGAL, extra: [], side: [] });
  await openSignedIn(page, `/decks/${encodeURIComponent(folder)}/Chosen`);
  await page.getByRole("main").getByRole("button", { name: "More", exact: true }).click();
  await page.getByRole("menuitem", { name: "Engine duel" }).click();
  await expect(page).toHaveURL(/\/playtest\/engine\?deck=/);
  if (engine) await expect(page.getByRole("region", { name: "A new duel" }).getByLabel("Your deck")).toHaveValue(`${folder}/Chosen.ydk`);
  else await expect(page.getByText("The duel engine is not installed")).toBeVisible();
});

test("against the strategic computer: it plans its turn, and the duel comes back to me", async ({ page }) => {
  await openSignedIn(page, "/playtest/engine");
  test.skip(!(await installed(page)), "no duel engine on this test server (start it with E2E_DUEL_DIR)");
  test.setTimeout(120_000);
  const folder = `T${process.pid} ${test.info().project.name} strategic`;
  await change(page, "POST", "/deck-folders", { path: folder, color: "#5e86dc", description: "" });
  await change(page, "POST", "/decks", { name: "Elves", folder, main: Array(40).fill(ELF), extra: [], side: [] });
  await page.reload();
  const setup = page.getByRole("region", { name: "A new duel" });
  await setup.getByLabel("Mode").selectOption("ai");
  await setup.getByLabel("Computer opponent").selectOption("strategic-easy");
  await setup.getByLabel("Format").selectOption("unrestricted");
  await setup.getByLabel("Your deck").selectOption({ label: `${folder} / Elves` });
  await setup.getByLabel("AI deck").selectOption({ label: `${folder} / Elves` });
  await setup.getByLabel("Who starts").selectOption("opponent");
  await setup.getByLabel("Seed").fill("11");
  await setup.getByRole("button", { name: "Start the duel" }).click();
  // The computer goes first: it plans in its worker, plays, and passes the turn; then the decision is mine.
  const decision = page.getByRole("region", { name: "Your decision" });
  await expect(decision.getByRole("button", { name: "End Turn" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("region", { name: "State of the duel" })).toContainText("Turn 2");
  await expect(page.getByRole("region", { name: "What happened" })).toContainText(/Mystical Elf/);  // it played its turn
  await expectNoSidewaysScroll(page);
  await page.getByRole("button", { name: "Surrender" }).click();
  await expect(page.getByRole("region", { name: "A new duel" })).toBeVisible();
});
