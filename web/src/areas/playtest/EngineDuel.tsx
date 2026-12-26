import "./playtest.css";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { messageOf } from "../../api/errors";
import { Button } from "../../ui/Button";
import { CheckBox, Select, TextField } from "../../ui/Field";
import { Board } from "../../ui/dnd/Board";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { BACK } from "./CardFace";
import type { Card } from "./duel";
import { actionsOf, type EngineChoice, type EngineView, engineViewQuery, type PanelAction, type Prompt, type SeatLink } from "./engine";
import { Hand, Mat } from "./Mat";

/** One seat's duel on upstream's playtest board, with the engine's decision beside it. */
export function EngineDuel({ link, onLeave, again = "New duel" }: { link: SeatLink; onLeave: () => void; again?: string }) {
  const { data: view, error } = useQuery(engineViewQuery(link));
  const [focus, setFocus] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  if (!view) return error ? <Note kind="bad" action={<Button small onClick={onLeave}>{again}</Button>}>{messageOf(error)}</Note> : <LoadingRows label="Loading the duel" count={6} />;
  const prompt = view.panel.prompt;
  const send = (choice: EngineChoice) => {
    if (!prompt || busy) return;
    setBusy(true);
    setProblem(undefined);
    link.decide(prompt.seq, choice).then(() => setFocus(undefined), (failed: unknown) => setProblem(messageOf(failed))).finally(() => setBusy(false));
  };
  const onCard = (card: Card) => {
    const own = actionsOf(prompt, card.id);
    if (own.length === 1 && prompt?.type !== "idle") return send(own[0]!.choice);
    setFocus(focus === card.id ? undefined : card.id);
  };
  const mat = { duel: view.board, selected: focus, choosing: undefined, onCard, onLook: () => undefined };
  return (
    <div className="playtest-engine">
      <Head view={view} again={again} onLeave={() => {
        if (view.panel.status === "active") void link.giveUp().catch(() => undefined);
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
          <Decision prompt={prompt} focus={focus} busy={busy} link={link} onChoice={send} onClearFocus={() => setFocus(undefined)} panel={view.panel} />
          {problem && <Note kind="bad">{problem}</Note>}
          <Log view={view} />
        </aside>
      </div>
    </div>
  );
}

function Head({ view, again, onLeave }: { view: EngineView; again: string; onLeave: () => void }) {
  const { panel, board } = view;
  return (
    <section aria-label="State of the duel" className="playtest-engine-head">
      <span className="playtest-engine-chip">{panel.format}</span>
      {panel.turn > 0 && <span>Turn {panel.turn} · {panel.my_turn ? (panel.hot_seat ? `${panel.seats[view.shown_seat]?.name}'s` : "Your") : "The other side's"} turn · {panel.phase}</span>}
      <span>LP {board.p1.lp} : {board.p2.lp}</span>
      {(panel.timers ?? []).map((timer) => <span key={timer.seat}>⏱ {timer.name}: {timer.seconds} s</span>)}
      {(panel.disconnected ?? []).map((name) => <Note key={name} kind="warn">{name} lost the connection; waiting {panel.disconnect_grace} s.</Note>)}
      {(panel.chain ?? []).length > 0 && <ol className="playtest-engine-chain" aria-label="Chain">{panel.chain!.map((link, at) => <li key={at}>{link.label} ({link.mine ? "yours" : "theirs"}){link.text ? ` – ${link.text}` : ""}</li>)}</ol>}
      <Button small look={panel.status === "active" ? "danger" : undefined} onClick={onLeave}>{panel.status === "active" ? "Surrender" : again}</Button>
    </section>
  );
}

function Decision({ panel, prompt, focus, busy, link, onChoice, onClearFocus }: {
  panel: EngineView["panel"]; prompt: Prompt | null | undefined; focus: string | undefined; busy: boolean; link: SeatLink;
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
      {prompt.announce_card ? <Announce link={link} busy={busy} onChoice={onChoice} /> : null}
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

function Announce({ link, busy, onChoice }: { link: SeatLink; busy: boolean; onChoice: (choice: EngineChoice) => void }) {
  const [text, setText] = useState("");
  const { data } = useQuery({ queryKey: [...link.key, "names", text], queryFn: () => link.names(text), enabled: text.trim().length >= 3 });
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
