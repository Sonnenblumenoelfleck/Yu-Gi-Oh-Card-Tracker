import "./decks.css";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState } from "react";

import { messageOf } from "../../api/errors";
import { banListsQuery } from "../../data/banLists";
import { cardAddress } from "../../data/addresses";
import { ALL_CARDS, type CardPool, limits } from "../../data/cardPool";
import { useChange } from "../../data/change";
import { deckAddress, deckNamesQuery, NO_FOLDER } from "../../data/deckNames";
import { collectionsQuery } from "../../data/openCollection";
import { api, take } from "../../api/client";
import { Button, ButtonLink } from "../../ui/Button";
import { CardPoolFields } from "../../ui/CardPool";
import { CheckBox, Select, TextField } from "../../ui/Field";
import { Dialog } from "../../ui/Dialog";
import { Fold } from "../../ui/Fold";
import { Icon } from "../../ui/Icon";
import { Link } from "../../ui/Link";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { NotSavedNote } from "../../ui/NotSavedNote";
import { Empty, Page } from "../../ui/Page";
import { Progress } from "../../ui/Progress";
import { List, Row } from "../../ui/Row";
import { say } from "../../ui/say";
import { Words } from "./AdvisorTab";
import { toYdk } from "./deck";
import { folderName, foldersQuery } from "./data";
import {
  checkOwnership, comparedRows, counted, differentOf, furtherOf, type GeneratedCards, type GeneratorAsk, type GeneratorChoices, type GeneratorHands,
  generatorChoicesQuery, generatorJobQuery, isRunning, type MechanicState, type Proposal, sizesText, startGeneration, startUpgrade,
  stopGeneration, testHands,
} from "./generator";

const BUDGETS = [undefined, 10, 25, 50, 100, 250] as const;
const SIZES = [40, 45, 50, 55, 60] as const;
const COUNTS = [1, 2, 3, 5, 8, 10] as const;
const STATES: [MechanicState, string][] = [["allowed", "Allowed"], ["required", "Required"], ["forbidden", "Forbidden"]];
const euro = (amount: number | null | undefined) => (amount === null || amount === undefined ? "price unknown" : `€${amount.toFixed(2)}`);

/** Complete decks from the cards you own (docs/DeckGenerator.md). Proposals are estimates; nothing is saved by itself. */
export function Component() {
  const { data: choices, error } = useQuery(generatorChoicesQuery);
  return (
    <Page title="Deck Generator" intro="Complete decks from your collection. Quality figures are estimates of the card relationships, not win rates."
      actions={<ButtonLink to="/decks"><Icon name="back" />All decks</ButtonLink>}>
      {choices ? <Generator choices={choices} /> : error ? <Note kind="bad">{messageOf(error)}</Note> : <LoadingRows label="Loading the generator" count={6} />}
    </Page>
  );
}

function Generator({ choices }: { choices: GeneratorChoices }) {
  const defaults = choices.defaults;
  const [ask, setAsk] = useState<GeneratorAsk>({
    collections: defaults.collections, ownership: defaults.ownership as GeneratorAsk["ownership"], main_size: defaults.main_size,
    goal: defaults.goal, effort: defaults.effort as GeneratorAsk["effort"], count: defaults.count,
    diversity: defaults.diversity as GeneratorAsk["diversity"], time_budget: defaults.time_budget, engine_validation: defaults.engine_validation && choices.engine_installed,
    mechanics: { states: {}, extra_deck: "auto", extra_max: 15, focus: [] }, side_size: 0, seed: 1,
    history: { ...ALL_CARDS, ...defaults.history },
  });
  const [jobId, setJobId] = useState<string>();
  const [runs, setRuns] = useState(0); // every run starts fresh, even if a server gave the same id again
  const [startError, setStartError] = useState<string>();
  const [starting, setStarting] = useState(false);
  const set = (more: Partial<GeneratorAsk>) => setAsk((before) => ({ ...before, ...more }));
  const run = (wanted: GeneratorAsk) => {
    setAsk(wanted);
    setStarting(true);
    setStartError(undefined);
    startGeneration(wanted).then((job) => {
      setJobId(job.id);
      setRuns((count) => count + 1);
    }, (problem: unknown) => setStartError(messageOf(problem))).finally(() => setStarting(false));
  };
  return (
    <div className="decks-generator">
      <Settings choices={choices} ask={ask} set={set} />
      <div className="decks-generator-go">
        <Button look="main" busy={starting} onClick={() => run(ask)}><Icon name="tiles" />Generate decks</Button>
      </div>
      {startError && <Note kind="bad">{startError}</Note>}
      {jobId && <Job key={`${jobId}-${runs}`} id={jobId} run={runs} ask={ask} choices={choices} onRun={run} />}
    </div>
  );
}

