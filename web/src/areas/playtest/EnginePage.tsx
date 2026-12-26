import "./playtest.css";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { messageOf } from "../../api/errors";
import { deckNamesQuery } from "../../data/deckNames";
import { collectionsQuery } from "../../data/openCollection";
import { Button, ButtonLink } from "../../ui/Button";
import { CheckBox, RadioList, Select, TextField } from "../../ui/Field";
import { Icon } from "../../ui/Icon";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { Empty, Page } from "../../ui/Page";
import { useAddress } from "../../ui/useAddress";
import {
  checkDecks, closeRoom, type DeckCheck, type EngineSetup, engineSetupQuery, hostRoom, openRoom, type RoomAsk, type Seat, seatLink, startDuel, type StartAsk,
} from "./engine";
import { EngineDuel } from "./EngineDuel";
import { EngineRoom } from "./EngineRoom";

interface KeptRoom {
  code: string;
  token: string;
}

// What this browser plays, as long as it runs: a duel at this device, or the room it opened.
const KEPT = "openyugi.engine-duel";
const KEPT_ROOM = "openyugi.engine-room";
function kept<Value>(name: string, valid: (value: Value) => boolean): Value | undefined {
  try {
    const value = JSON.parse(localStorage.getItem(name) ?? "null") as Value | null;
    return value && valid(value) ? value : undefined;
  } catch {
    return undefined;
  }
}
function keepIn<Value>(name: string, value: Value | undefined) {
  if (value) localStorage.setItem(name, JSON.stringify(value));
  else localStorage.removeItem(name);
}
const WHERE = [
  { value: "here", label: "At this device: two players, solo practice or the AI" },
  { value: "room", label: "Multiplayer room: invite someone, who needs no account" },
] as const;

/** Duels with the rules engine (docs/DuelEngine.md). The manual playtest stays at /playtest. */
export function Component() {
  const { data: setup, error } = useQuery(engineSetupQuery);
  const { data: decks } = useQuery(deckNamesQuery);
  const [seat, setSeat] = useState(() => kept<Seat>(KEPT, (value) => Boolean(value.id && value.token)));
  const [room, setRoom] = useState(() => kept<KeptRoom>(KEPT_ROOM, (value) => Boolean(value.code && value.token)));
  const [where, setWhere] = useState<"here" | "room">(room ? "room" : "here");
  const keep = (next: Seat | undefined) => {
    keepIn(KEPT, next);
    setSeat(next);
  };
  const keepRoom = (next: KeptRoom | undefined) => {
    keepIn(KEPT_ROOM, next);
    setRoom(next);
  };
  const shared = (decks ?? []).map(({ id, name, folder }) => ({ id, label: folder ? `${folder} / ${name}` : name }));
  let body;
  if (!setup) body = error ? <Note kind="bad">{messageOf(error)}</Note> : <LoadingRows label="Loading the duel engine" count={4} />;
  else if (!setup.installed) body = <Empty icon="play" title="The duel engine is not installed" action={<ButtonLink look="main" to="/settings?tab=duel-engine">Open the settings</ButtonLink>}>Duels with all rules need the engine, its card scripts and card database. They are installed in Settings → Duel engine.</Empty>;
  else if (seat) body = <EngineDuel link={seatLink(seat)} onLeave={() => keep(undefined)} />;
  else if (room) {
    const link = hostRoom(room.code, room.token);
    body = <EngineRoom key={room.code} link={link} decks={shared} closed={() => keepRoom(undefined)} onClose={() => void closeRoom(room.code, room.token).catch(() => undefined).finally(() => keepRoom(undefined))} />;
  } else {
    body = (
      <>
        <RadioList label="Where" value={where} options={WHERE} onChange={setWhere} />
        {where === "here" ? <Setup setup={setup} onStarted={keep} /> : <RoomSetup decks={shared} onOpened={keepRoom} />}
      </>
    );
  }
  return (
    <Page title="Engine duel" intro="The rules engine plays every rule; you decide what the engine asks."
      actions={<><ButtonLink to="/playtest"><Icon name="play" />Manual playtest</ButtonLink><ButtonLink to="/playtest/engine/history"><Icon name="history" />Duel history</ButtonLink></>}>
      {body}
      <p className="playtest-engine-small"><a href="/duel/licenses">Duel engine: source code and licences (AGPL-3.0)</a></p>
    </Page>
  );
}

