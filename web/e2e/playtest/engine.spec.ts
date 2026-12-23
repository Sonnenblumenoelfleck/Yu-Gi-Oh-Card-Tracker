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
