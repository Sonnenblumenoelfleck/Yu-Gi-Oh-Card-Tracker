import "./playtest.css";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { messageOf } from "../../api/errors";
import { deckNamesQuery } from "../../data/deckNames";
import { collectionsQuery } from "../../data/openCollection";
import { Button, ButtonLink } from "../../ui/Button";
import { CheckBox, Select, TextField } from "../../ui/Field";
import { Board } from "../../ui/dnd/Board";
import { Icon } from "../../ui/Icon";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { Empty, Page } from "../../ui/Page";
import { BACK } from "./CardFace";
import type { Card } from "./duel";
import {
  actionsOf, checkDecks, decide, type DeckCheck, type EngineChoice, type EngineSetup, engineSetupQuery, engineViewQuery, type EngineView,
  giveUp, namesFor, type PanelAction, type Prompt, type Seat, startDuel, type StartAsk,
} from "./engine";
import { Hand, Mat } from "./Mat";

const KEPT = "openyugi.engine-duel"; // the seat this browser plays, as long as the duel runs
const keptSeat = (): Seat | undefined => {
  try {
    const value = JSON.parse(localStorage.getItem(KEPT) ?? "null") as Seat | null;
    return value?.id && value.token ? value : undefined;
  } catch {
    return undefined;
  }
};

/** Duels with the rules engine at this device (docs/DuelEngine.md). The manual playtest stays at /playtest. */
export function Component() {
  const { data: setup, error } = useQuery(engineSetupQuery);
  const [seat, setSeat] = useState<Seat | undefined>(keptSeat);
  const keep = (next: Seat | undefined) => {
    if (next) localStorage.setItem(KEPT, JSON.stringify(next));
    else localStorage.removeItem(KEPT);
    setSeat(next);
  };
  return (
    <Page title="Engine duel" intro="The rules engine plays every rule; you decide what the engine asks."
      actions={<><ButtonLink to="/playtest"><Icon name="play" />Manual playtest</ButtonLink><ButtonLink to="/playtest/engine/history"><Icon name="history" />Duel history</ButtonLink></>}>
      {!setup ? (error ? <Note kind="bad">{messageOf(error)}</Note> : <LoadingRows label="Loading the duel engine" count={4} />)
        : !setup.installed ? <Empty icon="play" title="The duel engine is not installed" action={<ButtonLink look="main" to="/settings?tab=duel-engine">Open the settings</ButtonLink>}>Duels with all rules need the engine, its card scripts and card database. They are installed in Settings → Duel engine.</Empty>
          : seat ? <Duel seat={seat} onLeave={() => keep(undefined)} /> : <Setup setup={setup} onStarted={keep} />}
      <p className="playtest-engine-small"><a href="/duel/licenses">Duel engine: source code and licences (AGPL-3.0)</a></p>
    </Page>
  );
}

