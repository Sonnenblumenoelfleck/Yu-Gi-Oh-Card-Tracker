import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, take } from "../../api/client";
import type { components } from "../../api/schema";
import { messageOf } from "../../api/errors";
import { useChange } from "../../data/change";
import { Button } from "../../ui/Button";
import { Select, Switch } from "../../ui/Field";
import { Loading } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { NotSavedNote } from "../../ui/NotSavedNote";
import { say } from "../../ui/say";
import { deckToolsQuery } from "./data";

type Change = components["schemas"]["DeckToolsChange"];
type Settings = components["schemas"]["DeckToolsSettings"];
const PRICES = [null, 0.5, 1, 2, 5, 10, 20] as const;
const BUDGETS = [null, 10, 25, 50, 100, 250] as const;
const INTERVALS = [1, 5, 10, 15, 30, 60] as const;
const euro = (amount: number | null, none: string) => (amount === null ? none : `€${amount}`);

/** The Deck Advisor, the Deck Generator and their indexes (docs/DeckAdvisor.md, docs/DeckGenerator.md). Each one takes effect at once. */
export function DeckTools() {
  const client = useQueryClient();
  const { data, error, refetch } = useQuery(deckToolsQuery);
  const change = useChange({
    send: (body: Change, once) => take(api.PATCH("/api/v1/settings/deck-tools", { body, headers: once })),
    refreshes: ["settings"],
    apply: (cache, saved) => cache.setQueryData(deckToolsQuery.queryKey, saved),
  });
  const act = useChange({
    send: (action: "refresh" | "check" | "rebuild", once) => take(api.POST("/api/v1/settings/deck-tools/{action}", { params: { path: { action } }, headers: once })),
    refreshes: ["settings", "decks"],
    apply: (cache, saved) => cache.setQueryData(deckToolsQuery.queryKey, saved),
    onSaved: (_saved, action) => say(action === "refresh" ? "Collections counted again" : action === "check" ? "Indexes are being checked" : "Indexes are being built anew"),
  });
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <Loading lines={6} label="Loading the deck tools" />;
  const { settings: s, status } = data;
  const on = (key: keyof Settings & keyof Change, label: string) => (
    <Switch label={label} checked={!!s[key]} disabled={change.busy} onChange={({ target }) => change.run({ [key]: target.checked } as Change)} />
  );
  const money = (key: "advisor_max_price" | "advisor_budget", label: string, choices: readonly (number | null)[], none: string) => (
    <Select label={label} value={String(s[key] ?? "")} disabled={change.busy}
      onChange={({ target }) => change.run(target.value ? { [key]: Number(target.value) } : { clear: [key] })}>
      {[...new Set([...choices, s[key] ?? null])].map((amount) => <option key={String(amount)} value={amount ?? ""}>{euro(amount, none)}</option>)}
    </Select>
  );
  return (
    <>
      <section aria-labelledby="deck-tools-advisor">
        <h3 id="deck-tools-advisor">Deck Advisor</h3>
        {on("advisor_enabled", "Deck Advisor on")}
        {on("advisor_auto_refresh", "New suggestions while a deck is changed")}
        {on("advisor_auto_index", "Rebuild the index when the card data changes")}
        {on("advisor_cooccurrence", "Count cards that are together in my saved decks")}
        {on("advisor_simulation", "Engine-assisted analysis (experimental, needs the duel engine)")}
        <Select label="Suggestions shown" value={String(s.advisor_limit)} disabled={change.busy} onChange={({ target }) => change.run({ advisor_limit: Number(target.value) })}>
          {[...new Set([10, 20, 30, 50, 100, s.advisor_limit])].toSorted((a, b) => a - b).map((count) => <option key={count} value={count}>{count}</option>)}
        </Select>
        {money("advisor_max_price", "Highest price per card, at first", PRICES, "Any price")}
        {money("advisor_budget", "Budget for the missing copies, at first", BUDGETS, "No budget")}
        <p className="settings-text">Index: {status.advisor.present ? `${status.advisor.cards.toLocaleString("en-US")} cards${status.advisor.built ? `, built ${status.advisor.built.slice(0, 10)}` : ""}` : "not there yet"}{status.advisor.building ? " · being built" : ""}{status.advisor.stale ? " · out of date" : ""}</p>
        {status.advisor.last_error && <Note kind="warn">{status.advisor.last_error}</Note>}
      </section>
      <section aria-labelledby="deck-tools-sync">
        <h3 id="deck-tools-sync">Keeping the indexes current</h3>
        {on("advisor_sync_on_open", "Check when the Advisor or the Generator is opened")}
        {on("advisor_sync_on_change", "Follow changes of the collections at once")}
        {on("advisor_sync_periodic", "Check now and then in the background")}
        <Select label="Background check" value={String(s.advisor_sync_interval)} disabled={change.busy || !s.advisor_sync_periodic}
          onChange={({ target }) => change.run({ advisor_sync_interval: Number(target.value) as Change["advisor_sync_interval"] })}>
          {INTERVALS.map((minutes) => <option key={minutes} value={minutes}>every {minutes} min</option>)}
        </Select>
        {on("advisor_sync_incremental", "Only what changed")}
        <p className="settings-text">
          Collections: {status.collections.collections}, revision {status.collections.revision} · Editions: {status.editions.present ? status.editions.editions.toLocaleString("en-US") : "not there yet"}{status.editions.building ? " (being built)" : ""}
        </p>
        <div className="settings-line">
          <Button small busy={act.busy} onClick={() => act.run("refresh")}>Count the collections again</Button>
          <Button small busy={act.busy} onClick={() => act.run("check")}>Check all indexes</Button>
          <Button small busy={act.busy} onClick={() => act.run("rebuild")}>Build all indexes anew</Button>
          <Button small look="quiet" onClick={() => void client.invalidateQueries({ queryKey: deckToolsQuery.queryKey })}>Refresh</Button>
        </div>
        <NotSavedNote change={act} />
      </section>
      <section aria-labelledby="deck-tools-generator">
        <h3 id="deck-tools-generator">Deck Generator</h3>
        <Select label="Main Deck, at first" value={String(s.generator_main_size)} disabled={change.busy} onChange={({ target }) => change.run({ generator_main_size: Number(target.value) })}>
          {[40, 45, 50, 55, 60].map((size) => <option key={size} value={size}>{size} cards</option>)}
        </Select>
        <Select label="Proposals, at first" value={String(s.generator_count)} disabled={change.busy} onChange={({ target }) => change.run({ generator_count: Number(target.value) })}>
          {[1, 2, 3, 5, 8, 10].map((count) => <option key={count} value={count}>{count}</option>)}
        </Select>
        <Select label="Effort, at first" value={s.generator_effort} disabled={change.busy} onChange={({ target }) => change.run({ generator_effort: target.value as Change["generator_effort"] })}>
          {(["fast", "balanced", "advanced", "expert"] as const).map((effort) => <option key={effort} value={effort}>{effort[0]!.toUpperCase() + effort.slice(1)}</option>)}
        </Select>
        <Select label="Longest generation" value={String(s.generator_time_budget)} disabled={change.busy} onChange={({ target }) => change.run({ generator_time_budget: Number(target.value) })}>
          {[...new Set([10, 30, 60, 120, 300, 600, s.generator_time_budget])].toSorted((a, b) => a - b).map((seconds) => <option key={seconds} value={seconds}>{seconds} s</option>)}
        </Select>
        <Select label="Region, at first" value={s.generator_region} disabled={change.busy} onChange={({ target }) => change.run({ generator_region: target.value as Change["generator_region"] })}>
          <option value="eu">European TCG</option><option value="na">North American TCG</option><option value="ocg">OCG (Japan/Asia)</option>
        </Select>
        <Select label="Eligibility, at first" value={s.generator_eligibility} disabled={change.busy} onChange={({ target }) => change.run({ generator_eligibility: target.value as Change["generator_eligibility"] })}>
          <option value="logical">Original card availability</option><option value="strict">Strict historical printings</option>
        </Select>
        <Select label="Memory of one generation" value={String(s.generator_memory_mb)} disabled={change.busy} onChange={({ target }) => change.run({ generator_memory_mb: Number(target.value) })}>
          {[...new Set([768, 1024, 1536, 2048, 3072, s.generator_memory_mb])].toSorted((a, b) => a - b).map((mb) => <option key={mb} value={mb}>{mb.toLocaleString("en-US")} MB</option>)}
        </Select>
        <Select label="Generations at the same time" value={String(s.generator_max_workers)} disabled={change.busy} onChange={({ target }) => change.run({ generator_max_workers: Number(target.value) })}>
          {[1, 2, 3, 4].map((count) => <option key={count} value={count}>{count}</option>)}
        </Select>
        {on("generator_engine_validation", "Check opening hands with the duel engine, at first")}
      </section>
      <NotSavedNote change={change} />
    </>
  );
}
