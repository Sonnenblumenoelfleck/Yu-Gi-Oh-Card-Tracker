import { expect, type Browser, type Page } from "@playwright/test";

import { change, expectAccessible, expectNoSidewaysScroll, openSignedIn } from "../app/helpers";
import { test } from "../quiet";

declare const process: { pid: number }; // no Node types are installed

// Social (fork, docs/Social.md): two users of their own become friends; neither sees anything of the other otherwise.
const name = (what: string) => `e2e-${what}-${process.pid}-${test.info().project.name}`.toLowerCase().replace(/[^a-z0-9-]/g, "-");
const PASSWORD = "e2e-password-123";

async function user(browser: Browser, baseURL: string, admin: Page, username: string): Promise<Page> {
  await change(admin, "POST", "/users", { username, password: PASSWORD });
  const context = await browser.newContext({ baseURL, ...(test.info().project.use.viewport ? { viewport: test.info().project.use.viewport } : {}) });
  const page = await context.newPage();
  const answer = await page.request.post("/api/v1/session", { data: { username, password: PASSWORD }, headers: { "X-OpenYuGi-Client": "web", Origin: baseURL } });
  expect(answer.status()).toBe(200);
  return page;
}

async function copies(who: Page, card: number): Promise<number> {
  return JSON.stringify(await (await who.request.get("/api/v1/collections/Main.json")).json()).split(`"card_id":${card}`).length - 1;
}

async function remove(admin: Page, username: string) {
  const accounts = (await (await admin.request.get("/api/v1/users", { headers: { "X-OpenYuGi-Client": "web" } })).json()) as { id: string; username: string }[];
  const account = accounts.find((one) => one.username === username);
  if (account) await change(admin, "DELETE", `/users/${account.id}?confirm=${username}`, undefined);
}

test("a friend request is sent by user name, accepted, and both see each other as friends", async ({ page, browser, baseURL }) => {
  const [first, second] = [name("ann"), name("ben")];
  await openSignedIn(page, "/");
  const ann = await user(browser, baseURL!, page, first);
  const ben = await user(browser, baseURL!, page, second);
  try {
    await ann.goto("/settings?tab=friends");
    await ann.getByLabel("User name of a friend").fill(second);
    await ann.getByRole("button", { name: "Send a request" }).click();
    await expect(ann.getByRole("list", { name: "Your requests" })).toContainText(second);
    await expectNoSidewaysScroll(ann);
    await expectAccessible(ann);
    await ben.goto("/settings?tab=friends");
    const asked = ben.getByRole("list", { name: "Requests to you" }).getByRole("listitem").filter({ hasText: first });
    await asked.getByRole("button", { name: "Accept" }).click();
    await expect(ben.getByRole("list", { name: "Your friends" })).toContainText(first);
    await expect(ben.getByRole("list", { name: "Notifications" })).toContainText("sent you a friend request");
    await ann.reload();
    await expect(ann.getByRole("list", { name: "Your friends" })).toContainText(second);
    await expect(ann.getByRole("list", { name: "Notifications" })).toContainText("is your friend now");
    await expectAccessible(ben);
  } finally {
    await ann.context().close();
    await ben.context().close();
    await remove(page, first);
    await remove(page, second);
  }
});