function Setup({ setup, onStarted }: { setup: EngineSetup; onStarted: (seat: Seat) => void }) {
  const { data: decks } = useQuery(deckNamesQuery);
  const { data: collections } = useQuery(collectionsQuery);
  const [ask, setAsk] = useState<StartAsk>({ mode: "solo", format: "tcg", deck: "", deck2: "", first: "me", seed: null, ai_kind: "basic", collection: null });
  const [owned, setOwned] = useState(false);
  const [checked, setChecked] = useState<DeckCheck[]>();
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const set = (more: Partial<StartAsk>) => {
    setAsk((before) => ({ ...before, ...more }));
    setChecked(undefined);
  };
  if (!decks) return <LoadingRows label="Loading your decks" count={3} />;
  if (decks.length === 0) return <Empty icon="decks" title="No decks yet" action={<ButtonLink look="main" to="/decks">Decks</ButtonLink>}>Build or import a deck first.</Empty>;
  const second = { auto: "Player 2", solo: "Opponent", ai: "AI" }[ask.mode];
  const wanted = { ...ask, collection: owned ? ask.collection ?? collections?.[0] ?? null : null };
  const go = async () => {
    setBusy(true);
    setProblem(undefined);
    try {
      const reports = (await checkDecks(wanted.format, [wanted.deck, wanted.deck2], wanted.collection ?? undefined)).decks;
      setChecked(reports);
      if (reports.every((report) => report.ok)) {
        const started = await startDuel(wanted);
        onStarted({ id: started.id, token: started.token, mode: started.mode });
      }
    } catch (error) {
      setProblem(messageOf(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-label="A new duel" className="playtest-engine-setup">
      <div className="playtest-engine-grid">
        <Select label="Mode" value={ask.mode} onChange={({ target }) => set({ mode: target.value as StartAsk["mode"] })}>
          {setup.modes.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
        </Select>
        <Select label="Format" value={ask.format} onChange={({ target }) => set({ format: target.value })}>
          {setup.formats.map(({ key, label, status }) => <option key={key} value={key}>{label}{status !== "supported" ? ` (${status})` : ""}</option>)}
        </Select>
        <Select label={ask.mode === "auto" ? "Player 1 deck" : "Your deck"} value={ask.deck} onChange={({ target }) => set({ deck: target.value })}>
          <option value="">Choose a deck</option>
          {decks.map(({ id, name, folder }) => <option key={id} value={id}>{folder ? `${folder} / ${name}` : name}</option>)}
        </Select>
        <Select label={`${second} deck`} value={ask.deck2} onChange={({ target }) => set({ deck2: target.value })}>
          <option value="">Choose a deck</option>
          {decks.map(({ id, name, folder }) => <option key={id} value={id}>{folder ? `${folder} / ${name}` : name}</option>)}
        </Select>
        <Select label="Who starts" value={ask.first} onChange={({ target }) => set({ first: target.value as StartAsk["first"] })}>
          <option value="me">{ask.mode === "auto" ? "Player 1" : "I do"}</option>
          <option value="opponent">{ask.mode === "auto" ? "Player 2" : "The other side"}</option>
          <option value="random">At random</option>
        </Select>
        <TextField label="Seed" hint="Empty: at random; the same number deals the same cards" inputMode="numeric" value={ask.seed ?? ""} onChange={({ target }) => set({ seed: target.value || null })} />
        <CheckBox label="Only cards I own" checked={owned} onChange={({ target }) => setOwned(target.checked)} />
        {owned && (
          <Select label="Collection for ownership" value={wanted.collection ?? ""} onChange={({ target }) => set({ collection: target.value })}>
            {(collections ?? []).map((file) => <option key={file} value={file}>{file.replace(/\.json$/i, "")}</option>)}
          </Select>
        )}
      </div>
      {setup.unsupported.length > 0 && <p className="playtest-engine-small">Not supported: {setup.unsupported.map(({ label }) => label).join("; ")}</p>}
      {(checked ?? []).map((report) => (
        <Note key={report.name} kind={report.ok ? "good" : "bad"}>
          {report.ok ? `${report.name}: ready (${report.deck?.main.length ?? 0} Main, ${report.deck?.extra.length ?? 0} Extra)` : `${report.name}: ${report.errors.join("; ")}`}
          {report.warnings.length > 0 && ` · ${report.warnings.join("; ")}`}
        </Note>
      ))}
      {problem && <Note kind="bad">{problem}</Note>}
      <div><Button look="main" busy={busy} disabled={!ask.deck || !ask.deck2} onClick={() => void go()}><Icon name="play" />Start the duel</Button></div>
    </section>
  );
}

function Duel({ seat, onLeave }: { seat: Seat; onLeave: () => void }) {
  const { data: view, error } = useQuery(engineViewQuery(seat));
  const [focus, setFocus] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  if (!view) return error ? <Note kind="bad" action={<Button small onClick={onLeave}>Start a new duel</Button>}>{messageOf(error)}</Note> : <LoadingRows label="Loading the duel" count={6} />;
  const prompt = view.panel.prompt;
  const send = (choice: EngineChoice) => {
    if (!prompt || busy) return;
    setBusy(true);
    setProblem(undefined);
    decide(seat, prompt.seq, choice).then(() => setFocus(undefined), (failed: unknown) => setProblem(messageOf(failed))).finally(() => setBusy(false));
  };
  const onCard = (card: Card) => {
    const own = actionsOf(prompt, card.id);
    if (own.length === 1 && prompt?.type !== "idle") return send(own[0]!.choice);
    setFocus(focus === card.id ? undefined : card.id);
  };
  const mat = { duel: view.board, selected: focus, choosing: undefined, onCard, onLook: () => undefined };
  return (
    <div className="playtest-engine">
      <Head view={view} onLeave={() => {
        if (view.panel.status === "active") void giveUp(seat).catch(() => undefined);
        onLeave();
      }} />
      <div className="playtest-engine-main">
        <div className="playtest" style={BACK}>
          <div className="playtest-board" tabIndex={-1}>
            <Board keyboard={false} onDrop={() => undefined} areaName={(area) => area}>
              <Hand {...mat} player="p2" small label="Hand of the other side" />
              <Mat {...mat} onPile={() => undefined} />
              <Hand {...mat} player="p1" label={view.panel.hot_seat ? `Hand of ${view.panel.seats[view.shown_seat]?.name ?? "the player"}` : "Your hand"} />
            </Board>
          </div>
        </div>
        <aside className="playtest-engine-side" aria-label="The duel">
          <Decision prompt={prompt} focus={focus} busy={busy} seat={seat} onChoice={send} onClearFocus={() => setFocus(undefined)} panel={view.panel} />
          {problem && <Note kind="bad">{problem}</Note>}
          <Log view={view} />
        </aside>
      </div>
    </div>
  );
}

function Head({ view, onLeave }: { view: EngineView; onLeave: () => void }) {
  const { panel, board } = view;
  return (
    <section aria-label="State of the duel" className="playtest-engine-head">
      <span className="playtest-engine-chip">{panel.format}</span>
      {panel.turn > 0 && <span>Turn {panel.turn} · {panel.my_turn ? (panel.hot_seat ? `${panel.seats[view.shown_seat]?.name}'s` : "Your") : "The other side's"} turn · {panel.phase}</span>}
      <span>LP {board.p1.lp} : {board.p2.lp}</span>
      {(panel.timers ?? []).map((timer) => <span key={timer.seat}>⏱ {timer.name}: {timer.seconds} s</span>)}
      {(panel.disconnected ?? []).map((name) => <Note key={name} kind="warn">{name} lost the connection; waiting {panel.disconnect_grace} s.</Note>)}
      {(panel.chain ?? []).length > 0 && <ol className="playtest-engine-chain" aria-label="Chain">{panel.chain!.map((link, at) => <li key={at}>{link.label} ({link.mine ? "yours" : "theirs"}){link.text ? ` – ${link.text}` : ""}</li>)}</ol>}
      <Button small look={panel.status === "active" ? "danger" : undefined} onClick={onLeave}>{panel.status === "active" ? "Surrender" : "New duel"}</Button>
    </section>
  );
}

function Decision({ panel, prompt, focus, busy, seat, onChoice, onClearFocus }: {
  panel: EngineView["panel"]; prompt: Prompt | null | undefined; focus: string | undefined; busy: boolean; seat: Seat;
  onChoice: (choice: EngineChoice) => void; onClearFocus: () => void;
}) {
  if (panel.status === "finished" && panel.result) {
    const won = panel.result.winner_seat === panel.seat && !panel.hot_seat;
    return <Note kind={won ? "good" : "plain"}>{panel.result.winner === null || panel.result.winner === undefined ? "Draw" : won ? "You won!" : `${panel.result.winner} won`} – {panel.result.reason} (turn {panel.result.turns ?? "?"})</Note>;
  }
  if (panel.status === "error") return <Note kind="bad">The duel stopped: {panel.error}</Note>;
  if (!prompt) return <p role="status" className="playtest-engine-small">{panel.waiting_for ? `Waiting for ${panel.waiting_for} …` : "The engine is working …"}</p>;
  const focused = focus ? prompt.actions!.filter((action) => action.card === focus) : [];
  const others = prompt.actions!.filter((action) => !action.card);
  return (
    <section aria-label="Your decision" className="playtest-engine-decision">
      <h2>{prompt.title}</h2>
      {focused.length > 0 && (
        <div className="playtest-engine-actions" role="group" aria-label="For the chosen card">
          {focused.map((action) => <Act key={action.label} action={action} busy={busy} onChoice={onChoice} />)}
          <Button small look="quiet" onClick={onClearFocus}>All actions</Button>
        </div>
      )}
      {prompt.pick ? <Pick pick={prompt.pick} busy={busy} onChoice={onChoice} /> : null}
      {prompt.counters ? <Counters counters={prompt.counters} busy={busy} onChoice={onChoice} /> : null}
      {prompt.announce_card ? <Announce seat={seat} busy={busy} onChoice={onChoice} /> : null}
      <div className="playtest-engine-actions" role="group" aria-label="Actions">
        {(focused.length > 0 ? others : prompt.actions!).map((action) => <Act key={action.label} action={action} busy={busy} onChoice={onChoice} />)}
      </div>
    </section>
  );
}

function Act({ action, busy, onChoice }: { action: PanelAction; busy: boolean; onChoice: (choice: EngineChoice) => void }) {
  return <Button small look={action.primary ? "main" : action.danger ? "danger" : undefined} disabled={busy} onClick={() => onChoice(action.choice)}>{action.label}</Button>;
}

function Pick({ pick, busy, onChoice }: { pick: NonNullable<Prompt["pick"]>; busy: boolean; onChoice: (choice: EngineChoice) => void }) {
  const [chosen, setChosen] = useState<number[]>([]);
  return (
    <fieldset className="playtest-engine-pick">
      <legend>{pick.rule}</legend>
      {pick.cards.map((card) => (
        <CheckBox key={card.index} label={card.label} checked={chosen.includes(card.index)}
          onChange={({ target }) => setChosen(target.checked ? [...chosen, card.index] : chosen.filter((one) => one !== card.index))} />
      ))}
      <Button small look="main" disabled={busy || chosen.length < pick.min || chosen.length > pick.max} onClick={() => onChoice({ indices: chosen })}>Confirm ({chosen.length})</Button>
    </fieldset>
  );
}

function Counters({ counters, busy, onChoice }: { counters: NonNullable<Prompt["counters"]>; busy: boolean; onChoice: (choice: EngineChoice) => void }) {
  const [counts, setCounts] = useState<number[]>(counters.cards.map(() => 0));
  const total = counts.reduce((all, count) => all + count, 0);
  return (
    <fieldset className="playtest-engine-pick">
      <legend>Remove {counters.count} counter(s)</legend>
      {counters.cards.map((card, at) => (
        <Select key={at} label={`${card.label} (has ${card.has})`} value={String(counts[at] ?? 0)} onChange={({ target }) => setCounts(counts.map((count, other) => (other === at ? Number(target.value) : count)))}>
          {Array.from({ length: card.has + 1 }, (_, count) => <option key={count} value={count}>{count}</option>)}
        </Select>
      ))}
      <Button small look="main" disabled={busy || total !== counters.count} onClick={() => onChoice({ counts })}>Confirm</Button>
    </fieldset>
  );
}

function Announce({ seat, busy, onChoice }: { seat: Seat; busy: boolean; onChoice: (choice: EngineChoice) => void }) {
  const [text, setText] = useState("");
  const { data } = useQuery({ queryKey: ["decks", "engine-duel", "names", seat.id, text], queryFn: () => namesFor(seat, text), enabled: text.trim().length >= 3 });
  return (
    <div className="playtest-engine-pick">
      <TextField label="Card name" hint="At least three letters" value={text} onChange={({ target }) => setText(target.value)} />
      <div className="playtest-engine-actions">{(data?.names ?? []).map(({ code, name }) => <Button key={code} small disabled={busy} onClick={() => onChoice({ code })}>{name}</Button>)}</div>
    </div>
  );
}

function Log({ view }: { view: EngineView }) {
  return (
    <section aria-label="What happened" className="playtest-engine-log">
      <h2>What happened</h2>
      <p className="sr" role="status">{view.log[0]?.text}</p>
      <ol>{view.log.slice(0, 40).map((line, at) => <li key={at} className={line.actor === "p1" ? "playtest-engine-mine" : undefined}><small>{line.turn}</small> {line.text}</li>)}</ol>
    </section>
  );
}
