import { expect } from "@playwright/test";
import { change, expectAccessible, expectNoSidewaysScroll, openSignedIn } from "../app/helpers";
import { test } from "../quiet";

declare const process: { pid: number }; // no Node types are installed

// The choices of a new engine duel need no engine to be shown: the setup's answer says it is installed (the engine
// itself is tested in engine.spec.ts when the test server has one). At every width, the phone's included.
test("the computer opponent and a day in the past are chosen on the engine page, also on a phone", async ({ page }) => {
  await page.route("**/api/v1/engine-duels/setup", async (route) => {
    const answer = await route.fetch();
    return route.fulfill({ response: answer, json: { ...(await answer.json()), installed: true } });
  });
  const folder = `T${process.pid} ${test.info().project.name} choices`;
  await openSignedIn(page, "/playtest/engine");
  await change(page, "POST", "/deck-folders", { path: folder, color: "#5e86dc", description: "" });
  await change(page, "POST", "/decks", { name: "Mine", folder, main: Array(40).fill(1002), extra: [], side: [] });
  await page.reload();
  const setup = page.getByRole("region", { name: "A new duel" });
  await setup.getByLabel("Mode").selectOption({ label: "Against the computer" });
  const opponent = setup.getByLabel("Computer opponent");
  await expect(opponent.getByRole("option")).toHaveText(["Basic AI", /easy/, /normal/, /hard/]);
  await opponent.selectOption({ label: "Strategic AI, normal" });
  await expect(setup.getByText("Plans each turn; a second or two per decision")).toBeVisible();
  await setup.getByLabel("Format").selectOption({ label: "A day in the past (historical, experimental)" });
  await expect(setup.getByLabel("Region")).toHaveValue("eu");
  await setup.getByLabel("Day").fill("2008-05-01");
  await expect(setup.getByLabel("Day")).toHaveValue("2008-05-01");
  await expectNoSidewaysScroll(page);
  await expectAccessible(page, "section[aria-label='A new duel']");
});