function RoomSetup({ decks, onOpened }: { decks: readonly { id: string; label: string }[]; onOpened: (room: KeptRoom) => void }) {
  const [ask, setAsk] = useState<RoomAsk>({ format: "tcg", time_bank: 0, first: "random", name: "Host", shared_decks: [] });
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const open = async () => {
    setBusy(true);
    setProblem(undefined);
    try {
      const made = await openRoom(ask);
      onOpened({ code: made.code, token: made.token });
    } catch (failed) {
      setProblem(messageOf(failed));
    } finally {
      setBusy(false);
    }
  };
  const share = ask.shared_decks ?? [];
  return (
    <section aria-label="A new room" className="playtest-engine-setup">
      <p className="playtest-engine-small">The guest gets a page with this duel only: none of your collections, decks, prices or settings.</p>
      <div className="playtest-engine-grid">
        <Select label="Format" value={ask.format} onChange={({ target }) => setAsk({ ...ask, format: target.value as RoomAsk["format"] })}>
          <option value="tcg">TCG</option><option value="ocg">OCG</option><option value="casual">Casual</option><option value="goat">GOAT</option>
        </Select>
        <Select label="Turn timer" value={String(ask.time_bank)} onChange={({ target }) => setAsk({ ...ask, time_bank: Number(target.value) as RoomAsk["time_bank"] })}>
          <option value="0">No timer</option><option value="180">3 min per turn</option><option value="300">5 min per turn</option><option value="600">10 min per turn</option>
        </Select>
        <Select label="Who starts" value={ask.first} onChange={({ target }) => setAsk({ ...ask, first: target.value as RoomAsk["first"] })}>
          <option value="host">I do</option><option value="guest">The guest</option><option value="random">At random</option>
        </Select>
        <TextField label="Your name" maxLength={40} value={ask.name} onChange={({ target }) => setAsk({ ...ask, name: target.value })} />
      </div>
      {decks.length > 0 && (
        <fieldset className="playtest-engine-pick">
          <legend>Decks the guest may use (they can also paste their own)</legend>
          <div className="playtest-engine-shared">
            {decks.map(({ id, label }) => (
              <CheckBox key={id} label={label} checked={share.includes(id)} onChange={({ target }) => setAsk({ ...ask, shared_decks: target.checked ? [...share, id] : share.filter((one) => one !== id) })} />
            ))}
          </div>
        </fieldset>
      )}
      {problem && <Note kind="bad">{problem}</Note>}
      <div><Button look="main" busy={busy} onClick={() => void open()}><Icon name="plus" />Open the room</Button></div>
    </section>
  );
}

const historicalKey = ({ region, day }: { region: string; day: string }) => `historical:${region}:${day}`;

function Setup({ setup, onStarted }: { setup: EngineSetup; onStarted: (seat: Seat) => void }) {
  const { data: decks } = useQuery(deckNamesQuery);
  const { data: collections } = useQuery(collectionsQuery);
  const chosen = useAddress()[0].get("deck") ?? ""; // from a deck: Engine duel
  const [ask, setAsk] = useState<StartAsk>({ mode: "solo", format: "tcg", deck: chosen, deck2: "", first: "me", seed: null, ai_kind: "basic", collection: null });
  const [owned, setOwned] = useState(false);
  const [checked, setChecked] = useState<DeckCheck[]>();
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState({ region: "eu", day: "2010-04-01" });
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
        <Select label="Format" value={ask.format.startsWith("historical:") ? "historical" : ask.format} onChange={({ target }) => set({ format: target.value === "historical" ? historicalKey(history) : target.value })}>
          {setup.formats.map(({ key, label, status }) => <option key={key} value={key}>{label}{status !== "supported" ? ` (${status})` : ""}</option>)}
          {setup.historical && <option value="historical">A day in the past (historical, experimental)</option>}
        </Select>
        {ask.format.startsWith("historical:") && setup.historical && (
          <>
            <Select label="Region" value={history.region} onChange={({ target }) => { const next = { ...history, region: target.value }; setHistory(next); set({ format: historicalKey(next) }); }}>
              {setup.historical.regions.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
            </Select>
            <TextField label="Day" type="date" min={setup.historical.first_day} hint="Cards released by then, the ban list then in force, the rule of the time" value={history.day} onChange={({ target }) => { const next = { ...history, day: target.value }; setHistory(next); set({ format: historicalKey(next) }); }} />
          </>
        )}
        <Select label={ask.mode === "auto" ? "Player 1 deck" : "Your deck"} value={ask.deck} onChange={({ target }) => set({ deck: target.value })}>
          <option value="">Choose a deck</option>
          {decks.map(({ id, name, folder }) => <option key={id} value={id}>{folder ? `${folder} / ${name}` : name}</option>)}
        </Select>
        <Select label={`${second} deck`} value={ask.deck2} onChange={({ target }) => set({ deck2: target.value })}>
          <option value="">Choose a deck</option>
          {decks.map(({ id, name, folder }) => <option key={id} value={id}>{folder ? `${folder} / ${name}` : name}</option>)}
        </Select>
        {ask.mode === "ai" && (
          <Select label="Computer opponent" hint={setup.ai_kinds?.find(({ key }) => key === ask.ai_kind)?.note} value={ask.ai_kind} onChange={({ target }) => set({ ai_kind: target.value })}>
            {(setup.ai_kinds ?? []).map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
        )}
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