test("a deck is shared with one account, looked at, compared and copied, and taken back", async ({ page, browser, baseURL }) => {
  const [first, second] = [name("cid"), name("dee")];
  await openSignedIn(page, "/");
  const cid = await user(browser, baseURL!, page, first);
  const dee = await user(browser, baseURL!, page, second);
  try {
    await change(cid, "POST", "/decks", { name: "Cid Deck", folder: "main", main: [1001, 1001, 1002], extra: [], side: [] });
    await cid.goto("/settings?tab=friends");
    const share = cid.getByRole("region", { name: "Share" });
    await share.getByLabel("What to share").selectOption({ label: "Deck Cid Deck" });
    await share.getByLabel("With all my friends").uncheck();
    await share.getByLabel(/With these accounts/).fill(second);
    await share.getByRole("button", { name: "Share", exact: true }).click();
    await expect(cid.getByRole("list", { name: "What you share" })).toContainText("Cid Deck");
    await expectAccessible(cid);
    await dee.goto("/settings?tab=friends");
    const shared = dee.getByRole("region", { name: "Shared with you" });
    await shared.getByRole("button", { name: "Look at it" }).click();
    await expect(shared).toContainText("3 main");
    await shared.getByRole("button", { name: "Compare with my collection" }).click();
    await expect(shared).toContainText(/You miss 3 copies|You have every card/);
    await shared.getByRole("button", { name: "Copy into my decks" }).click();
    await expect.poll(async () => JSON.stringify(await (await dee.request.get("/api/v1/decks")).json())).toContain("Cid Deck from");
    await expectNoSidewaysScroll(dee);
    await cid.getByRole("list", { name: "What you share" }).getByRole("button", { name: "Take back" }).click();
    await dee.reload();
    await expect(dee.getByRole("region", { name: "Shared with you" })).toHaveCount(0);
  } finally {
    await cid.context().close();
    await dee.context().close();
    await remove(page, first);
    await remove(page, second);
  }
});

test("two friends trade: one offers, the other proposes, the first accepts, and both collections change", async ({ page, browser, baseURL }) => {
  const [first, second] = [name("eve"), name("fay")];
  await openSignedIn(page, "/");
  const eve = await user(browser, baseURL!, page, first);
  const fay = await user(browser, baseURL!, page, second);
  try {
    for (const [who, card] of [[eve, 1001], [fay, 1002]] as const) {
      await change(who, "POST", "/collections", { name: "Main" });
      const [printing] = ((await (await who.request.get(`/api/v1/db/cards/${card}`)).json()) as { card_sets: { set_code: string; set_rarity: string; variant_id: string }[] }).card_sets;
      await change(who, "POST", "/collections/Main.json/batch", { operations: [{ op: "add", quantity: 1, card_id: card, set_code: printing!.set_code, rarity: printing!.set_rarity, variant_id: printing!.variant_id }] });
    }
    await change(eve, "POST", "/social/friend-requests", { username: second });
    const request = ((await (await fay.request.get("/api/v1/social")).json()) as { incoming: { id: string }[] }).incoming[0]!.id;
    await change(fay, "POST", `/social/friend-requests/${request}/accept`, undefined);
    // Eve offers her copy.
    await eve.goto("/settings?tab=friends");
    const trading = eve.getByRole("region", { name: "Trading" });
    await trading.getByLabel("From the collection").selectOption("Main.json");
    await trading.getByLabel("Copies", { exact: true }).selectOption({ index: 1 });
    await trading.getByRole("button", { name: "Offer for trade" }).click();
    await expect(trading.getByRole("list", { name: "Your copies for trade" })).toContainText("card 1001");
    await expectAccessible(eve);
    // Fay takes it for nothing in return, into her Main.
    await fay.goto("/settings?tab=friends");
    const hers = fay.getByRole("region", { name: "Trading" });
    await hers.getByLabel("A friend's copies for trade").selectOption({ label: first });
    await hers.getByLabel("Take of card 1001").fill("1");
    await hers.getByLabel("Received cards go to").first().selectOption("Main.json");
    await hers.getByRole("button", { name: "Propose the trade" }).click();
    await expect(hers.getByRole("list", { name: "Trade proposals" })).toContainText("waiting for an answer");
    await expectNoSidewaysScroll(fay);
    // Eve accepts; the copy moves.
    await eve.reload();
    const proposals = eve.getByRole("list", { name: "Trade proposals" });
    await proposals.getByLabel("Received cards go to").selectOption("Main.json");
    await proposals.getByRole("button", { name: "Accept" }).click();
    await expect(proposals).toContainText("done");
    expect(await copies(fay, 1001)).toBeGreaterThan(0);
    expect(await copies(eve, 1001)).toBe(0);
  } finally {
    await eve.context().close();
    await fay.context().close();
    await remove(page, first);
    await remove(page, second);
  }
});