function Settings({ choices, ask, set }: { choices: GeneratorChoices; ask: GeneratorAsk; set: (more: Partial<GeneratorAsk>) => void }) {
  const { data: collections } = useQuery(collectionsQuery);
  const { data: lists } = useQuery(banListsQuery);
  const mechanics = ask.mechanics ?? { states: {}, extra_deck: "auto", extra_max: 15, focus: [] };
  const states = mechanics.states ?? {};
  const chosen = new Set(ask.collections ?? []);
  return (
    <section aria-label="Settings" className="decks-generator-settings">
      <Fold title="What the decks may use" open>
        <div className="decks-generator-grid">
          <fieldset className="decks-generator-collections">
            <legend>Collections {chosen.size === 0 && <small>(none ticked: all of them)</small>}</legend>
            {(collections ?? []).map((file) => (
              <CheckBox key={file} label={file.replace(/\.json$/i, "")} checked={chosen.has(file)}
                onChange={({ target }) => set({ collections: target.checked ? [...chosen, file] : [...chosen].filter((one) => one !== file) })} />
            ))}
          </fieldset>
          <Select label="Ownership" value={ask.ownership ?? "owned"} onChange={({ target }) => set({ ownership: target.value as GeneratorAsk["ownership"] })}>
            {choices.ownership.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <Select label="Budget for unowned copies" value={String(ask.budget ?? "")} disabled={ask.ownership === "owned"} onChange={({ target }) => set({ budget: target.value ? Number(target.value) : null })}>
            {BUDGETS.map((amount) => <option key={String(amount)} value={amount ?? ""}>{amount === undefined ? "No budget" : `€${amount}`}</option>)}
          </Select>
          <Select label="Ban list" value={ask.banlist ?? ""} onChange={({ target }) => set({ banlist: target.value || null })}>
            <option value="">None (3 copies of everything)</option>
            {(lists ?? []).filter((list) => list.newest || list.own).map((list) => <option key={list.name} value={list.name}>{list.family}{list.date ? ` ${list.date}` : ""}</option>)}
          </Select>
        </div>
      </Fold>
      <Fold title="How they are built" open>
        <div className="decks-generator-grid">
          <Select label="Goal" value={ask.goal ?? "balanced"} onChange={({ target }) => set({ goal: target.value })}>
            {choices.goals.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <TextField label="Archetype" hint="Empty: the generator finds them" value={ask.archetype ?? ""} onChange={({ target }) => set({ archetype: target.value || null })} />
          <Select label="Main Deck" value={String(ask.main_size ?? 40)} onChange={({ target }) => set({ main_size: Number(target.value) })}>
            {SIZES.map((size) => <option key={size} value={size}>{size} cards</option>)}
          </Select>
          <Select label="Side Deck" value={String(ask.side_size ?? 0)} onChange={({ target }) => set({ side_size: Number(target.value) })}>
            {[0, 5, 10, 15].map((size) => <option key={size} value={size}>{size} cards</option>)}
          </Select>
          <Select label="How many proposals" value={String(ask.count ?? 5)} onChange={({ target }) => set({ count: Number(target.value) })}>
            {COUNTS.map((count) => <option key={count} value={count}>{count}</option>)}
          </Select>
          <Select label="Variety" value={ask.diversity ?? "balanced"} onChange={({ target }) => set({ diversity: target.value as GeneratorAsk["diversity"] })}>
            {choices.diversity.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <Select label="Effort" value={ask.effort ?? "balanced"} onChange={({ target }) => set({ effort: target.value as GeneratorAsk["effort"] })}
            hint={choices.engine_installed ? undefined : "Without the duel engine only the static analysis runs"}>
            {choices.efforts.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <CheckBox label="Check opening hands with the duel engine" checked={!!ask.engine_validation} disabled={!choices.engine_installed} onChange={({ target }) => set({ engine_validation: target.checked })} />
          <CheckBox label="All proposals at the same time from the same copies" checked={!!ask.simultaneous} onChange={({ target }) => set({ simultaneous: target.checked })} />
        </div>
      </Fold>
      <CardPoolPart pool={{ ...ALL_CARDS, ...ask.history }} onPool={(history) => set({ history })} />
      <KeptDecks chosen={ask.reserve_decks ?? []} onChange={(reserve_decks) => set({ reserve_decks })} />
      <Fold title="Monster kinds and summoning">
        <div className="decks-generator-grid">
          {choices.mechanics.map(({ key, label, can_require }) => (
            <Select key={key} label={label} value={states[key] ?? "allowed"} onChange={({ target }) => set({ mechanics: { ...mechanics, states: { ...states, [key]: target.value as MechanicState } } })}>
              {STATES.filter(([state]) => can_require || state !== "required").map(([state, text]) => <option key={state} value={state}>{text}</option>)}
            </Select>
          ))}
          <Select label="Extra Deck" value={mechanics.extra_deck ?? "auto"} onChange={({ target }) => set({ mechanics: { ...mechanics, extra_deck: target.value as "auto" | "none" | "max" } })}>
            <option value="auto">As it fits</option>
            <option value="max">At most</option>
            <option value="none">None</option>
          </Select>
          {mechanics.extra_deck === "max" && (
            <Select label="At most in the Extra Deck" value={String(mechanics.extra_max ?? 15)} onChange={({ target }) => set({ mechanics: { ...mechanics, extra_max: Number(target.value) } })}>
              {[0, 3, 5, 8, 10, 15].map((count) => <option key={count} value={count}>{count}</option>)}
            </Select>
          )}
          <fieldset className="decks-generator-collections">
            <legend>Summoning focus <small>(optional)</small></legend>
            {choices.focus.map(({ key, label }) => (
              <CheckBox key={key} label={label} checked={(mechanics.focus ?? []).includes(key)}
                onChange={({ target }) => set({ mechanics: { ...mechanics, focus: target.checked ? [...(mechanics.focus ?? []), key] : (mechanics.focus ?? []).filter((one) => one !== key) } })} />
            ))}
          </fieldset>
        </div>
      </Fold>
    </section>
  );
}

/** Cards in these decks are not used again: they stay where they are. */
function KeptDecks({ chosen, onChange }: { chosen: readonly string[]; onChange: (ids: string[]) => void }) {
  const { data: decks } = useQuery(deckNamesQuery);
  const all = (decks ?? []).map(({ id, name, folder }) => ({ id, label: folder ? `${folder} / ${name}` : name }));
  return (
    <Fold title={chosen.length ? `Keep the cards of ${chosen.length} ${chosen.length === 1 ? "deck" : "decks"}` : "Keep the cards of decks"}>
      <fieldset className="decks-generator-collections decks-generator-kept">
        <legend>Their copies are not used for the proposals</legend>
        {all.length === 0 ? <p className="decks-generator-small">No decks yet.</p> : all.map(({ id, label }) => (
          <CheckBox key={id} label={label} checked={chosen.includes(id)} onChange={({ target }) => onChange(target.checked ? [...chosen, id] : chosen.filter((one) => one !== id))} />
        ))}
      </fieldset>
    </Fold>
  );
}

/** The card pool, kept as the default for the next visit (as the older pages kept it). */
function CardPoolPart({ pool, onPool }: { pool: CardPool; onPool: (pool: CardPool) => void }) {
  const keep = useChange({
    send: (body: { generator_history: CardPool }, once) => take(api.PATCH("/api/v1/settings/deck-tools", { body, headers: once })),
    refreshes: [],
  });
  return (
    <Fold title={limits(pool) ? "Card pool (limited)" : "Card pool"}>
      <CardPoolFields value={pool} onChange={(next) => {
        onPool(next);
        keep.run({ generator_history: next });
      }} />
      <NotSavedNote change={keep} />
    </Fold>
  );
}

function Job({ id, run, ask, choices, onRun }: { id: string; run: number; ask: GeneratorAsk; choices: GeneratorChoices; onRun: (ask: GeneratorAsk) => void }) {
  const client = useQueryClient();
  const { data: job, error } = useQuery(generatorJobQuery(id, run));
  const [stopping, setStopping] = useState(false);
  if (!job) return error ? <Note kind="bad">{messageOf(error)}</Note> : <LoadingRows label="Starting" count={2} />;
  if (isRunning(job)) {
    const step = Math.max(0, choices.stages.indexOf(job.stage ?? ""));
    return (
      <section aria-label="Generating" className="decks-generator-run">
        <Progress label={job.stage || "Waiting for its turn"} done={Math.round((job.fraction ?? 0) * 100)} total={100} text={`${Math.round((job.fraction ?? 0) * 100)} %`} />
        {job.message && <p className="decks-generator-small">{job.message}</p>}
        <p className="decks-generator-small">Step {step + 1} of {choices.stages.length} · {Math.round(job.elapsed ?? 0)} s</p>
        <Button busy={stopping} onClick={() => {
          setStopping(true);
          void stopGeneration(id).catch(() => undefined).finally(() => {
            setStopping(false);
            void client.invalidateQueries({ queryKey: ["decks", "generator", "job", id, run] });
          });
        }}>Stop</Button>
      </section>
    );
  }
  if (job.status === "cancelled") return <Note>The generation was stopped.</Note>;
  if (job.status === "error") return <Note kind="bad">The generation failed: {job.error ?? "unknown"}</Note>;
  const result = job.result;
  if (!result) return <Note kind="bad">The generation gave no result.</Note>;
  return <Results result={result} cards={job.cards ?? {}} ask={ask} onRun={onRun} />;
}

function Results({ result, cards, ask, onRun }: { result: NonNullable<import("./generator").GeneratorJob["result"]>; cards: GeneratedCards; ask: GeneratorAsk; onRun: (ask: GeneratorAsk) => void }) {
  const decks = result.decks ?? [];
  const [open, setOpen] = useState<string | undefined>(decks[0]?.id);
  const [comparing, setComparing] = useState(false);
  const report = result.report;
  return (
    <section aria-label="Proposals" className="decks-generator-results">
      {report && <p className="decks-generator-small">Card pool: {report.history || "all cards"} · {report.owned_cards} cards owned ({report.owned_copies} copies)</p>}
      {(report?.history_errors ?? []).map((text) => <Note key={text} kind="warn">{text}</Note>)}
      {(result.notes ?? []).map((note) => <Note key={note}>{note}</Note>)}
      {decks.length === 0 ? <Empty icon="decks" title="No deck could be built">Allow more cards: other collections, any ownership, fewer rules.</Empty> : (
        <>
          {decks.length > 1 && <Button small onClick={() => setComparing(true)}><Icon name="compare" />Compare the proposals</Button>}
          <List label="Proposals">
            {decks.map((deck) => (
              <Fragment key={deck.id}>
                <Row title={deck.name} detail={`${deck.goal} · ${sizesText(deck)}${deck.missing?.length ? ` · ${deck.missing.reduce((all, one) => all + one.missing, 0)} copies missing` : ""}`}
                  figure={<span className="decks-generator-score" title="Estimated quality out of 100">{deck.quality.quality.toFixed(0)}</span>}
                  onOpen={() => setOpen(open === deck.id ? undefined : deck.id)} expanded={open === deck.id} />
                {open === deck.id && <li className="decks-generator-detail"><Proposal deck={deck} cards={cards} ask={ask} onRun={onRun} /></li>}
              </Fragment>
            ))}
          </List>
        </>
      )}
      {result.allocation && (
        <p className="decks-generator-small">All {result.allocation.decks} proposals together use only owned copies{(result.allocation.over_allocated ?? []).length ? `, except ${(result.allocation.over_allocated ?? []).length} cards` : ""}.</p>
      )}
      <Dialog open={comparing} onClose={() => setComparing(false)} title="Compare the proposals" wide actions={<Button onClick={() => setComparing(false)}>Close</Button>}>
        <div className="decks-generator-scroll">
          <table className="decks-generator-table">
            <thead><tr><th scope="col">Estimate</th>{decks.map((deck) => <th key={deck.id} scope="col">{deck.name}</th>)}</tr></thead>
            <tbody>{comparedRows(decks).map(({ label, values }) => <tr key={label}><th scope="row">{label}</th>{values.map((value, at) => <td key={at}>{value}</td>)}</tr>)}</tbody>
          </table>
        </div>
      </Dialog>
    </section>
  );
}

function Proposal({ deck, cards, ask, onRun }: { deck: Proposal; cards: GeneratedCards; ask: GeneratorAsk; onRun: (ask: GeneratorAsk) => void }) {
  const [saving, setSaving] = useState(false);
  const [checked, setChecked] = useState<{ text: string; good: boolean }>();
  const [upgradeId, setUpgradeId] = useState<string>();
  const [tested, setTested] = useState<{ busy?: boolean; result?: GeneratorHands }>();
  const name = (id: number) => cards[String(id)]?.name ?? `Card ${id}`;
  const reasons = new Map((deck.explanation?.cards ?? []).map((card) => [card.card_id, card]));
  const quality = deck.quality;
  return (
    <div className="decks-generator-proposal">
      <dl className="decks-generator-facts">
        <dt>Quality (estimate)</dt><dd>{quality.quality.toFixed(1)}</dd>
        <dt>Synergy</dt><dd>{quality.synergy.toFixed(1)}</dd>
        <dt>Consistency</dt><dd>{quality.consistency.toFixed(1)}</dd>
        {quality.probabilities?.starter_5 !== undefined && <><dt>Starter in 5 cards</dt><dd>{quality.probabilities.starter_5} %</dd></>}
        <dt>Interaction</dt><dd>{quality.interaction_density} % of the Main Deck</dd>
        <dt>Mechanics</dt><dd>{(deck.mechanics ?? []).join(", ") || "-"}</dd>
      </dl>
      <p className="decks-generator-small">Estimates of the role classification and the card relationships, not win rates.</p>
      {(deck.strengths ?? []).length > 0 && <><h2>Strengths</h2><ul>{deck.strengths!.map((text) => <li key={text}>{text}</li>)}</ul></>}
      {(deck.weaknesses ?? []).length > 0 && <><h2>Weaknesses</h2><ul>{deck.weaknesses!.map((text) => <li key={text}>{text}</li>)}</ul></>}
      {deck.engine?.duels && <Duels duels={deck.engine.duels} />}
      {(deck.validation?.problems ?? []).length > 0 && <Note kind="warn">{deck.validation!.problems!.join(". ")}</Note>}
      {(deck.unmet_requirements ?? []).map((text) => <Note key={text} kind="warn">{text}</Note>)}
      {([["Main Deck", deck.main], ["Extra Deck", deck.extra ?? []], ["Side Deck", deck.side ?? []]] as const).filter(([, ids]) => ids.length > 0).map(([title, ids]) => (
        <Fragment key={title}>
          <h2>{title} ({ids.length})</h2>
          <ul className="decks-generator-cards">
            {counted(ids).map(({ id, copies }) => {
              const why = reasons.get(id);
              return (
                <li key={id}>
                  <span>{copies}× <Link to={cardAddress(id)}>{name(id)}</Link></span>
                  {why?.reason && <small> — {why.reason}</small>}
                  {(why?.evidence ?? []).slice(0, 2).map((evidence, at) => <small key={at} className="decks-generator-why"><Words text={evidence.text} cards={cards} /></small>)}
                </li>
              );
            })}
          </ul>
        </Fragment>
      ))}
      {(deck.static_routes ?? []).length > 0 && <><h2>Ways to play it</h2><ul>{deck.static_routes!.slice(0, 6).map((route) => <li key={route.text}>{route.text}{route.verified ? " (checked with the engine)" : ""}</li>)}</ul></>}
      {(deck.missing ?? []).length > 0 && (
        <>
          <h2>Not owned</h2>
          <ul>{deck.missing!.map((one) => <li key={one.card_id}>{one.missing}× {name(one.card_id)} · {euro(one.price)}</li>)}</ul>
        </>
      )}
      <div className="decks-generator-actions">
        <Button look="main" onClick={() => setSaving(true)}>Save as a deck</Button>
        <Button onClick={() => void checkOwnership(ask, deck).then((found) => {
          const short = Object.values(found.short ?? {}).reduce((all, count) => all + count, 0);
          setChecked(found.fully_owned ? { text: "All of it is owned now.", good: true } : { text: `${short} copies are not owned now.`, good: false });
        }, (problem: unknown) => setChecked({ text: messageOf(problem), good: false }))}>Check what I own now</Button>
        <Button onClick={() => void startUpgrade(ask, deck, deck.id).then((job) => setUpgradeId(job.id), (problem: unknown) => say(messageOf(problem)))}>Missing-card suggestions</Button>
        <Button onClick={() => download(deck)}><Icon name="download" />YDK file</Button>
        <Button busy={tested?.busy} onClick={() => {
          setTested({ busy: true });
          testHands(deck).then((result) => setTested({ result }), (problem: unknown) => setTested({ result: { ok: false, error: messageOf(problem) } }));
        }}>Test opening hands</Button>
        <Button onClick={() => onRun(furtherOf(ask, deck))}>Optimise further</Button>
        <Button onClick={() => onRun(differentOf(ask, deck))}>Something different</Button>
      </div>
      {checked && <Note kind={checked.good ? "good" : "warn"}>{checked.text}</Note>}
      {tested?.result && <Tested result={tested.result} cards={cards} />}
      {upgradeId && <Upgrade id={upgradeId} cards={cards} />}
      <SaveDialog open={saving} deck={deck} onClose={() => setSaving(false)} />
    </div>
  );
}

const per = (rate: number | undefined) => (rate === undefined ? "-" : `${Math.round(rate * 100)} %`);

/** What the rules engine measured: opening hands, then first turns (going first, a bounded search). */
function Tested({ result, cards }: { result: GeneratorHands; cards: GeneratedCards }) {
  if (!result.ok) return <Note kind="warn">{result.error}</Note>;
  const hands = result.hands;
  const lines = result.lines;
  const passive = lines?.passive;
  const never = (hands?.never_playable ?? []).map((id) => cards[String(id)]?.name ?? `Card ${id}`);
  return (
    <section aria-label="Tested with the rules engine" className="decks-generator-tested">
      <h2>Tested with the rules engine</h2>
      {hands && (
        <dl className="decks-generator-facts">
          <dt>Hands with a legal play</dt><dd>{hands.any_legal_play ?? "-"} %</dd>
          <dt>A starter can be used</dt><dd>{hands.starter_legal_play ?? "-"} %</dd>
          <dt>Nothing but a Set</dt><dd>{hands.no_legal_play ?? "-"} %</dd>
          <dt>Hands dealt</dt><dd>{hands.hands}</dd>
        </dl>
      )}
      {never.length > 0 && <p>Drawn often but never playable: {never.join(", ")}</p>}
      {passive ? (
        <>
          <dl className="decks-generator-facts">
            <dt>First turns ending on a boss monster</dt><dd>{per(passive.boss_rate)}</dd>
            <dt>Starter used</dt><dd>{per(passive.starter_executed_rate)}</dd>
            <dt>Extra Deck summons on average</dt><dd>{passive.extra_avg}</dd>
            <dt>Interaction set up on average</dt><dd>{passive.interaction_avg}</dd>
            {lines?.recovery_boss_rate !== null && lines?.recovery_boss_rate !== undefined && <><dt>Boss monster despite a hand trap</dt><dd>{per(lines.recovery_boss_rate)}</dd></>}
          </dl>
          {(lines?.routes_seen ?? []).length > 0 && <><h3>Lines the engine found</h3><ul>{lines!.routes_seen!.map((route) => <li key={route}>{route}</li>)}</ul></>}
          <p className="decks-generator-small">{passive.hands} first turns, {lines?.scope}. "Not found" means not found within the search budget.</p>
        </>
      ) : result.lines_error && <Note kind="plain">{result.lines_error}</Note>}
    </section>
  );
}

/** Whole duels between computer opponents: what was measured, and how uncertain it is. */
function Duels({ duels }: { duels: NonNullable<NonNullable<Proposal["engine"]>["duels"]> }) {
  const range = duels.interval?.length === 2 ? `${per(duels.interval[0])} to ${per(duels.interval[1])}` : "-";
  return (
    <section aria-label="Simulated duels" className="decks-generator-tested">
      <h2>Simulated duels</h2>
      <dl className="decks-generator-facts">
        <dt>Won, lost, drawn</dt><dd>{duels.wins}, {duels.losses}, {duels.draws}</dd>
        <dt>Won of the decided duels</dt><dd>{duels.win_rate === null || duels.win_rate === undefined ? "-" : per(duels.win_rate)}</dd>
        <dt>95 % range</dt><dd>{range}</dd>
      </dl>
      {(duels.opponents ?? []).length > 0 && <p>Against: {duels.opponents!.map((o) => `${o.name ?? "?"} (${o.wins}:${o.losses})`).join(", ")}</p>}
      <p className="decks-generator-small">
        {duels.played} of {duels.planned} duels{duels.stopped ? " (stopped by the time budget)" : ""}, both sides played by the computer
        {duels.level ? ` (level ${duels.level})` : ""}. Few duels prove little: the range says how much.
      </p>
    </section>
  );
}

/** The proposal as a YDK file, as the deck page exports one. */
function download(deck: Proposal) {
  const file = new Blob([toYdk({ main: deck.main, extra: deck.extra ?? [], side: deck.side ?? [] })], { type: "text/plain" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = `${deck.name.replace(/[\\/:*?"<>|]+/g, " ").trim().slice(0, 80) || "deck"}.ydk`;
  link.click();
  URL.revokeObjectURL(link.href);
}

function Upgrade({ id, cards }: { id: string; cards: GeneratedCards }) {
  const { data: job } = useQuery(generatorJobQuery(id));
  if (!job || isRunning(job)) return <LoadingRows label="Looking for cards to buy" count={2} />;
  if (job.status !== "done" || !job.result) return <Note kind="bad">No suggestions: {job.error ?? job.status}</Note>;
  const names = { ...cards, ...job.cards };
  const name = (card: number) => names[String(card)]?.name ?? `Card ${card}`;
  const add = job.result.add ?? [];
  const remove = job.result.remove ?? [];
  if (add.length + remove.length === 0) return <Note>No card would improve this deck within these limits.</Note>;
  return (
    <section aria-label="Missing-card suggestions" className="decks-generator-upgrade">
      <h2>Missing-card suggestions</h2>
      <ul>
        {add.map((one) => <li key={`+${one.card_id}`}>+{one.copies} {name(one.card_id)} (buy {one.buy}, {euro(one.price)})</li>)}
        {remove.map((one) => <li key={`-${one.card_id}`}>−{one.copies} {name(one.card_id)}</li>)}
      </ul>
    </section>
  );
}

function SaveDialog({ open, deck, onClose }: { open: boolean; deck: Proposal; onClose: () => void }) {
  const { data: folders } = useQuery(foldersQuery);
  const [name, setName] = useState(deck.name.slice(0, 60));
  const [folder, setFolder] = useState(NO_FOLDER);
  const [saved, setSaved] = useState<{ folder: string; filename: string }>();
  const save = useChange({
    send: (body: { name: string; folder: string }, once) =>
      take(api.POST("/api/v1/decks", { body: { ...body, main: deck.main, extra: deck.extra ?? [], side: deck.side ?? [] }, headers: once })),
    refreshes: ["decks"],
    onSaved: (made) => {
      if (made) setSaved({ folder: made.folder, filename: made.filename });
      say(`${name} saved`);
    },
  });
  return (
    <Dialog open={open} onClose={onClose} title="Save as a deck"
      actions={saved ? <><Button onClick={onClose}>Close</Button><ButtonLink look="main" to={deckAddress(saved)}>Open the deck</ButtonLink></>
        : <><Button onClick={onClose}>Cancel</Button><Button look="main" busy={save.busy} disabled={!name.trim()} onClick={() => save.run({ name: name.trim(), folder })}>Save</Button></>}>
      {saved ? <p>Saved as a new deck. Its pull list, test hands and the advisor are on its page.</p> : (
        <>
          <TextField label="Name" value={name} onChange={({ target }) => setName(target.value)} />
          <Select label="Folder" value={folder} onChange={({ target }) => setFolder(target.value)}>
            <option value={NO_FOLDER}>{folderName(NO_FOLDER)}</option>
            {(folders ?? []).filter((one) => one.path && one.path !== NO_FOLDER).map((one) => <option key={one.path} value={one.path}>{one.path}</option>)}
          </Select>
          <p className="decks-generator-small">A new deck is made; no deck is overwritten.</p>
          <NotSavedNote change={save} />
        </>
      )}
    </Dialog>
  );
}
